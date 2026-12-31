"""Local fixtures only. Never invoke a real shell in cmux, an agent or a provider."""
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE=Path(__file__).resolve().parents[1]
loader=importlib.machinery.SourceFileLoader("deck",str(BASE/"acc"))
deck=importlib.util.module_from_spec(importlib.util.spec_from_loader("deck",loader))
loader.exec_module(deck)
import routes
import probe

def dummy_secret(client,brand):
    return "fixture-not-a-key-"+client+"-"+brand.lower()

class System(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.project=self.root/"门店 A ' ; &"
        self.project.mkdir()
        routes.DB=self.root/"cc-switch.db"
        deck.ROOT=self.root/"data"
        self.db=deck.connect()
        self.addCleanup(self.db.close)
        self.cards=sqlite3.connect(routes.DB)
        self.addCleanup(self.cards.close)
        self.cards.execute("create table providers(app_type,id,name,settings_config,meta)")
        self.specs=[]
        for family in routes.FAMILIES:
            for client in routes.CLIENTS:
                model=family.lower()+"-test"
                url="https://"+family.lower()+".invalid/"+client
                key=dummy_secret(client,family)
                if client=="hermes":
                    cfg={"name":family,"base_url":url,"api_key":key,"model":model,"models":[model],
                         "api_mode":"chat_completions"}
                else:
                    cfg={"env":{"ANTHROPIC_MODEL":model,"ANTHROPIC_BASE_URL":url,
                                "ANTHROPIC_AUTH_TOKEN":key,"ANTHROPIC_DEFAULT_OPUS_MODEL":"another-model"}}
                self.cards.execute("insert into providers values(?,?,?,?,?)",
                    (client,family,family,json.dumps(cfg),"{}"))
                self.specs.append(dict(client=client,provider=family,model=model,cwd=str(self.project),
                                       task="literal $(echo xyz); --help ' 多行\n测试"))
        self.cards.commit()
        self.rows=deck.normalize(self.specs)
        self.stub=self.root/"fixture"
        self.stub.write_text("""#!/usr/bin/python3
import json,os,sys
from pathlib import Path
env=os.environ
home=Path(env.get('HERMES_HOME') or env['CLAUDE_CONFIG_DIR'])
model=sys.argv[sys.argv.index('--model')+1]
if 'HERMES_HOME' in env:
    entry=json.loads((home/'config.yaml').read_text())['providers']['deck']
    assert entry['default_model']==model and entry['key_env']=='DECK_PROVIDER_KEY'
    assert 'ANTHROPIC_AUTH_TOKEN' not in env
    assert sys.argv[sys.argv.index('--provider')+1]=='custom:deck'
    url=entry['base_url']
    key=env[entry['key_env']]
else:
    assert env['ANTHROPIC_DEFAULT_OPUS_MODEL']==model
    assert 'ANTHROPIC_API_KEY' not in env and 'DECK_PROVIDER_KEY' not in env
    url=env['ANTHROPIC_BASE_URL']
    key=env['ANTHROPIC_AUTH_TOKEN']
assert 'OPENAI_API_KEY' not in env and 'CLAUDE_CODE_OAUTH_TOKEN' not in env
assert key=='fixture-not-a-key-'+url.split('/')[-1]+'-'+model.split('-')[0]
assert url=='https://'+model.split('-')[0]+'.invalid/'+('hermes' if 'HERMES_HOME' in env else 'claude')
assert "literal $(echo xyz)" in sys.argv[-1]
(home/'verified').write_text(model)
""")
        self.stub.chmod(0o700)
        self.fake=patch.object(deck,"binary",return_value=str(self.stub))
        self.fake.start()
        self.addCleanup(self.fake.stop)
        self.addCleanup(patch.stopall)

    def online(self):
        with self.db:
            self.db.execute("insert or replace into bridge values(1,?)",(deck.now(),))

    def test_concurrent_ten(self):
        before=routes.DB.read_bytes()
        inherited=dict(os.environ,ANTHROPIC_API_KEY='wrong',ANTHROPIC_AUTH_TOKEN='wrong',
                       OPENAI_API_KEY='wrong',HERMES_HOME='wrong',DECK_PROVIDER_KEY='wrong',
                       CLAUDE_CODE_OAUTH_TOKEN='wrong')
        children=[]
        for i,r in enumerate(self.rows):
            home=deck.ROOT/"profiles"/str(i)
            args,env=routes.client_args(r,home,str(self.stub),inherited)
            self.assertNotIn("fixture-not-a-key",repr(args))
            children.append((subprocess.Popen(args,env=env,cwd=r['cwd']),home,r))
        self.assertEqual([p.wait(timeout=8) for p,_,_ in children],[0]*10)
        for p,home,r in children:
            self.assertEqual((home/"verified").read_text(),r["model"])
        self.assertEqual(before,routes.DB.read_bytes())
        self.assertNotIn("fixture-not-a-key",json.dumps(routes.inventory()))
        for f in deck.ROOT.rglob("*"):
            if f.is_file():
                self.assertNotIn(b"fixture-not-a-key",f.read_bytes())

    def test_mixed_batch_lifecycle(self):
        self.online()
        rows=deck.normalize([self.specs[0],dict(self.specs[1],layout="workspace"),self.specs[0]])
        ids=deck.queue(self.db,rows)["ids"]
        self.assertEqual(len(set(ids)),3)
        deck.operate(self.db,"stop",{"id":ids[2]})
        calls=[]
        def fake(*args):
            calls.append(args)
            return {"window_id":"a"*32} if args[0]=="new-window" else {}
        with patch.object(deck,"cmux",fake):
            while deck.bridge_step(self.db):
                pass
        self.assertEqual([s[0] for s in calls],["new-window","new-workspace","new-workspace"])
        self.assertIn("a"*32,calls[1])
        self.assertNotIn("--window",calls[2])
        self.assertNotIn("fixture-not-a-key",repr(calls))
        self.assertNotIn("literal",repr(calls))
        with patch.dict(os.environ,{"CMUX_WORKSPACE_ID":"b"*32}),patch.object(deck.signal,"signal"):
            deck.worker(self.db,ids[0])
            with self.assertRaises(routes.Problem):
                deck.worker(self.db,ids[0])
        states=[j["state"] for j in deck.snapshot(self.db)["jobs"]]
        self.assertEqual(states,["stopped","opening","done"])

    def test_glm_hermes_binding_and_save(self):
        with self.cards:
            self.cards.execute("update providers set settings_config=replace(settings_config,'https://glm.invalid/hermes','https://open.bigmodel.cn/api/paas/v4') where id='GLM' and app_type='hermes'")
        row=dict(self.specs[1],glmAnthropic=True)
        deck.operate(self.db,"save",dict(name="六窗",rows=[row]))
        normalized=deck.operate(self.db,"load",dict(name="六窗"))[0]
        self.assertTrue(normalized["glmAnthropic"])
        self.assertEqual(normalized["task"],"")
        home=self.root/"profiles/route"
        args,env=routes.client_args(normalized,home,str(self.stub),{})
        cfg=json.loads((home/"config.yaml").read_text())["providers"]["deck"]
        self.assertEqual(cfg["base_url"],"https://open.bigmodel.cn/api/anthropic")
        self.assertEqual(cfg["api_mode"],"anthropic_messages")
        self.assertEqual(cfg["default_model"],row["model"])
        self.assertEqual(env["DECK_PROVIDER_KEY"],dummy_secret("hermes","GLM"))
        self.assertNotIn(env["DECK_PROVIDER_KEY"],repr(args)+repr(cfg))
        regular=deck.normalize([self.specs[1]])[0]
        self.assertEqual(routes.check_binding(regular)[1][0],"https://open.bigmodel.cn/api/paas/v4")
        for i in (0,3):
            with self.assertRaises(routes.Problem):
                deck.normalize([dict(self.specs[i],glmAnthropic=True)])

    def test_kimi_source_is_scoped_and_not_saved(self):
        env={"ANTHROPIC_BASE_URL":"https://api.kimi.com/coding","ANTHROPIC_MODEL":"k3.2-flash[1m]",
             "ANTHROPIC_API_KEY":"fixture-old-api-key","ANTHROPIC_AUTH_TOKEN":"fixture-new-token"}
        with self.cards:
            self.cards.execute("update providers set settings_config=?,meta=? where id='Kimi' and app_type='claude'",
                (json.dumps({"env":env}),json.dumps({"apiKeyField":"ANTHROPIC_API_KEY"})))
        spec=dict(self.specs[2],model=env["ANTHROPIC_MODEL"],task="")
        regular=deck.normalize([spec])[0]
        self.assertEqual(routes.check_binding(regular)[1][-1],env["ANTHROPIC_API_KEY"])
        deck.operate(self.db,"save",dict(name="Kimi",rows=[dict(spec,kimiTokenAsKey=True)]))
        fixed=deck.operate(self.db,"load",dict(name="Kimi"))[0]
        self.assertTrue(fixed["kimiTokenAsKey"])
        args,child=routes.client_args(fixed,self.root/"profiles/kimi",str(self.stub),env)
        self.assertEqual(child["ANTHROPIC_API_KEY"],env["ANTHROPIC_AUTH_TOKEN"])
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN",child)
        self.assertEqual(child["CLAUDE_CODE_AUTO_COMPACT_WINDOW"],"1048576")
        self.assertEqual(child["ANTHROPIC_DEFAULT_SONNET_MODEL"],spec["model"])
        for secret in ("fixture-new-token","fixture-old-api-key"):
            self.assertNotIn(secret,repr(args)+repr(fixed)+repr(routes.inventory()))
        for i in (0,3):
            with self.assertRaises(routes.Problem):
                deck.normalize([dict(self.specs[i],kimiTokenAsKey=True)])

    def test_context_marker_only_for_claude(self):
        self.assertEqual(probe.wire_model("claude","k3.2-flash[1m]"),"k3.2-flash")
        self.assertEqual(probe.wire_model("claude","k3.2-flash"),"k3.2-flash")
        self.assertEqual(probe.wire_model("hermes","k3.2-flash[1m]"),"k3.2-flash[1m]")

    def test_interactive_control_requires_explicit_opt_in(self):
        self.assertNotIn("interactiveControl", deck.normalize([self.specs[0]])[0])
        self.assertTrue(deck.normalize([dict(self.specs[0], interactiveControl=True)])[0]["interactiveControl"])

    def test_recover_stale_session_checks_ownership_and_avoids_duplicate(self):
        self.online()
        row=deck.normalize([dict(self.specs[0],task="")])[0]
        jid=deck.queue(self.db,[row])["ids"][0]
        session="00000000-1111-2222-3333-444444444444"
        home=deck.ROOT/"profiles"/jid
        path=home/"projects"/"fixture"/(session+".jsonl")
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"sessionId":session,"cwd":row["cwd"]})+"\n")
        with self.db:
            self.db.execute("update jobs set state='running',beat=? where id=?",(deck.now()-60,jid))
        with patch.object(deck,"worker_active",return_value=True):
            with self.assertRaises(routes.Problem):
                deck.recover(self.db,[{"id":jid,"session":session}])
        with patch.object(deck,"profile_in_use",return_value=True):
            with self.assertRaises(routes.Problem):
                deck.recover(self.db,[{"id":jid,"session":session}])
        self.assertEqual(self.db.execute("select state from jobs where id=?",(jid,)).fetchone()[0],"running")
        with patch.object(deck,"profile_in_use",return_value=False):
            recovered=deck.recover(self.db,[{"id":jid,"session":session}])
            with self.assertRaises(routes.Problem):
                deck.recover(self.db,[{"id":jid,"session":session}])
        saved=json.loads(self.db.execute("select spec from jobs where id=?",(recovered["ids"][0],)).fetchone()[0])
        self.assertEqual((saved["resumeOf"],saved["resumeSession"]),(jid,session))
        self.assertTrue(saved["interactiveControl"])
        self.assertEqual(self.db.execute("select state from jobs where id=?",(jid,)).fetchone()[0],"lost")

    def test_resume_preserves_hermes_config(self):
        row=self.rows[1]; home=self.root/"profiles"/"resume"; home.mkdir(parents=True)
        (home/"config.yaml").write_text("original settings")
        with patch.object(routes,"verify_hermes_resume") as verify:
            args,env=routes.client_args(row,home,str(self.stub),{},resume=True)
        verify.assert_called_once()
        self.assertEqual((home/"config.yaml").read_text(),"original settings")
        self.assertEqual(env["HERMES_HOME"],str(home))

    def test_recovery_file_scope_limits_tools_only_when_requested(self):
        for i in (0,1):
            row=dict(self.rows[i],task="",toolScope="file")
            args,_=routes.client_args(row,self.root/"scope"/str(i),str(self.stub),{})
            if row["client"]=="claude":
                self.assertEqual(args[args.index("--tools")+1],"Read,Write")
            else:
                self.assertEqual(args[args.index("--toolsets")+1],"file")
                self.assertIn("--ignore-rules",args)

    def test_watch_recovers_only_failures_without_replaying_task(self):
        self.online(); row=deck.normalize([dict(self.specs[0],task="")])[0]
        root=deck.queue(self.db,[row])["ids"][0]; session="00000000-1111-2222-3333-444444444444"
        home=deck.ROOT/"profiles"/root; f=home/"projects"/"fixture"/(session+".jsonl");f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"sessionId":session,"cwd":row["cwd"]})+"\n")
        with self.db:
            self.db.execute("update jobs set state='lost' where id=?",(root,))
        jid=deck.queue(self.db,[dict(row,resumeOf=root,resumeSession=session)])["ids"][0]
        with self.db:
            self.db.execute("update jobs set state='running',beat=? where id=?",(deck.now(),jid))
        with patch.object(deck,"current_child",return_value=(12345,"start","fixture")):deck.watch_enable(self.db,[jid])
        deck.watch_step(self.db)
        self.assertEqual(self.db.execute("select current_id from recovery_watch where root=?",(root,)).fetchone()[0],jid)
        with self.db:self.db.execute("update jobs set state='failed',note='crash' where id=?",(jid,))
        with patch.object(deck,"profile_in_use",return_value=False),patch.object(deck,"worker_active",return_value=False),patch.object(deck,"client_alive",return_value=False):deck.watch_step(self.db)
        new=self.db.execute("select current_id from recovery_watch where root=?",(root,)).fetchone()[0]
        self.assertNotEqual(new,jid)
        spec=json.loads(self.db.execute("select spec from jobs where id=?",(new,)).fetchone()[0])
        self.assertEqual((spec["resumeOf"],spec["resumeSession"],spec["task"]),(root,session,""))
        stopped=deck.operate(self.db,"stop",{"id":jid});self.assertEqual(stopped["stop"],new)
        deck.watch_step(self.db)
        self.assertEqual(tuple(self.db.execute("select enabled,current_id from recovery_watch where root=?",(root,)).fetchone()),(0,new))

    def test_watch_waits_for_bridge_and_live_worker(self):
        self.online(); row=deck.normalize([dict(self.specs[0],task="")])[0]
        root=deck.queue(self.db,[row])["ids"][0]; session="00000000-1111-2222-3333-444444444444"
        home=deck.ROOT/"profiles"/root; f=home/"projects"/"fixture"/(session+".jsonl");f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"sessionId":session,"cwd":row["cwd"]})+"\n")
        with self.db:
            self.db.execute("update jobs set state='lost' where id=?",(root,))
        jid=deck.queue(self.db,[dict(row,resumeOf=root,resumeSession=session)])["ids"][0]
        with self.db:self.db.execute("update jobs set state='running',beat=? where id=?",(deck.now(),jid))
        with patch.object(deck,"current_child",return_value=(12345,"start","fixture")):deck.watch_enable(self.db,[jid])
        with self.db:self.db.execute("update jobs set beat=? where id=?",(deck.now()-40,jid))
        with patch.object(deck,"worker_active",return_value=True):deck.watch_step(self.db)
        self.assertEqual(tuple(self.db.execute("select current_id,attempts from recovery_watch where root=?",(root,)).fetchone()),(jid,0))
        with patch.object(deck,"worker_active",return_value=False),patch.object(deck,"client_alive",return_value=True):deck.watch_step(self.db)
        self.assertEqual(tuple(self.db.execute("select current_id,attempts from recovery_watch where root=?",(root,)).fetchone()),(jid,0))
        with self.db:self.db.execute("delete from bridge")
        with patch.object(deck,"worker_active",return_value=False),patch.object(deck,"client_alive",return_value=False):deck.watch_step(self.db)
        self.assertEqual(tuple(self.db.execute("select current_id,attempts from recovery_watch where root=?",(root,)).fetchone()),(jid,0))

    def test_client_identity_survives_exec_but_not_pid_reuse(self):
        slot={"client_pid":123,"client_start":"start-a","client_comm":"client-a"}
        with patch.object(deck,"process_identity",return_value=("start-a","client-a",1)):
            self.assertTrue(deck.client_alive(slot))
        with patch.object(deck,"process_identity",return_value=("start-a","client-after-exec",1)):
            self.assertTrue(deck.client_alive(slot))
        with patch.object(deck,"process_identity",return_value=("start-b","client-a",1)):
            self.assertFalse(deck.client_alive(slot))
        self.assertIsNone(deck.client_alive({"client_pid":0,"client_start":"","client_comm":""}))

    def test_process_identity_uses_fixed_locale_and_timezone(self):
        from types import SimpleNamespace
        calls=[]
        def fake(args,**kwargs):
            calls.append(kwargs["env"])
            value={"lstart=":"Thu Dec 31 07:00:00 2026","comm=":"/bin/sh","ppid=":"7"}[args[-1]]
            return SimpleNamespace(returncode=0,stdout=value)
        with patch.object(deck.subprocess,"run",side_effect=fake):
            self.assertEqual(deck.process_identity(123),("Thu Dec 31 07:00:00 2026","/bin/sh",7))
        self.assertTrue(all(x.get("LC_ALL")=="C" and x.get("TZ")=="UTC" for x in calls))

    def test_bridge_guard_lock_and_queue_prevent_duplicates(self):
        import fcntl
        deck.ROOT.mkdir(parents=True,exist_ok=True)
        self.assertTrue(deck.bridge_lock_available())
        with (deck.ROOT/"bridge.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertFalse(deck.bridge_lock_available())
        self.online();row=dict(self.rows[0],bridgeGuard=True)
        deck.queue(self.db,[row])
        with self.assertRaises(routes.Problem):deck.queue(self.db,[row])

    def test_watch_respects_stop_racing_with_recovery(self):
        self.online(); row=deck.normalize([dict(self.specs[0],task="")])[0]
        root=deck.queue(self.db,[row])["ids"][0]; session="00000000-1111-2222-3333-444444444444"
        home=deck.ROOT/"profiles"/root; f=home/"projects"/"fixture"/(session+".jsonl");f.parent.mkdir(parents=True)
        f.write_text(json.dumps({"sessionId":session,"cwd":row["cwd"]})+"\n")
        with self.db:self.db.execute("update jobs set state='lost' where id=?",(root,))
        jid=deck.queue(self.db,[dict(row,resumeOf=root,resumeSession=session)])["ids"][0]
        with self.db:self.db.execute("update jobs set state='running',beat=? where id=?",(deck.now(),jid))
        with patch.object(deck,"current_child",return_value=(12345,"start","fixture")):deck.watch_enable(self.db,[jid])
        with self.db:self.db.execute("update jobs set state='failed' where id=?",(jid,))
        def stop_during_check(_):
            deck.operate(self.db,"stop",{"id":jid});return False
        with patch.object(deck,"worker_active",return_value=False),patch.object(deck,"client_alive",return_value=False),patch.object(deck,"profile_in_use",side_effect=stop_during_check):deck.watch_step(self.db)
        self.assertEqual(tuple(self.db.execute("select enabled,current_id from recovery_watch where root=?",(root,)).fetchone()),(0,jid))

    def test_kimi_hermes_disables_unsupported_auxiliary_title(self):
        row = dict(self.rows[3], model="k3.2-flash")
        card = {"client":"hermes", "mode":"chat_completions"}
        with patch.object(routes, "check_binding", return_value=(card, ("https://api.kimi.com/coding/v1", "DECK_PROVIDER_KEY", "fixture-secret"))):
            home = self.root / "profiles" / "kimi-hermes"
            routes.client_args(row, home, str(self.stub), {})
            cfg = json.loads((home / "config.yaml").read_text())
            self.assertFalse(cfg["auxiliary"]["title_generation"]["enabled"])
        with patch.object(routes, "check_binding", return_value=(card, ("https://other.invalid/v1", "DECK_PROVIDER_KEY", "fixture-secret"))):
            home = self.root / "profiles" / "other-hermes"
            routes.client_args(row, home, str(self.stub), {})
            cfg = json.loads((home / "config.yaml").read_text())
            self.assertNotIn("auxiliary", cfg)

    def test_retry_requires_explicit_rebind_for_new_model(self):
        self.online()
        previous=deck.verify_rows(self.db,[self.specs[3]])
        jid=deck.queue(self.db,previous)["ids"][0]
        with self.db:
            self.db.execute("update jobs set state='failed',win=? where id=?",("d"*32,jid))
        with self.cards:
            self.cards.execute("update providers set settings_config=replace(settings_config,'kimi-test','k3.2-flash') where id='Kimi' and app_type='hermes'")
        new=dict(self.specs[3],model='k3.2-flash')
        with self.assertRaises(routes.Problem):
            deck.verify_rows(self.db,[new],jid)
        retry=deck.verify_rows(self.db,[new],jid,rebind=True)[0]
        self.assertEqual(retry["retryWindow"],"d"*32)
        self.assertEqual(retry["model"],"k3.2-flash")
        for row in (dict(new,custom=True,model="different"),self.specs[2]):
            with self.assertRaises(routes.Problem):
                deck.verify_rows(self.db,[row],jid,rebind=True)
        with self.cards:
            self.cards.execute("update providers set settings_config=replace(settings_config,'kimi.invalid','elsewhere.invalid') where id='Kimi' and app_type='hermes'")
        with self.assertRaises(routes.Problem):
            deck.verify_rows(self.db,[new],jid,rebind=True)

    def test_isolation_binds_original_windows_and_rejects_reuse(self):
        self.online()
        specs=self.specs[:6]
        ids=deck.queue(self.db,deck.verify_rows(self.db,specs))["ids"]
        with self.db:
            for i,jid in enumerate(ids,1):
                self.db.execute("update jobs set state='done',win=? where id=?",(str(i)*32,jid))
        rows=deck.isolation_rows(self.db,specs,",".join(ids))
        self.assertEqual({r["echoCount"] for r in rows},{6})
        self.assertEqual(len({r["echo"] for r in rows}),6)
        self.assertEqual(len({r["echoGroup"] for r in rows}),1)
        self.assertTrue(all(probe.MARKER.fullmatch(r["echo"]) and r["probe"] and not r["task"] for r in rows))
        self.assertEqual([r["retryOf"] for r in rows],ids)
        with self.assertRaises(routes.Problem):
            deck.isolation_rows(self.db,specs,",".join(reversed(ids)))
        with self.assertRaises(routes.Problem):
            deck.isolation_rows(self.db,[specs[0]]*2,",".join([ids[0]]*2))
        with self.assertRaises(routes.Problem):
            deck.isolation_rows(self.db,specs,",".join(ids[:3]))

    def test_echo_is_exact_and_rejects_other_windows(self):
        expected="Q01ABCDEF"
        wrong="Q022426FA"
        def result(text):
            return probe.echo_result({"choices":[{"message":{"content":text}}]},"chat_completions",expected)
        self.assertEqual(result(expected),("匹配",expected))
        self.assertEqual(result(wrong),("出现其他校验码",wrong))
        self.assertEqual(result(expected+" "+wrong),("出现其他校验码",wrong))
        self.assertNotEqual(result("This is "+expected)[0],"匹配")
        self.assertNotEqual(result(None)[0],"匹配")
        self.assertEqual(probe.echo_result({"content":[{"type":"text","text":expected}]},
                                          "anthropic",expected),("匹配",expected))

    def test_window_ownership_requires_workspace_and_surface(self):
        win,ws,surface="a"*32,"b"*32,"c"*32
        with patch.object(deck,"cmux",side_effect=[{"workspaces":[ws]},{"surfaces":[surface]}]):
            deck.confirm_cmux_window(win,ws,surface)
        for results in (([win],[surface]),([ws],[win])):
            with patch.object(deck,"cmux",side_effect=results),self.assertRaises(routes.Problem):
                deck.confirm_cmux_window(win,ws,surface)

    def test_probe_response_requires_exact_returned_id(self):
        key="test-key"
        def result(body,status=200):
            return probe.classify(status,body,"chat_completions",key,"glm-5.1")
        response=dict(choices=[{"message":{"content":"OK"}}])
        self.assertEqual(result(dict(response,model="glm-5.1")),("匹配","glm-5.1"))
        self.assertEqual(result(dict(response,model="glm-5.3")),("模型 ID 不一致","glm-5.3"))
        self.assertNotEqual(result(response)[0],"匹配")
        self.assertNotEqual(result({"model":"glm-5.1"})[0],"匹配")
        self.assertEqual(result({"error":{"message":"invalid authentication"}},401)[0],"鉴权失败")
        self.assertEqual(result({"error":{"message":"insufficient quota"}},429)[0],"余额或配额不足")
        self.assertEqual(result(dict(response,model=key))[1],"")
        self.assertNotIn(key,repr(result({"error":{"message":key}},401)))
        self.assertEqual(probe.classify(200,dict(model="m",type="message",content=[]),
                                       "anthropic_messages",key,"m"),("匹配","m"))

    def test_verify_drops_task_and_retry_is_scoped(self):
        self.online()
        rows=deck.verify_rows(self.db,self.specs)
        self.assertTrue(all(r["probe"] and not r["task"] for r in rows))
        jid=deck.queue(self.db,rows)["ids"][1]
        with self.assertRaises(routes.Problem):
            deck.verify_rows(self.db,self.specs,jid)
        with self.db:
            self.db.execute("update jobs set state='failed',win=? where id=?",("d"*32,jid))
        retry=deck.verify_rows(self.db,self.specs,jid)
        self.assertEqual(len(retry),1)
        self.assertEqual((retry[0]["retryWindow"],retry[0]["key"]),("d"*32,rows[1]["key"]))
        for invalid in ([self.specs[0]],self.specs+self.specs):
            with self.assertRaises(routes.Problem):
                deck.verify_rows(self.db,invalid,jid)
        self.assertNotIn("retryWindow",deck.normalize(retry)[0])

    def test_matrix_coverage(self):
        args = dict(cwd=str(self.project),layout="window",family=routes.FAMILIES)
        self.assertEqual(len(deck.matrix(**args)),10)
        self.assertEqual(len(deck.matrix(**args,all_models=True)),15)
        self.assertEqual(len(deck.matrix(**args,client=["hermes"])),5)
        with self.cards:
            self.cards.execute("delete from providers where name='MiMo' and app_type='claude'")
        with self.assertRaises(routes.Problem):
            deck.matrix(**args)

    def test_offline_and_invalid_batches(self):
        with self.assertRaises(routes.Problem):
            deck.queue(self.db,self.rows)
        self.online()
        for changes in ({"model":"other"},{"client":"not-there"},{"cwd":"/not-here-invalid"},
                        {"key":"removed"},{"model":"abc;bad","custom":True}):
            with self.assertRaises(routes.Problem):
                deck.operate(self.db,"launch",dict(rows=self.specs+[dict(self.specs[0],**changes)]))
        self.assertFalse(deck.snapshot(self.db)["jobs"])

    def test_no_unintended_switch(self):
        with self.cards:
            self.cards.execute("update providers set settings_config=replace(settings_config,'glm.invalid','new.invalid') where name='GLM'")
        with self.assertRaises(routes.Problem):
            routes.check_binding(self.rows[0])
        with self.assertRaises(routes.Problem):
            deck.normalize(self.rows)
        routes.check_binding(self.rows[-1])

    def test_save_omits_task_and_cancel(self):
        deck.operate(self.db,"save",dict(name="十窗",rows=self.specs))
        preset=deck.operate(self.db,"load",dict(name="十窗"))
        self.assertEqual(len(preset),10)
        self.assertTrue(all(r["task"]=="" for r in preset))
        self.assertNotIn("fixture-not-a-key",json.dumps(preset))
        deck.operate(self.db,"delete",dict(name="十窗"))
        self.assertFalse(deck.snapshot(self.db)["layouts"])

    def test_duplicate_identity_custom_and_bad_protocol(self):
        r=self.rows[0]
        with self.cards:
            self.cards.execute("insert into providers select app_type,'another',name,settings_config,meta from providers where name='GLM' and app_type='claude'")
        with self.assertRaises(routes.Problem):
            deck.normalize([self.specs[0]])
        deck.normalize([dict(r,custom=True,model="test-model-v2")])
        with self.cards:
            self.cards.execute("update providers set meta=? where app_type='claude'",(json.dumps({"apiFormat":"openai_chat"}),))
        with self.assertRaises(routes.Problem):
            routes.check_binding(r)

if __name__=="__main__":
    unittest.main()
