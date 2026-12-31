"""Read-only adapter for CC Switch. Only the window runner gets a private binding."""
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from urllib.parse import urlsplit

DB = Path.home() / ".cc-switch/cc-switch.db"
FAMILIES = ("GLM", "Kimi", "MiniMax", "DeepSeek", "MiMo")
CLIENTS = ("claude", "hermes")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:/@-]{0,149}(?:\[[0-9]+[km]\])?", re.I)
ALIASES = ("HAIKU", "SONNET", "OPUS", "FABLE")
AUTH = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY")
GLM_CHAT = ("https://open.bigmodel.cn/api/paas/v4","https://open.bigmodel.cn/api/coding/paas/v4")


class Problem(Exception):
    """Message safe for the operator. Never include raw provider data."""


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:20]


def family_for(name, host):
    text = (name + " " + host).lower()
    for family, words in (("MiMo", ("mimo", "xiaomi", "小米")),
                          ("DeepSeek", ("deepseek", "deep-seek", "深度求索")),
                          ("MiniMax", ("minimax", "海螺")),
                          ("Kimi", ("kimi", "moonshot", "月之暗面")),
                          ("GLM", ("glm", "zhipu", "bigmodel", "z.ai", "智谱"))):
        if any(w in text for w in words):
            return family
    return "其他"


def valid_model(v):
    return isinstance(v, str) and MODEL.fullmatch(v) and not v.lower().startswith(("sk-", "api_key"))


def usable(v):
    return (isinstance(v, str) and len(v.strip()) > 3 and
            v.strip().lower() not in {"proxy_managed", "placeholder", "dummy", "null", "undefined"}
            and not any(c in v for c in ("\n", "\r", "\0", "****", "$"+"{")))


def parse_card(client, uid, name, cfg, meta):
    models = []
    def add(v):
        if valid_model(v) and v not in models:
            models.append(v)
    if client == "claude":
        src = cfg.get("env") or {}
        url = src.get("ANTHROPIC_BASE_URL", "")
        field = meta.get("apiKeyField")
        if field not in AUTH or not usable(src.get(field)):
            field = next((k for k in AUTH if usable(src.get(k))), AUTH[0])
        secret = src.get(field)
        mode = meta.get("apiFormat") or "anthropic"
        add(src.get("ANTHROPIC_MODEL"))
        for alias in ALIASES:
            add(src.get("ANTHROPIC_DEFAULT_" + alias + "_MODEL"))
        compatible = mode == "anthropic"
    else:
        url = cfg.get("base_url", "")
        field = "DECK_PROVIDER_KEY"
        secret = cfg.get("api_key")
        mode = cfg.get("api_mode") or "chat_completions"
        compatible = mode in ("chat_completions", "anthropic_messages", "codex_responses")
        add(cfg.get("model"))
        for v in cfg.get("models") or []:
            add(v.get("id") if isinstance(v, dict) else v)
    url = (url or "").strip().rstrip("/")
    parts = urlsplit(url)
    host = parts.hostname or ""
    reason = ""
    if not compatible:
        reason = "需转换协议，请在 CC Switch 添加直连兼容卡"
    elif not host or parts.scheme != "https" or parts.username or parts.query or parts.fragment:
        reason = "需要独立 HTTPS 端点"
    elif not usable(secret):
        reason = "未配置可用的 API 密钥"
    elif not models:
        reason = "请在 CC Switch 中填写模型 ID"
    key = client + "-" + digest(client, uid)[:12]
    title = re.sub(r"[\x00-\x1f\x7f]", "", name)[:64]
    if usable(secret):
        title = title.replace(secret, "•••")
    card = dict(key=key, client=client, name=title, family=family_for(title, host),
                host=host, models=models, mode=mode if compatible else "unsupported",
                reason=reason, revision=digest(key, url, field, mode, models))
    if client=="hermes" and mode=="chat_completions" and url in GLM_CHAT:
        card["canUseGlmAnthropic"]=True
    return card, (url, field, secret)


def inventory(target=None, *, kimi_token=False):
    cards = []
    try:
        db = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True, timeout=2)
        try:
            db.execute("pragma query_only=on")
            rows = db.execute("""select app_type,id,name,settings_config,meta
                              from providers where app_type in ('claude','hermes')""")
            for client, uid, name, raw, meta in rows:
                if target and target != client + "-" + digest(client, uid)[:12]:
                    continue
                try:
                    cfg = json.loads(raw or "{}")
                    card, binding = parse_card(client, uid, name, cfg, json.loads(meta or "{}") or {})
                    if (client=="claude" and binding[0]=="https://api.kimi.com/coding"
                            and card["mode"]=="anthropic" and usable((cfg.get("env") or {}).get("ANTHROPIC_AUTH_TOKEN"))):
                        card["canUseKimiToken"]=True
                    if target and kimi_token:
                        if not card.get("canUseKimiToken"):
                            raise Problem("当前 Kimi 卡片缺少指定的密钥字段或官方端点已更改")
                        binding=(binding[0],"ANTHROPIC_API_KEY",cfg["env"]["ANTHROPIC_AUTH_TOKEN"])
                except (ValueError, AttributeError, TypeError, KeyError):
                    if target:
                        raise Problem("供应商卡片格式异常")
                    cards.append(dict(key=client+"-"+digest(client,uid)[:12], client=client,
                                      family="其他", name="异常卡片", reason="配置格式异常",
                                      models=[], host="", mode="", revision=""))
                    continue
                if target:
                    return card, binding
                cards.append(card)
        finally:
            db.close()
    except sqlite3.Error:
        raise Problem("无法读取 CC Switch 数据库，请确认本机卡片和版本")
    if target:
        raise Problem("原供应商卡片已移除，请重新选择")
    order = list(FAMILIES) + ["其他"]
    return sorted(cards, key=lambda c: (order.index(c["family"]), c["client"],
                                       c["name"].lower()=="default", c["name"], c["key"]))


