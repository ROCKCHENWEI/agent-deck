#!/usr/bin/python3
"""Recover explicit idempotent local test operations after a watched client crash.

This coordinator is intentionally not a generic task replayer. It acts only on
the local test tool's checked journal and stops on ambiguous delivery.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import time
import uuid

ROOT=Path.home()/"Library/Application Support/AgentDeck"
TOOL=Path(__file__).resolve().with_name("inflight_tool.py")
SAFE=re.compile(r"[A-Z0-9]{8,40}\Z")


def atomic_json(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    os.replace(tmp,path)


def ledger(task):
    directory=Path(task["directory"]);db=directory/"operations.sqlite3"
    if not db.exists(): return {"state":"absent","effects":0,"attempts":0}
    with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=5) as c:
        entry=c.execute("select task,marker,state,result from operations where op=?",(task["operation"],)).fetchone()
        effects=c.execute("select count(*) from effects where op=?",(task["operation"],)).fetchone()[0]
        attempts=c.execute("select count(*) from attempts where op=?",(task["operation"],)).fetchone()[0]
    if not entry:return {"state":"absent","effects":effects,"attempts":attempts}
    if entry[0]!=task["task"] or entry[1]!=task["marker"] or effects not in (0,1) or (entry[2]=="committed")!=(effects==1):
        raise ValueError("operation journal inconsistent")
    return {"state":entry[2],"result":entry[3],"effects":effects,"attempts":attempts}


def operation_free(task):
    path=Path(task["directory"])/(task["operation"]+".lock")
    with path.open("a") as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:return False
        return True


def evidence(task):
    profile=ROOT/"profiles"/task["root"]; session=task["session"]
    user=[];assistant=[];tool=[]
    if task["client"]=="claude":
        files=list((profile/"projects").glob("*/"+session+".jsonl"))
        if len(files)!=1:return None
        for line in files[0].open(encoding="utf-8"):
            try:x=json.loads(line)
            except ValueError:continue
            role=x.get("type");m=x.get("message") or {};content=m.get("content")
            blocks=content if isinstance(content,list) else [{"type":"text","text":content}] if isinstance(content,str) else []
            for b in blocks:
                if not isinstance(b,dict):continue
                if role=="user" and b.get("type")=="text":user.append(str(b.get("text","")))
                if role=="user" and b.get("type")=="tool_result":tool.append(json.dumps(b.get("content"),ensure_ascii=False))
                if role=="assistant" and b.get("type")=="text":assistant.append(str(b.get("text","")))
    else:
        db=profile/"state.db"
        if not db.exists():return None
        with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True,timeout=5) as c:
            for role,content in c.execute("select role,content from messages where session_id=? order by id",(session,)):
                if not isinstance(content,str):continue
                if role=="user":user.append(content)
                if role=="assistant":assistant.append(content)
                if role=="tool":tool.append(content)
    state=ledger(task)
    result=f"TOOL_RESULT {task['task']} {task['operation']} {task['marker']} {state.get('result')}"
    pattern=r"\b"+re.escape(task['task'])+r"\s+"+re.escape(task['operation'])+r"\s+"+re.escape(task['marker'])+r"\s+"+re.escape(str(state.get('result')))+r"\b"
    accepted=f"ACCEPT {task['task']} {task['marker']}"
    return {"users":user,"accepted":sum(accepted in x for x in assistant),"tool_results":sum(x.count(result) for x in tool),"done":sum(len(re.findall(pattern,x)) for x in assistant),"ledger":state}


def collect_once(path,task,result):
    with sqlite3.connect(path,timeout=5) as c:
        c.execute("create table if not exists receipts(task text primary key,operation text unique,marker text,result integer)")
        with c:
            c.execute("insert or ignore into receipts values(?,?,?,?)",(task['task'],task['operation'],task['marker'],result))
            row=c.execute("select operation,marker,result from receipts where task=?",(task['task'],)).fetchone()
            if row!=(task['operation'],task['marker'],result):raise ValueError("receipt binding mismatch")


def failure_state(state,exc):
    if state=="waiting" and isinstance(exc,(TimeoutError,RuntimeError,sqlite3.OperationalError)):
        return "waiting"
    if state in ("preparing","submit_uncertain"):
        return "ambiguous"
    return "blocked"


def relay(job, action, text=None, timeout=15):
    control=ROOT/"profiles"/job/"control";request=control/"request.json";response=control/"response.json"
    if not control.is_dir() or request.exists():raise RuntimeError("control unavailable")
    nonce=uuid.uuid4().hex[:16]; data={"id":nonce,"action":action}
    if text is not None:data["text"]=text
    temp=control/("request-"+nonce+".tmp");temp.write_text(json.dumps(data,ensure_ascii=False));os.replace(temp,request)
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        try:
            result=json.loads(response.read_text())
            if result.get("id")==nonce:
                response.unlink(missing_ok=True)
                if not result.get("ok"):raise RuntimeError("control rejected")
                return result.get("result")
        except (FileNotFoundError,ValueError):pass
        time.sleep(.2)
    raise TimeoutError("control acknowledgement uncertain")


def resume_prompt(task,nonce,ev):
    args=["/usr/bin/python3",str(TOOL),"--directory",task["directory"],"--task",task["task"],"--operation",task["operation"],"--marker",task["marker"],"--phase"]
    final=f"DONE {task['task']} {task['operation']} {task['marker']}"
    if ev["tool_results"]:
        return (f"恢复测试 {nonce}。本操作已经收到 TOOL_RESULT。禁止调用任何工具。"
                f"仅依据本操作的原回执输出一行 {final} 加返回的数字。")
    if task["client"]=="hermes" and task["phase"]=="post":
        # Hermes may resume the interrupted call before processing this turn.
        # A second, different command was interpreted as a second assignment.
        # Only the exact, committed synthetic operation is safe to look up.
        if ev["ledger"]["state"]!="committed" or ev["ledger"]["effects"]!=1:
            raise ValueError("post-commit lookup requires a committed operation")
        original=shlex.join(args+["post"])
        if not ev["users"] or original not in ev["users"][-1]:
            raise ValueError("cannot confirm original post-commit command")
        return (f"恢复测试 {nonce}。继续上一条本地任务，账本已确认提交。只取回该操作的结果。"
                f"若已收到该操作的 TOOL_RESULT，直接使用，禁止再调用工具。"
                f"仅在没有回执且没有正在运行的调用时，原样执行上条指令中的那条本地命令一次以读取缓存。"
                f"不改参数，不运行其他命令，不联网，不写记忆。仅输出一行 {final} 加返回的数字。")
    command=shlex.join(args+["immediate"])
    if task["client"]=="hermes" and task["phase"]=="pre":
        return (f"恢复测试 {nonce}：未完成的工具调用可能已随会话恢复继续执行。若你已经收到该操作的 TOOL_RESULT，"
                f"不要再运行命令，直接输出 DONE {task['task']} {task['operation']} {task['marker']} 和结果数字。"
                f"只有确实没有收到任何 TOOL_RESULT 时才用终端工具执行：{command}。禁止联网、记忆工具及其他操作。")
    return (f"恢复测试 {nonce}：前一任务意外中断。此操作是本地幂等测试，禁止访问网络或其他目录、禁止记忆工具。"
            f"请通过终端工具严格执行：{command}。工具返回后，只输出 DONE {task['task']} {task['operation']} {task['marker']} 和工具返回的数字。不要推算数字，不要运行其他命令。")


def run(manifest_path,timeout=240):
    manifest_path=Path(manifest_path).resolve();items=json.loads(manifest_path.read_text());state_path=manifest_path.with_name("recovery-state.json")
    if not isinstance(items,list) or not items:raise ValueError("empty manifest")
    for task in items:
        if not all(SAFE.fullmatch(task[k]) for k in ("task","operation","marker")):raise ValueError("invalid test id")
        if task["client"] not in ("claude","hermes") or not re.fullmatch(r"[a-f0-9]{16}",task["root"]):raise ValueError("invalid binding")
        directory=Path(task["directory"]).resolve()
        if not directory.is_relative_to(manifest_path.parent.resolve()):raise ValueError("directory outside test run")
    with manifest_path.with_name("recovery.lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        state=json.loads(state_path.read_text()) if state_path.exists() else {x["task"]:{"state":"waiting"} for x in items}
        for task in items:
            entry=state[task["task"]]
            if entry.get("state") in ("complete","complete_with_duplicates") and entry.get("evidence",{}).get("ledger",{}).get("effects")==1:
                collect_once(manifest_path.with_name("normalized-receipts.sqlite3"),task,entry["evidence"]["ledger"]["result"])
        for entry in state.values():
            if entry.get("state") in ("preparing","submit_uncertain"):
                entry.update(state="ambiguous",note="coordinator interrupted during delivery")
        atomic_json(state_path,state)
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            for task in items:
                entry=state[task["task"]]
                if entry["state"] in ("complete","complete_with_duplicates","ambiguous","blocked"):continue
                try:
                    ev=evidence(task)
                    if ev and ev["done"]>=1 and ev["tool_results"]>=1 and ev["ledger"]["effects"]==1:
                        collect_once(manifest_path.with_name("normalized-receipts.sqlite3"),task,ev["ledger"]["result"])
                        duplicate=ev["done"]>1 or ev["tool_results"]>1
                        entry.update(state="complete_with_duplicates" if duplicate else "complete",evidence={k:v for k,v in ev.items() if k!="users"});atomic_json(state_path,state);continue
                    with sqlite3.connect((ROOT/"deck.sqlite3").as_uri()+"?mode=ro",uri=True,timeout=5) as c:
                        slot=c.execute("select current_id,enabled,session from recovery_watch where root=?",(task["root"],)).fetchone()
                        if not slot or not slot[1] or slot[2]!=task["session"]:continue
                        job=c.execute("select state,spec from jobs where id=?",(slot[0],)).fetchone()
                    if not job or job[0]!="running" or slot[0]==task["initial_job"]:continue
                    spec=json.loads(job[1]);
                    if spec.get("resumeOf")!=task["root"] or spec.get("resumeSession")!=task["session"] or spec.get("client")!=task["client"]:raise ValueError("recovered binding mismatch")
                    if entry.get("job")==slot[0]:continue
                    if not operation_free(task):continue
                    if not ev:continue
                    if ev["ledger"]["state"]=="absent" and task["phase"]!="accepted":raise ValueError("missing operation journal")
                    if task["phase"]=="pre" and ev["ledger"]["state"]=="pending":
                        # The original tool is no longer holding its lock. If a
                        # model repeats the old pre-commit command, let the
                        # idempotent tool proceed instead of waiting forever.
                        (Path(task["directory"])/(task["operation"]+".release")).touch(exist_ok=True)
                    screen=relay(slot[0],"read") or {};tail=screen.get("text","")[-1200:]
                    if "❯" not in tail or any(x in tail for x in ("esc to interrupt","Ctrl+C cancel","formulating...")):continue
                    # The terminal check can take several seconds. Inspect the
                    # history again before asking for any tool action.
                    ev=evidence(task)
                    if not ev or not operation_free(task) or ev["done"]:continue
                    nonce="RECOV"+uuid.uuid4().hex[:8].upper();prompt=resume_prompt(task,nonce,ev)
                    entry.pop("note",None)
                    entry.update(state="preparing",job=slot[0],nonce=nonce);atomic_json(state_path,state)
                    relay(slot[0],"send",prompt)
                    screen=relay(slot[0],"read") or {}
                    if nonce not in screen.get("text","")[-3000:]:raise RuntimeError("input destination not verified")
                    entry["state"]="submit_uncertain";atomic_json(state_path,state)
                    relay(slot[0],"enter")
                    entry["state"]="submitted";atomic_json(state_path,state)
                except (ValueError,sqlite3.Error,OSError,RuntimeError,TimeoutError) as exc:
                    next_state=failure_state(entry.get("state"),exc)
                    if next_state=="waiting":
                        entry["read_retries"]=entry.get("read_retries",0)+1
                        entry["note"]="只读检查暂不可用，将重试";atomic_json(state_path,state)
                    else:
                        entry.update(state=next_state,note=type(exc).__name__);atomic_json(state_path,state)
            if all(v["state"] in ("complete","complete_with_duplicates","ambiguous","blocked") for v in state.values()):break
            time.sleep(1)
    return state


if __name__=="__main__":
    a=argparse.ArgumentParser();a.add_argument("manifest");a.add_argument("--timeout",type=int,default=240);args=a.parse_args();result=run(args.manifest,args.timeout)
    print(json.dumps({k:v["state"] for k,v in result.items()},ensure_ascii=False))
