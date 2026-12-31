"""Narrow, per-worker control channel for an explicitly targeted terminal."""
import json
import os
from pathlib import Path
import re


def poll(home, workspace, surface, window, call):
    control = Path(home) / "control"
    request = control / "request.json"
    if not request.is_file():
        return
    try:
        data = json.loads(request.read_text(encoding="utf-8"))
        nonce = data.get("id", "")
        if not isinstance(nonce, str) or not re.fullmatch(r"[a-f0-9]{16}", nonce):
            raise ValueError("invalid request id")
        action = data.get("action")
        if not workspace or not surface or not window:
            raise ValueError("missing terminal binding")
        target = ["--window", window, "--workspace", workspace, "--surface", surface]
        if action == "read":
            args = ["read-screen", *target, "--scrollback", "--lines", "200"]
        elif action == "send":
            text = data.get("text")
            if not isinstance(text, str) or not text or len(text) > 2000 or any(c in text for c in "\r\n\x00"):
                raise ValueError("invalid message")
            args = ["send", *target, "--paste", text]
        elif action in ("enter", "up", "down"):
            args = ["send-key", *target, action]
        else:
            raise ValueError("invalid action")
        value = call(*args)
        if action == "read" and isinstance(value, dict):
            value.pop("base64", None)
            if isinstance(value.get("text"), str):
                value["text"] = re.sub(r"(?im)^(\s*(?:ANTHROPIC_API_KEY|ANTHROPIC_AUTH_TOKEN|API[_ -]?KEY)\s*:\s*).*$", r"\1[REDACTED]", value["text"])
        result = {"id": nonce, "ok": True, "result": value}
    except Exception as exc:
        result = {"id": data.get("id", "") if isinstance(locals().get("data"), dict) else "", "ok": False, "error": type(exc).__name__}
    request.unlink(missing_ok=True)
    tmp = control / "response.tmp"
    tmp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, control / "response.json")