def check_binding(row):
    card, private = inventory(row["key"], kimi_token=row.get("kimiTokenAsKey") is True)
    if card["reason"] or card["revision"] != row["revision"] or card["client"] != row["client"]:
        raise Problem("CC Switch 卡片已变化，请刷新后重新分配")
    if not valid_model(row["model"]):
        raise Problem("无效的模型 ID")
    if row.get("glmAnthropic") is True:
        url,field,secret = private
        if not card.get("canUseGlmAnthropic"):
            raise Problem("GLM 编程端点仅适用于智谱官方 Hermes Chat Completions 卡片")
        card = dict(card,mode="anthropic_messages")
        private = ("https://open.bigmodel.cn/api/anthropic",field,secret)
    return card, private


def verify_hermes_resume(home, url, field, model, mode):
    """Fail closed if the persisted Hermes route is not the requested route."""
    python = Path.home()/".hermes/hermes-agent/venv/bin/python"
    code = '''import json,sys,yaml
try:
 c=yaml.safe_load(open(sys.argv[1],encoding="utf-8")) or {}; e=json.loads(sys.argv[2]); p=c.get("providers",{}).get("deck",{}); m=c.get("model",{})
 ok=(p.get("base_url","").rstrip("/")==e["url"] and p.get("key_env")==e["field"] and p.get("api_mode")==e["mode"] and p.get("default_model")==e["model"] and m.get("default")==e["model"] and m.get("provider")=="custom:deck")
 print("ok" if ok else "mismatch")
except Exception: print("mismatch")'''
    try:
        p=subprocess.run([str(python),"-I","-c",code,str(home/"config.yaml"),
                          json.dumps(dict(url=url,field=field,model=model,mode=mode))],
                         stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True,timeout=10)
    except (OSError,subprocess.SubprocessError):
        raise Problem("无法核对原 Hermes 会话的供应商设置")
    if p.returncode or p.stdout.strip() != "ok":
        raise Problem("原 Hermes 会话的供应商设置与当前卡片不一致")


def client_args(row, home, binary, inherited, *, resume=False):
    """Create a fresh per-process environment. No credentials in files or argv."""
    card, (url, field, secret) = check_binding(row)
    model = row["model"]
    # Never inherit another provider's configuration or login token.
    allow = {"PATH","HOME","USER","SHELL","LOGNAME","TMPDIR","TERM","TERM_PROGRAM",
             "TERM_PROGRAM_VERSION","COLORTERM","LANG","SSH_AUTH_SOCK","TZ","PWD",
             "SSL_CERT_FILE","SSL_CERT_DIR","__CF_USER_TEXT_ENCODING","NO_COLOR",
             "CMUX_WORKSPACE_ID","CMUX_SURFACE_ID","CMUX_TAB_ID","CMUX_SOCKET_PATH"}
    env = {k:v for k,v in inherited.items() if k in allow or k.startswith("LC_")}
    env.update(PWD=row["cwd"])
    env[field] = secret.strip()
    args = [binary]
    if resume:
        if not home.is_dir():
            raise Problem("原会话配置目录不存在")
    else:
        home.mkdir(mode=0o700, parents=True, exist_ok=False)
    if card["client"] == "claude":
        env.update(CLAUDE_CONFIG_DIR=str(home), ANTHROPIC_BASE_URL=url,
                   ANTHROPIC_MODEL=model, CLAUDE_CODE_SUBAGENT_MODEL=model,
                   ANTHROPIC_SMALL_FAST_MODEL=model,
                   CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST="1")
        if url=="https://api.kimi.com/coding" and model.lower()=="k3.2-flash[1m]":
            env["CLAUDE_CODE_AUTO_COMPACT_WINDOW"]="1048576"
        for alias in ALIASES:
            env["ANTHROPIC_DEFAULT_" + alias + "_MODEL"] = model
        args += ["--setting-sources","user","--model",model]
        if row.get("toolScope") == "file":
            args += ["--tools","Read,Write"]
        if row["task"]:
            args += ["--",row["task"]]
    else:
        # JSON is valid YAML. Hermes checks the parent name 'profiles' before
        # following the user's global active_profile pointer.
        env["HERMES_HOME"] = str(home)
        cfg = {"model":{"provider":"custom:deck","default":model},
               "providers":{"deck":{"name":"deck","base_url":url,
                   "key_env":field,"default_model":model,"api_mode":card["mode"],
                   "models":{model:{}}}}}
        # Hermes titles request temperature 0.3; Kimi K3.2 Flash accepts only 1.
        # Scope the workaround to this provider/model and retain normal chat.
        if urlsplit(url).hostname == "api.kimi.com" and model == "k3.2-flash" and card["mode"] == "chat_completions":
            cfg["auxiliary"] = {"title_generation": {"enabled": False}}
        if resume:
            verify_hermes_resume(home,url,field,model,card["mode"])
        else:
            (home/"config.yaml").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        args += ["chat","--provider","custom:deck","--model",model]
        if row.get("toolScope") == "file":
            args += ["--toolsets","file","--ignore-rules"]
        if row["task"]:
            args += ["--query=" + row["task"]]
    return args, env
