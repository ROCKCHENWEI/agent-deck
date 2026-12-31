import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

TOOL=Path(__file__).resolve().parents[1]/"inflight_tool.py"


class IdempotentToolTest(unittest.TestCase):
    def test_interrupted_before_and_after_commit(self):
        for phase,expected_before in (("pre",0),("post",1)):
            with self.subTest(phase=phase),tempfile.TemporaryDirectory() as temp:
                base=[sys.executable,str(TOOL),"--directory",temp,"--task","TASKABC01","--operation","OPABC0001","--marker","MARKER001"]
                p=subprocess.Popen([*base,"--phase",phase],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,text=True)
                self.addCleanup(lambda: p.poll() is None and p.kill())
                ready=Path(temp)/"OPABC0001.ready.json"
                for _ in range(100):
                    if ready.exists():break
                    time.sleep(.02)
                self.assertTrue(ready.exists())
                with sqlite3.connect(Path(temp)/"operations.sqlite3") as db:
                    self.assertEqual(db.execute("select count(*) from effects").fetchone()[0],expected_before)
                p.kill();p.wait(timeout=5)
                result=subprocess.run([*base,"--phase","immediate"],capture_output=True,text=True,timeout=5,check=True)
                self.assertIn("TOOL_RESULT TASKABC01 OPABC0001 MARKER001",result.stdout)
                with sqlite3.connect(Path(temp)/"operations.sqlite3") as db:
                    self.assertEqual(db.execute("select count(*) from attempts").fetchone()[0],2)
                    self.assertEqual(db.execute("select count(*) from effects").fetchone()[0],1)

    def test_concurrent_retry_cannot_bypass_live_operation(self):
        with tempfile.TemporaryDirectory() as temp:
            base=[sys.executable,str(TOOL),"--directory",temp,"--task","TASKABC01","--operation","OPABC0001","--marker","MARKER001"]
            p=subprocess.Popen([*base,"--phase","pre"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.addCleanup(lambda: p.poll() is None and p.kill())
            ready=Path(temp)/"OPABC0001.ready.json"
            for _ in range(100):
                if ready.exists():break
                time.sleep(.02)
            self.assertTrue(ready.exists())
            other=subprocess.run([*base,"--phase","immediate"],capture_output=True,text=True,timeout=5)
            self.assertNotEqual(other.returncode,0)
            with sqlite3.connect(Path(temp)/"operations.sqlite3") as db:
                self.assertEqual(db.execute("select count(*) from effects").fetchone()[0],0)
            p.kill();p.wait(timeout=5)


if __name__=="__main__":unittest.main()
