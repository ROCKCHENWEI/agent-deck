#!/usr/bin/python3
"""Idempotent, local-only operation used for interrupted-tool recovery tests."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import time


def valid(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Z0-9]{8,40}", value)


def run(directory, task, operation, marker, phase, wait_seconds=300):
    if not all(valid(x) for x in (task,operation,marker)) or phase not in ("pre","post","immediate"):
        raise ValueError("invalid synthetic operation")
    directory=Path(directory).resolve()
    if not directory.is_dir(): raise ValueError("test directory missing")
    database=directory/"operations.sqlite3"
    with (directory/(operation+".lock")).open("a") as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError: raise RuntimeError("operation already in progress")
        with sqlite3.connect(database,timeout=5) as db:
            db.executescript("""
                create table if not exists operations(op text primary key,task text not null,marker text not null,state text not null,result integer);
                create table if not exists attempts(id integer primary key autoincrement,op text not null,phase text not null,state text not null,pid integer not null,created real not null);
                create table if not exists effects(op text primary key,task text not null,result integer not null);
            """)
            with db:
                db.execute("insert or ignore into operations values(?,?,?,'pending',null)",(operation,task,marker))
                entry=db.execute("select task,marker,state,result from operations where op=?",(operation,)).fetchone()
                if entry[:2]!=(task,marker):raise ValueError("operation binding mismatch")
                cur=db.execute("insert into attempts(op,phase,state,pid,created) values(?,?,?, ?,?)",(operation,phase,"started",os.getpid(),time.time()))
                attempt=cur.lastrowid
            def mark(state):
                with db: db.execute("update attempts set state=? where id=?",(state,attempt))
            def barrier(stage):
                mark(stage)
                payload={"task":task,"operation":operation,"stage":stage,"pid":os.getpid(),"attempt":attempt}
                target=directory/(operation+".ready.json");temp=directory/(operation+".ready.tmp")
                temp.write_text(json.dumps(payload));os.replace(temp,target)
                deadline=time.monotonic()+wait_seconds
                while not (directory/(operation+".release")).exists():
                    if time.monotonic()>deadline: raise TimeoutError("test barrier timed out")
                    time.sleep(.1)
            if entry[2]!="committed":
                if phase=="pre":barrier("before_commit")
                value=sum(ord(c) for c in operation)%100000
                with db:
                    db.execute("insert or ignore into effects values(?,?,?)",(operation,task,value))
                    db.execute("update operations set state='committed',result=? where op=?",(value,operation))
                if phase=="post":barrier("after_commit_before_receipt")
            else:
                value=entry[3]
            result=f"TOOL_RESULT {task} {operation} {marker} {value}"
            print(result,flush=True)
            mark("returned")
            return result


def main():
    p=argparse.ArgumentParser();p.add_argument("--directory",required=True);p.add_argument("--task",required=True);p.add_argument("--operation",required=True);p.add_argument("--marker",required=True);p.add_argument("--phase",choices=("pre","post","immediate"),required=True)
    a=p.parse_args();run(a.directory,a.task,a.operation,a.marker,a.phase)


if __name__=="__main__":main()
