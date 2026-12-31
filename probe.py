"""Isolated, non-agent API diagnostic. Runs inside the selected cmux window."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlsplit

SAFE_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+:/@-]{0,149}(?:\[[0-9]+[km]\])?",re.I)


def safe_model(v, token):
    if (isinstance(v,str) and SAFE_MODEL.fullmatch(v) and token not in v
            and not v.lower().startswith(("sk-","api_key"))):
        return v
    return ""


def resolve(client, args, model, url, mode, field):
    """Fail closed if installed client settings differ from the plan."""
    key = os.environ[field]
    if not key or args[args.index("--model")+1] != model:
        return False
    if client == "claude":
        if url != os.environ["ANTHROPIC_BASE_URL"] or model != os.environ["ANTHROPIC_MODEL"]:
            return False
        if any(os.environ["ANTHROPIC_DEFAULT_"+alias+"_MODEL"] != model
               for alias in ("SONNET","OPUS","HAIKU","FABLE")):
            return False
        proc = subprocess.run(args+["auth","status","--json"], capture_output=True, timeout=15,
                              stdin=subprocess.DEVNULL)
        auth = json.loads(proc.stdout)
        method = "api_key" if field == "ANTHROPIC_API_KEY" else "oauth_token"
        return (proc.returncode==0 and auth.get("loggedIn") and auth.get("authMethod")==method
                and Path(auth["configDirectory"]).resolve()==Path(os.environ["CLAUDE_CONFIG_DIR"]).resolve()
                and mode=="anthropic")
    from hermes_cli.runtime_provider import resolve_runtime_provider
    runtime = resolve_runtime_provider(requested=args[args.index("--provider")+1], target_model=model)
    return (runtime.get("source")=="custom_provider:deck" and runtime.get("api_key")==key
            and runtime.get("model")==model and runtime.get("api_mode")==mode
            and runtime.get("base_url","").rstrip("/")==url)


def wire_model(client, model):
    # Claude's [1m] suffix selects a context window, not an API model ID.
    if client=="claude" and model.lower().endswith("[1m]"):
        return model[:-4]
    return model


def payload(mode, field, key, model):
    messages = [{"role":"user","content":"Reply only OK."}]
    headers = {"Authorization":"Bearer "+key}
    if mode in ("anthropic","anthropic_messages"):
        if field!="ANTHROPIC_AUTH_TOKEN":
            headers = {"x-api-key":key}
        headers["anthropic-version"]="2023-06-01"
        path = "/v1/messages"
    elif mode=="chat_completions":
        path = "/chat/completions"
    else:
        raise ValueError("unsupported")
    return path,headers,dict(messages=messages,model=model,max_tokens=32,stream=False)


def classify(status, body, mode, key, model):
    if not isinstance(body,dict):
        return "接口返回格式异常",""
    response = safe_model(body.get("model"),key)
    base = body.get("base_resp") or {}
    if status != 200 or body.get("error") or base.get("status_code") not in (0,"0",None):
        # Classify known errors locally, never persist or display response text.
        err = json.dumps(body,ensure_ascii=False).lower()
        for label,pattern in [
            ("余额或配额不足","insufficient|quota|余额|欠费|用量已|额度|充值"),
            ("模型不存在或未授权","model_not_found|unsupported model|model .*not (found|exist|supported)|模型不存在|无权访问该模型"),
            ("客户端或套餐限制","coding agent|coding tool|coding client|coding plan|仅支持.*工具"),
            ("鉴权失败","unauthorized|invalid.*key|authentication|鉴权|密钥"),
            ("请求限流","rate.limit|并发|限流")]:
            if re.search(pattern,err):
                return label,response
        return {401:"鉴权失败",403:"无访问权限",404:"路径或模型不存在",429:"请求限流或超出配额"}.get(status,"接口拒绝请求"),response
    if mode == "chat_completions":
        valid = bool(body.get("choices")) and isinstance(body["choices"][0].get("message"),dict)
    else:
        valid = body.get("type")=="message" and isinstance(body.get("content"),list)
    if not valid:
        return "缺少有效响应",response
    if not response:
        return "接口未返回可核对的模型 ID",""
    return ("匹配" if response==model else "模型 ID 不一致"),response


MARKER = re.compile(r"Q[0-9]{2,3}[0-9A-F]{6}")


def synchronize(result):
    group=os.environ["DECK_PROBE_GROUP"]
    count=int(os.environ["DECK_PROBE_COUNT"])
    if (not re.fullmatch(r"[a-f0-9]{32}",group) or not MARKER.fullmatch(result["echo"])
            or not 2<=count<=100):
        raise ValueError("invalid diagnostic group")
    ready=Path.cwd().parent.parent/"checks"/group
    ready.mkdir(mode=0o700,parents=True,exist_ok=True)
    (ready/result["echo"]).touch(exist_ok=False)
    timeout=time.monotonic()+40
    while len(list(ready.glob("Q*")))!=count:
        if time.monotonic()>=timeout:
            result["reason"]="其他窗口未按时就绪，无请求发出"
            raise TimeoutError()
        time.sleep(0.025)


def echo_result(body, mode, expected):
    content=(body["choices"][0]["message"].get("content") if mode=="chat_completions"
             else body.get("content"))
    if isinstance(content,list):
        content="".join(v.get("text","") for v in content if isinstance(v,dict) and v.get("type")=="text")
    content=re.sub(r"<think>.*?</think>","",content or "",flags=re.S).strip()
    seen=MARKER.findall(content)
    if any(m!=expected for m in seen):
        return "出现其他校验码",next(m for m in seen if m!=expected)
    if content!=expected:
        return "没有收到完全一致的校验码",""
    return "匹配",expected


def send_probe(client,mode,url,field,key,model,result):
    import httpx
    path,headers,body = payload(mode,field,key,model)
    if result.get("echo"):
        body.update(max_tokens=256,messages=[{"role":"user","content":"Echo this code exactly, without quotes or extra text: "+result["echo"]}])
    if mode=="anthropic_messages" and url.endswith("/v1"):
        path="/messages"

    def audit(request):
        if (request.method!="POST" or request.url!=httpx.URL(url+path)
                or json.loads(request.content).get("model")!=model or result["requested"]):
            result["reason"]="请求参数漂移，已拦截"
            raise ValueError("unexpected route")
        if result.get("echo"):
            auth=request.headers.get("authorization")
            api_key=request.headers.get("x-api-key")
            if ((auth,api_key) not in (("Bearer "+key,None),(None,key))
                    or json.loads(request.content).get("messages")!=body["messages"]):
                result["reason"]="凭据或请求内容与窗口绑定不一致，已拦截"
                raise ValueError("unexpected binding")
            result.update(binding_ok=True,reason="等待其他窗口就绪")
            synchronize(result)
            result.update(sent_ns=time.time_ns(),protocol_path=path)
        result.update(requested=model,reason="网络或 TLS 连接失败")

    if client=="hermes" and mode=="anthropic_messages":
        from agent.anthropic_adapter import build_anthropic_client
        result["reason"]="Hermes Anthropic 适配器初始化失败"
        with build_anthropic_client(key,url,timeout=35) as sdk:
            sdk._client.event_hooks["request"].append(audit)
            try:
                return sdk.messages.with_raw_response.create(**body).http_response
            except Exception as exc:
                if getattr(exc,"response",None) is not None:
                    return exc.response
                raise
    with httpx.Client(timeout=35,follow_redirects=False,trust_env=False,
                      event_hooks={"request":[audit]}) as http:
        return http.post(url+path,headers=headers,json=body)


def run(client, model, mode, field, *args):
    url = os.environ.pop("DECK_PROBE_URL")
    home = Path(os.environ["CLAUDE_CONFIG_DIR" if client=="claude" else "HERMES_HOME"])
    key = os.environ[field]
    result = dict(client=client,expected=model,host=urlsplit(url).hostname,mode=mode,
                  config_ok=False,requested="",returned="",http=None,reason="客户端配置检查失败")
    try:
        if urlsplit(url).scheme!="https" or not resolve(client,list(args),model,url,mode,field):
            return 1
        result.update(config_ok=True,reason="无法构造此协议的测试请求")
        if os.environ.get("DECK_PROBE_ECHO"):
            result.update(echo=os.environ["DECK_PROBE_ECHO"],binding_ok=False)
        model=wire_model(client,model)
        resp = send_probe(client,mode,url,field,key,model,result)
        result.update(http=resp.status_code,reason="无法解析 API 响应")
        if result.get("echo"):
            result["received_ns"]=time.time_ns()
        response=resp.json()
        reason,returned = classify(resp.status_code,response,mode,key,model)
        if result.get("echo") and reason=="匹配":
            reason,received=echo_result(response,mode,result["echo"])
            result["echo_received"]=received
        result.update(reason=reason,returned=returned)
        return 0 if result["reason"]=="匹配" else 1
    except Exception:
        return 1
    finally:
        (home/"probe-result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")


if __name__=="__main__":
    sys.exit(run(*sys.argv[1:]))
