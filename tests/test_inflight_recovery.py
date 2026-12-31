import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest
import json
import fcntl
import shlex
from unittest.mock import patch

spec=importlib.util.spec_from_file_location("inflight_recovery",Path(__file__).resolve().parents[1]/"inflight_recovery.py")
recovery=importlib.util.module_from_spec(spec);spec.loader.exec_module(recovery)


class RecoveryTest(unittest.TestCase):
    def test_hermes_post_only_requests_original_cached_result(self):
        task=dict(client="hermes",phase="post",directory="/tmp/test case",task="TASK00001",
                  operation="OPERATION01",marker="MARKER001")
        command=shlex.join(["/usr/bin/python3",str(recovery.TOOL),"--directory",task["directory"],
                            "--task",task["task"],"--operation",task["operation"],"--marker",task["marker"],"--phase","post"])
        ev=dict(tool_results=0,ledger=dict(state="committed",effects=1),users=["local test "+command])
        prompt=recovery.resume_prompt(task,"RECOV1",ev)
        self.assertIn("仅在没有回执",prompt)
        self.assertIn("OPERATION01",prompt)
        self.assertNotIn("--phase",prompt)
        self.assertNotIn("inflight_tool.py",prompt)
        for invalid in (dict(ev,ledger=dict(state="pending",effects=0)),dict(ev,users=[]),
                        dict(ev,users=[command.replace("OPERATION01","OPERATION02")])):
            with self.assertRaises(ValueError):
                recovery.resume_prompt(task,"RECOV1",invalid)

    def test_receipt_already_available_means_no_command(self):
        for client in ("hermes","claude"):
            task=dict(client=client,phase="post",directory="/case",task="TASK00001",operation="OPERATION01",marker="MARKER001")
            prompt=recovery.resume_prompt(task,"RECOV1",dict(tool_results=1))
            self.assertIn("禁止调用任何工具",prompt)
            self.assertNotIn("inflight_tool.py",prompt)

    def test_counts_repeated_results_even_inside_one_message(self):
        with tempfile.TemporaryDirectory() as r,patch.object(recovery,"ROOT",Path(r)):
            p=Path(r)/"profiles"/"root";p.mkdir(parents=True)
            task=dict(root="root",session="abc",client="hermes",task="TASK00001",operation="OPERATION01",marker="MARKER001")
            payload="TASK00001 OPERATION01 MARKER001 42"
            with sqlite3.connect(p/"state.db") as db:
                db.execute("create table messages(id integer primary key, session_id text, role text, content text)")
                db.executemany("insert into messages(session_id,role,content) values('abc',?,?)",
                               [("tool",("TOOL_RESULT "+payload+"\n")*2),("assistant",("完成 "+payload+"\n")*2)])
            with patch.object(recovery,"ledger",return_value={"result":42}):
                ev=recovery.evidence(task)
            self.assertEqual((ev["tool_results"],ev["done"]),(2,2))

    def test_collects_one_result_and_rejects_changed_binding(self):
        task={"task":"TASK00001","operation":"OPERATION01","marker":"MARKER001"}
        with tempfile.TemporaryDirectory() as root:
            db=Path(root)/"receipts.sqlite3"
            recovery.collect_once(db,task,42);recovery.collect_once(db,task,42)
            with sqlite3.connect(db) as c:self.assertEqual(c.execute("select count(*) from receipts").fetchone()[0],1)
            with self.assertRaises(ValueError):recovery.collect_once(db,task,43)
            with self.assertRaises(ValueError):recovery.collect_once(db,dict(task,task="TASK00002"),42)

    def test_read_retry_does_not_replay_ambiguous_delivery(self):
        self.assertEqual(recovery.failure_state("waiting",TimeoutError()),"waiting")
        self.assertEqual(recovery.failure_state("waiting",sqlite3.OperationalError("busy")),"waiting")
        self.assertEqual(recovery.failure_state("preparing",TimeoutError()),"ambiguous")
        self.assertEqual(recovery.failure_state("submit_uncertain",TimeoutError()),"ambiguous")
        self.assertEqual(recovery.failure_state("waiting",ValueError()),"blocked")

    def test_interrupted_delivery_stays_ambiguous_and_lock_prevents_replay(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root);case=p/"case";case.mkdir();task={"task":"TASK00001","operation":"OPERATION01","marker":"MARKER001","client":"hermes","root":"a"*16,"directory":str(case)}
            manifest=p/"manifest.json";manifest.write_text(json.dumps([task]));state=p/"recovery-state.json";original={task["task"]:{"state":"submit_uncertain"}};state.write_text(json.dumps(original))
            with (p/"recovery.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                with self.assertRaises(OSError):recovery.run(manifest,timeout=0)
                self.assertEqual(json.loads(state.read_text()),original)
            result=recovery.run(manifest,timeout=1)
            self.assertEqual(result[task["task"]]["state"],"ambiguous")


if __name__=="__main__":unittest.main()
