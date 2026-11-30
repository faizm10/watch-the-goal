"""Words for a reel: an opening title, a caption on each clip and an end card.

Drafted from what the project already knows: your calls (goal, save, chance,
...), the detector's reasons, match times and the scoreboards. Optionally an
AI model rewrites them. Claude and OpenAI use the login already on this
machine (Claude Code, or Codex signed in with ChatGPT) and fall back to an
API key. Gemini uses a key. Only that text is sent. Footage and frames never
leave this machine.

A draft is a proposal: the recap dialog shows it, and nothing changes until
it is saved.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

TITLE_LIMIT = 64
CAPTION_LIMIT = 60
END_LIMIT = 64

PROVIDERS = {
    # name: (label, default model, environment variables the SDK reads, pip package)
    "claude": ("Claude", "claude-opus-5-5", ("ANTHROPIC_API_KEY",), "anthropic"),
    "openai": ("OpenAI", "gpt-5.5", ("OPENAI_API_KEY",), "openai"),
    "gemini": ("Gemini", "gemini-flash-latest", ("GEMINI_API_KEY", "GOOGLE_API_KEY"), "google-genai"),
}
# Claude models that accept server-side refusal fallbacks.
FALLBACK_MODELS = ("claude-opus-5-5", "claude-opus-5", "claude-fable-5-1", "claude-sonnet-5-5")

CALL_TEXT = {"goal": "GOAL", "save": "Big save", "near_miss": "So close", "chance": "Chance", "tackle": "Big tackle"}
REASON_TEXT = (  # detector reason prefix -> caption when nobody tagged the clip
    ("the camera followed play", "Pressure"),
    ("crowd noise", "The touchline erupts"),
    ("motion near the marked", "Goalmouth action"),
    ("play stopped", "Play stops"),
)

SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "captions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"clip": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["clip", "text"],
                "additionalProperties": False,
            },
        },
        "end": {"type": "string"},
    },
    "required": ["title", "captions", "end"],
    "additionalProperties": False,
}

SYSTEM = (
    "You write the on-screen text for a short highlight reel of an amateur soccer match. "
    "Write like a friendly club social media account: short, specific and upbeat. "
    "Never invent players, names, scores or events that the notes don't give you."
)

PROMPT = """Here is what we know about each clip in the reel, in order.

{facts}

Write:
- title: the opening card, at most {title} characters. Use the team names if you have them.
- captions: one per clip, at most {caption} characters each, as {{"clip": <number>, "text": "..."}}. Start with what happened (a tag beats a detector note) and include the match minute when it is given, like "GOAL · 47'".
- end: the closing card, at most {end} characters. Use the final score if you have it, otherwise a short sign-off.

Answer with JSON only."""


class WriterError(Exception):
    """The text couldn't be written; nothing in the project changed."""


# --------------------------------------------------------------------- facts

def match_minute(src: dict, t: float) -> int | None:
    """Minute of the match at ``t`` once the recording is trimmed to it, else None."""
    play = src.get("play")
    if not play:
        return None
    t = min(max(t, play["start"]), play["end"])
    brk = play.get("break")
    if brk and t >= brk[1]:
        t -= brk[1] - brk[0]
    elif brk and t > brk[0]:
        t = brk[0]
    return int((t - play["start"]) // 60) + 1


def clock(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}" if t >= 3600 else f"{t // 60}:{t % 60:02d}"


def facts(project) -> dict:
    """Plain facts about the kept clips: the only thing a provider ever sees."""
    sources = {s["id"]: s for s in project.sources}
    clips = []
    for n, c in enumerate(project.reel(), 1):
        src = sources[c["source_id"]]
        at = c["anchor"] if c.get("anchor") is not None else (c["start"] + c["end"]) / 2
        call = next((x["label"] for x in src.get("calls", []) if x.get("clip_id") == c["id"]), None)
        reasons = [r for r in c.get("reasons", []) if r and r != "added by you"]
        clips.append({
            "clip": n, "id": c["id"], "recording": src["name"],
            "minute": match_minute(src, at), "time": clock(at),
            "seconds": round(c["end"] - c["start"], 1),
            "tag": call if call in CALL_TEXT else None, "detector": reasons[:3],
        })
    boards = [s.get("scoreboard") or {} for s in project.sources]
    board = next((b for b in boards if b.get("home") or b.get("away")), {})
    score = next((b["score"] for b in boards if b.get("score")), "")
    return {"home": board.get("home", ""), "away": board.get("away", ""), "score": score, "clips": clips}


def describe(f: dict) -> str:
    lines = []
    if f["home"] or f["away"]:
        lines.append(f"Teams: {f['home'] or '?'} v {f['away'] or '?'}")
    if f["score"]:
        lines.append(f"Final score: {f['score']}")
    for c in f["clips"]:
        when = f"minute {c['minute']}" if c["minute"] else f"{c['time']} into the recording"
        what = [f"tagged {c['tag'].replace('_', ' ')}"] if c["tag"] else []
        what += [f"detector: {r}" for r in c["detector"]]
        lines.append(f"Clip {c['clip']}: {when}, {c['seconds']}s long. " + ("; ".join(what) or "no notes") + ".")
    return "\n".join(lines)


# --------------------------------------------------------------------- drafts

def from_detection(f: dict) -> dict:
    """Text from tags and the detector alone. Needs no key and no network."""
    teams = " v ".join(t for t in (f["home"], f["away"]) if t)
    title = teams or "Match highlights"
    captions = {}
    for c in f["clips"]:
        text = CALL_TEXT.get(c["tag"])
        if not text:
            reason = " ".join(c["detector"]).lower()
            text = next((t for prefix, t in REASON_TEXT if prefix in reason), "")
        if text and c["minute"]:
            text += f" · {c['minute']}'"
        captions[c["id"]] = text
    if f["score"]:
        end = f"Full time · {f['home']} {f['score']} {f['away']}".replace("  ", " ").strip()
    else:
        end = "Full time"
    return {"title": title, "captions": captions, "end": end}


def tidy(value, limit: int) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit:
        text = text[:limit - 1].rstrip(" ,.;:-") + "…"
    return text


def validate(raw: str, f: dict) -> dict:
    """Parse a provider's answer and keep only what fits the reel."""
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text[:-3] if text.endswith("```") else text
        text = text.strip()
    try:
        obj = json.loads(text)
    except (TypeError, ValueError):
        raise WriterError("The model didn't answer with JSON. Try again, or use tags and detection.") from None
    if not isinstance(obj, dict) or not isinstance(obj.get("captions"), list):
        raise WriterError("The model's answer was missing the captions. Try again.")
    ids = {c["clip"]: c["id"] for c in f["clips"]}
    captions = {cid: "" for cid in ids.values()}
    for item in obj["captions"]:
        if isinstance(item, dict) and item.get("clip") in ids:
            captions[ids[item["clip"]]] = tidy(item.get("text"), CAPTION_LIMIT)
    return {"title": tidy(obj.get("title"), TITLE_LIMIT), "captions": captions, "end": tidy(obj.get("end"), END_LIMIT)}


# --------------------------------------------------------------------- providers

def _sdk(provider: str):
    package = PROVIDERS[provider][3]
    try:
        if provider == "claude":
            import anthropic as sdk
        elif provider == "openai":
            import openai as sdk
        else:
            from google import genai as sdk
    except ImportError:
        raise WriterError(f"{PROVIDERS[provider][0]} needs its SDK. Install it with: "
                          f"uv sync --extra ai  (or pip install {package})") from None
    return sdk


def _claude(sdk, key: str | None, model: str, prompt: str, system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    # Without a key the SDK finds ANTHROPIC_API_KEY or an `ant auth login` profile itself.
    client = sdk.Anthropic(api_key=key) if key else sdk.Anthropic()
    extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if model in FALLBACK_MODELS else {}
    kwargs = dict(model=model, max_tokens=4000, system=system, messages=[{"role": "user", "content": prompt}], **extra)
    if schema is not None:
        kwargs["output_config"] = {"effort": "low", "format": {"type": "json_schema", "schema": schema}}
    try:
        msg = client.beta.messages.create(**kwargs)
    except sdk.AuthenticationError:
        raise WriterError("Claude rejected the API key.") from None
    except sdk.APIStatusError as exc:
        raise WriterError(f"Claude returned an error ({exc.status_code}): {exc.message}") from None
    except sdk.APIConnectionError:
        raise WriterError("Couldn't reach Claude. Check the internet connection.") from None
    except TypeError:  # the SDK found no key, token or profile
        raise WriterError("Sign in with `claude auth login`, or paste a Claude API key.") from None
    if msg.stop_reason == "refusal":
        raise WriterError("Claude declined to write this. Use tags and detection instead.")
    return next((b.text for b in msg.content if b.type == "text"), "")


def _openai(sdk, key: str | None, model: str, prompt: str, system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    client = sdk.OpenAI(api_key=key) if key else sdk.OpenAI()
    kwargs = dict(model=model, instructions=system, input=prompt)
    if schema is not None:
        kwargs["text"] = {"format": {"type": "json_schema", "name": "reel_text", "schema": schema, "strict": True}}
    try:
        resp = client.responses.create(**kwargs)
    except sdk.AuthenticationError:
        raise WriterError("OpenAI rejected the API key.") from None
    except sdk.APIStatusError as exc:
        raise WriterError(f"OpenAI returned an error ({exc.status_code}): {exc.message}") from None
    except sdk.APIConnectionError:
        raise WriterError("Couldn't reach OpenAI. Check the internet connection.") from None
    return resp.output_text


def _gemini(sdk, key: str | None, model: str, prompt: str, system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    from google.genai import errors

    config = {"system_instruction": system, "response_mime_type": "application/json"}
    if schema is not None:
        config["response_json_schema"] = schema
    try:
        client = sdk.Client(api_key=key) if key else sdk.Client()
        resp = client.models.generate_content(model=model, contents=prompt, config=config)
    except errors.APIError as exc:
        raise WriterError(f"Gemini returned an error ({exc.code}): {exc.message}") from None
    except ValueError as exc:  # no key anywhere
        raise WriterError(f"Gemini: {exc}") from None
    return resp.text or ""


CALLS = {"claude": _claude, "openai": _openai, "gemini": _gemini}


def has_key(provider: str) -> bool:
    return any(os.environ.get(v) for v in PROVIDERS[provider][2])


# --------------------------------------------------------------- subscriptions
# Claude Code keeps its login in the macOS keychain. Codex keeps a ChatGPT
# login in ~/.codex/auth.json. Both are the user's own subscription. A pasted
# key or an environment variable still wins when they ask for the API instead.
# The tokens stay in this process and are never written to the project.

SUBSCRIPTION = ("claude", "openai")
_CLAUDE_SERVICE = "Claude Code-credentials"
_CLAUDE_TOKEN_URL = "https://platform.claude.com/v1/oauth/token"
_CLAUDE_CLIENT_ID = "9d1c250a-e61b-44d9-88ed-5944d1962f5e"  # public Claude Code client
_OPENAI_TOKEN_URL = "https://auth.openai.com/oauth/token"
_OPENAI_CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"  # public Codex client
_OPENAI_RESPONSES = "https://chatgpt.com/backend-api/codex/responses"
_SECRET = re.compile(r"(sk-ant-[A-Za-z0-9_\-]+|eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)")
_CACHE: dict[str, tuple[float, object]] = {}
_CACHE_LOCK = threading.Lock()
_TOKEN_CACHE: dict[str, object] = {}


def _sign_in_message(provider: str) -> str:
    label, _, env, _ = PROVIDERS[provider]
    if provider == "claude":
        return "Sign in with `claude auth login`, or paste a Claude API key (or set ANTHROPIC_API_KEY)."
    if provider == "openai":
        return "Sign in with `codex login` (ChatGPT), or paste an OpenAI API key (or set OPENAI_API_KEY)."
    return f"Paste a {label} API key, or set {env[0]} before starting the app."


def _public_error(text: str, *secrets: str) -> str:
    """An error the UI can show. Login material is stripped first."""
    for secret in secrets:
        if secret:
            text = text.replace(secret, "[login]")
    return " ".join(_SECRET.sub("[login]", text).split())[:240]


def _cached(name: str, load, seconds: float = 30):
    now = time.monotonic()
    with _CACHE_LOCK:
        hit = _CACHE.get(name)
        if hit and now - hit[0] < seconds:
            return hit[1]
    value = load()
    with _CACHE_LOCK:
        _CACHE[name] = (now, value)
    return value


def _codex_auth_path() -> Path:
    return Path.home() / ".codex" / "auth.json"


def _read_codex_model() -> str | None:
    path = Path.home() / ".codex" / "config.toml"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("["):
            return None
        match = re.match(r'model\s*=\s*"([^"]+)"', stripped)
        if match:
            return match.group(1)
    return None


def subscription_model(provider: str) -> str:
    """The model a subscription login should use when the field is left blank."""
    default = PROVIDERS[provider][1]
    if provider != "openai":
        return default
    return _cached("codex_model", _read_codex_model) or default


def _claude_signed_in() -> bool:
    if sys.platform == "darwin":
        try:
            listed = subprocess.run(
                ["security", "find-generic-password", "-s", _CLAUDE_SERVICE],
                capture_output=True, text=True, timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired):
            listed = None
        if listed is not None and listed.returncode == 0:
            return True
    try:
        proc = subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, timeout=8)
        data = json.loads(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return False
    return bool(data.get("loggedIn")) and data.get("authMethod") == "claude.ai"


def _chatgpt_signed_in() -> bool:
    try:
        data = json.loads(_codex_auth_path().read_text())
    except (OSError, ValueError):
        return False
    tokens = data.get("tokens") or {}
    return data.get("auth_mode") == "chatgpt" and bool(tokens.get("access_token")) and bool(tokens.get("account_id"))


# The command that signs this machine in to each subscription. Both open the
# browser and wait for it on a local callback, so they run without a terminal.
LOGIN_COMMANDS = {"claude": ("claude", "auth", "login", "--claudeai"), "openai": ("codex", "login")}


def forget_subscription(provider: str | None = None) -> None:
    """Drop the cached signed-in answer so the next check asks again."""
    with _CACHE_LOCK:
        for name in [k for k in _CACHE if k.startswith("sub:") and (provider is None or k == f"sub:{provider}")]:
            _CACHE.pop(name, None)


def start_login(provider: str) -> dict:
    """Start the provider's own sign-in in the background. It opens the browser;
    the login is written where that tool keeps it, never into the project."""
    cmd = LOGIN_COMMANDS.get(provider)
    if cmd is None:
        raise WriterError(f"{PROVIDERS[provider][0] if provider in PROVIDERS else provider} has no sign-in. Paste a key.")
    command = " ".join(cmd[:-1] if cmd[-1] == "--claudeai" else cmd)
    exe = shutil.which(cmd[0])
    if exe is None:
        tool = "Claude Code" if provider == "claude" else "Codex"
        return {"started": False, "command": command,
                "message": f"{tool} isn't installed here. Install it, then run `{command}` in a terminal."}
    try:
        subprocess.Popen([exe, *cmd[1:]], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        return {"started": False, "command": command, "message": f"Couldn't start `{command}`: {exc}"}
    forget_subscription(provider)
    return {"started": True, "command": command,
            "message": f"Finish signing in in your browser. If nothing opened, run `{command}` in a terminal."}


def subscription_ready(provider: str) -> bool:
    """True when this machine is already signed in to that provider's subscription."""
    if provider not in SUBSCRIPTION:
        return False
    return bool(_cached(f"sub:{provider}", _claude_signed_in if provider == "claude" else _chatgpt_signed_in))


def _keychain_account(text: str) -> str:
    match = re.search(r'"acct"<blob>="([^"]*)"', text)
    if not match:
        raise WriterError("Claude's saved login couldn't be read. Run `claude auth login`, or paste an API key.")
    return match.group(1)


def _keychain_update(service: str, account: str, secret: str) -> None:
    """Replace a keychain password without putting it on the command line."""
    import ctypes

    sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    sec.SecKeychainFindGenericPassword.argtypes = [
        ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
    ]
    sec.SecKeychainFindGenericPassword.restype = ctypes.c_int32
    sec.SecKeychainItemModifyAttributesAndData.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p,
    ]
    sec.SecKeychainItemModifyAttributesAndData.restype = ctypes.c_int32
    sec.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    sec.SecKeychainItemFreeContent.restype = ctypes.c_int32
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    cf.CFRelease.argtypes = [ctypes.c_void_p]

    length = ctypes.c_uint32()
    data = ctypes.c_void_p()
    item = ctypes.c_void_p()
    svc, acct = service.encode(), account.encode()
    status = sec.SecKeychainFindGenericPassword(
        None, len(svc), svc, len(acct), acct, ctypes.byref(length), ctypes.byref(data), ctypes.byref(item),
    )
    if status != 0 or not item.value:
        raise WriterError("Claude's saved login couldn't be updated. Run `claude auth login`.")
    sec.SecKeychainItemFreeContent(None, data)
    blob = secret.encode()
    status = sec.SecKeychainItemModifyAttributesAndData(item, None, len(blob), blob)
    cf.CFRelease(item)
    if status != 0:
        raise WriterError("Claude's saved login couldn't be updated. Run `claude auth login`.")


def _claude_record() -> dict:
    cached = _TOKEN_CACHE.get("claude_record")
    if isinstance(cached, dict):
        return cached
    account = ""
    if sys.platform == "darwin":
        try:
            listed = subprocess.run(
                ["security", "find-generic-password", "-s", _CLAUDE_SERVICE],
                capture_output=True, text=True, timeout=8,
            )
            secret = subprocess.run(
                ["security", "find-generic-password", "-s", _CLAUDE_SERVICE, "-w"],
                capture_output=True, text=True, timeout=8,
            )
        except (OSError, subprocess.TimeoutExpired):
            raise WriterError("Claude's saved login couldn't be read. Run `claude auth login`, or paste an API key.") from None
        if secret.returncode != 0 or not secret.stdout.strip():
            raise WriterError("Claude's saved login couldn't be read. Run `claude auth login`, or paste an API key.")
        account = _keychain_account(listed.stdout)
        try:
            data = json.loads(secret.stdout)
        except ValueError:
            raise WriterError("Claude's saved login couldn't be read. Run `claude auth login`, or paste an API key.") from None
    else:
        path = Path.home() / ".claude" / ".credentials.json"
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            raise WriterError("Claude's saved login couldn't be read. Run `claude auth login`, or paste an API key.") from None
    token = (data.get("claudeAiOauth") or {}).get("accessToken") or ""
    if not token:
        raise WriterError("Sign in with `claude auth login`, or paste a Claude API key.")
    record = {"data": data, "account": account, "token": token}
    _TOKEN_CACHE["claude_record"] = record
    return record


def _refresh_claude(record: dict) -> str:
    oauth = record["data"].get("claudeAiOauth") or {}
    refresh = oauth.get("refreshToken") or ""
    if not refresh:
        raise WriterError("Claude login expired. Run `claude auth login`, or paste an API key.")
    scopes = oauth.get("scopes") if isinstance(oauth.get("scopes"), list) else []
    body = {"grant_type": "refresh_token", "refresh_token": refresh, "client_id": _CLAUDE_CLIENT_ID}
    if scopes:
        body["scope"] = " ".join(str(s) for s in scopes)
    status, raw = _post(_CLAUDE_TOKEN_URL, {"content-type": "application/json"}, json.dumps(body).encode())
    if status != 200:
        raise WriterError("Claude login expired. Run `claude auth login`, or paste an API key.")
    try:
        fresh = json.loads(raw)
    except ValueError:
        raise WriterError("Claude login expired. Run `claude auth login`, or paste an API key.") from None
    access = fresh.get("access_token") or ""
    if not access:
        raise WriterError("Claude login expired. Run `claude auth login`, or paste an API key.")
    oauth["accessToken"] = access
    if fresh.get("refresh_token"):
        oauth["refreshToken"] = fresh["refresh_token"]
    if isinstance(fresh.get("expires_in"), (int, float)):
        oauth["expiresAt"] = int((time.time() + float(fresh["expires_in"])) * 1000)
    record["data"]["claudeAiOauth"] = oauth
    record["token"] = access
    _TOKEN_CACHE["claude"] = access
    _TOKEN_CACHE["claude_record"] = record
    if record.get("account") and sys.platform == "darwin":
        try:
            _keychain_update(_CLAUDE_SERVICE, record["account"], json.dumps(record["data"]))
        except WriterError:
            pass  # this process still holds the refreshed login
    return access


def _claude_token() -> str:
    cached = _TOKEN_CACHE.get("claude")
    if isinstance(cached, str):
        return cached
    record = _claude_record()
    exp = (record["data"].get("claudeAiOauth") or {}).get("expiresAt")
    if isinstance(exp, (int, float)) and exp < (time.time() + 120) * 1000:
        return _refresh_claude(record)
    _TOKEN_CACHE["claude"] = record["token"]
    return record["token"]


def _jwt_payload(token: str) -> dict:
    try:
        part = token.split(".")[1]
        part += "=" * (-len(part) % 4)
        payload = json.loads(base64.urlsafe_b64decode(part))
    except (IndexError, ValueError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _chatgpt_record() -> dict:
    cached = _TOKEN_CACHE.get("openai_record")
    if isinstance(cached, dict):
        return cached
    path = _codex_auth_path()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        raise WriterError(_sign_in_message("openai")) from None
    tokens = data.get("tokens") or {}
    access, account = tokens.get("access_token") or "", tokens.get("account_id") or ""
    if data.get("auth_mode") != "chatgpt" or not access or not account:
        raise WriterError(_sign_in_message("openai"))
    record = {"data": data, "path": path, "access": access, "account": account}
    _TOKEN_CACHE["openai_record"] = record
    return record


def _save_codex(record: dict) -> None:
    path = record["path"]
    mode = path.stat().st_mode if path.exists() else 0o600
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record["data"]))
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _refresh_chatgpt(record: dict | None = None) -> tuple[str, str]:
    record = record or _chatgpt_record()
    tokens = record["data"].get("tokens") or {}
    refresh = tokens.get("refresh_token") or ""
    if not refresh:
        raise WriterError("ChatGPT login expired. Run `codex login`, or paste an OpenAI API key.")
    client_id = _jwt_payload(record["access"]).get("client_id") or _OPENAI_CLIENT_ID
    status, raw = _post(
        _OPENAI_TOKEN_URL,
        {"content-type": "application/x-www-form-urlencoded"},
        urlencode({"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id}).encode(),
    )
    if status != 200:
        raise WriterError("ChatGPT login expired. Run `codex login`, or paste an OpenAI API key.")
    try:
        fresh = json.loads(raw)
    except ValueError:
        raise WriterError("ChatGPT login expired. Run `codex login`, or paste an OpenAI API key.") from None
    access = fresh.get("access_token") or ""
    if not access:
        raise WriterError("ChatGPT login expired. Run `codex login`, or paste an OpenAI API key.")
    tokens["access_token"] = access
    if fresh.get("refresh_token"):
        tokens["refresh_token"] = fresh["refresh_token"]
    if fresh.get("id_token"):
        tokens["id_token"] = fresh["id_token"]
    record["data"]["tokens"] = tokens
    record["access"] = access
    _TOKEN_CACHE["openai"] = (access, record["account"])
    _TOKEN_CACHE["openai_record"] = record
    try:
        _save_codex(record)
    except OSError:
        pass  # this process still holds the refreshed login
    return access, record["account"]


def _chatgpt_access() -> tuple[str, str]:
    cached = _TOKEN_CACHE.get("openai")
    if isinstance(cached, tuple):
        return cached
    record = _chatgpt_record()
    exp = _jwt_payload(record["access"]).get("exp")
    if isinstance(exp, (int, float)) and exp < time.time() + 120:
        return _refresh_chatgpt(record)
    pair = (record["access"], record["account"])
    _TOKEN_CACHE["openai"] = pair
    return pair


def _post(url: str, headers: dict, payload: bytes, timeout: float = 90) -> tuple[int, bytes]:
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return res.status, res.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read()
    except urllib.error.URLError:
        raise WriterError("Couldn't reach the model. Check the internet connection.") from None


def _sse_text(raw: str) -> str:
    """The completed text of a Responses stream. Deltas are used only if it never finished."""
    done, deltas = [], []
    for block in raw.split("\n\n"):
        data = "\n".join(line[5:].strip() for line in block.splitlines() if line.startswith("data:"))
        if not data or data == "[DONE]":
            continue
        try:
            obj = json.loads(data)
        except ValueError:
            continue
        typ = obj.get("type") or ""
        if typ == "response.output_text.done":
            done.append(obj.get("text") or "")
        elif typ == "response.output_text.delta":
            deltas.append(obj.get("delta") or "")
        elif typ in {"error", "response.failed"} or obj.get("error"):
            err = obj.get("error") or obj
            raise WriterError("ChatGPT returned an error: " + _public_error(json.dumps(err)))
    text = "".join(done) or "".join(deltas)
    if not text:
        raise WriterError("ChatGPT returned an empty answer. Try again.")
    return text


def _claude_messages(token: str, body: dict) -> tuple[int, bytes]:
    return _post(
        "https://api.anthropic.com/v1/messages",
        {
            "authorization": f"Bearer {token}",
            "anthropic-version": "2023-06-01",
            "anthropic-beta": "oauth-2025-04-20",
            "content-type": "application/json",
        },
        json.dumps(body).encode(),
    )


def _claude_subscription(model: str, prompt: str, system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    token = _claude_token()
    body = {
        "model": model, "max_tokens": 2000, "system": system,
        "messages": [{"role": "user", "content": prompt}],
    }
    if schema is not None:
        body["output_config"] = {"effort": "low", "format": {"type": "json_schema", "schema": schema}}
    status, raw = _claude_messages(token, body)
    if status == 401:
        _TOKEN_CACHE.pop("claude", None)
        token = _refresh_claude(_claude_record())
        status, raw = _claude_messages(token, body)
    detail = raw.decode("utf-8", "replace")
    if status == 400 and "output_config" in body:
        body.pop("output_config", None)
        status, raw = _claude_messages(token, body)
        detail = raw.decode("utf-8", "replace")
    if status != 200:
        raise WriterError(f"Claude returned an error ({status}): {_public_error(detail, token)}")
    try:
        msg = json.loads(raw)
    except ValueError:
        raise WriterError("Claude's answer couldn't be read. Try again.") from None
    if msg.get("stop_reason") == "refusal":
        raise WriterError("Claude declined to write this. Use tags and detection instead.")
    return "".join(
        block.get("text", "") for block in msg.get("content") or []
        if isinstance(block, dict) and block.get("type") == "text"
    )


def _openai_failure(status: int, detail: str, model: str, *secrets: str) -> str:
    public = _public_error(detail, *secrets)
    if "model_not" in public or "not supported" in public.lower():
        return (f"ChatGPT can't use {model} with this login. Clear the model field to use the "
                "signed-in model, or pick another.")
    return f"ChatGPT returned an error ({status}): {public}"


def _openai_responses(access: str, account: str, body: dict) -> tuple[int, bytes]:
    return _post(
        _OPENAI_RESPONSES,
        {
            "authorization": f"Bearer {access}",
            "chatgpt-account-id": account,
            "openai-beta": "responses=experimental",
            "originator": "codex_cli_rs",
            "content-type": "application/json",
            "accept": "text/event-stream",
        },
        json.dumps(body).encode(),
    )


def _openai_subscription(model: str, prompt: str, system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    access, account = _chatgpt_access()
    refreshed = False
    for use_schema in ((True, False) if schema is not None else (False,)):
        body = {
            "model": model, "instructions": system, "input": [{"role": "user", "content": prompt}],
            "store": False, "stream": True,
        }
        if use_schema:
            body["text"] = {"format": {"type": "json_schema", "name": "reel_text", "schema": schema, "strict": True}}
        status, raw = _openai_responses(access, account, body)
        if status == 401 and not refreshed:
            _TOKEN_CACHE.pop("openai", None)
            access, account = _refresh_chatgpt()
            refreshed = True
            status, raw = _openai_responses(access, account, body)
        detail = raw.decode("utf-8", "replace")
        if status == 200:
            return _sse_text(detail)
        if status == 400 and use_schema and "model_not" not in detail and "not supported" not in detail.lower():
            continue
        raise WriterError(_openai_failure(status, detail, model, access, account))
    raise WriterError("ChatGPT didn't answer. Try again, or use tags and detection.")


def complete_subscription(provider: str, model: str, prompt: str, *,
                          system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    """One reply on the signed-in subscription. The prompt is text only."""
    if provider == "claude":
        return _claude_subscription(model, prompt, system, schema)
    if provider == "openai":
        return _openai_subscription(model, prompt, system, schema)
    raise WriterError(f"{PROVIDERS[provider][0]} has no subscription login. Paste an API key.")


def complete(provider: str, prompt: str, *, key: str | None = None, model: str | None = None,
             system: str = SYSTEM, schema: dict | None = SCHEMA) -> str:
    """One text reply. A pasted key selects the API; otherwise the subscription, then an env key.

    ``schema`` None asks for plain text. Footage never belongs in ``prompt``.
    """
    if provider not in PROVIDERS:
        raise WriterError(f"Unknown provider {provider!r}.")
    _, default, _, _ = PROVIDERS[provider]
    chosen = model or default
    if key:
        return CALLS[provider](_sdk(provider), key, chosen, prompt, system, schema)
    if provider in SUBSCRIPTION and subscription_ready(provider):
        return complete_subscription(provider, model or subscription_model(provider), prompt,
                                     system=system, schema=schema)
    if has_key(provider) or provider == "claude":
        return CALLS[provider](_sdk(provider), None, chosen, prompt, system, schema)
    raise WriterError(_sign_in_message(provider))


def draft(f: dict, provider: str = "detection", key: str | None = None, model: str | None = None) -> dict:
    if not f["clips"]:
        raise WriterError("Keep some clips first: the text is written for the clips in the reel.")
    if provider == "detection":
        return {**from_detection(f), "provider": "detection"}
    if provider not in PROVIDERS:
        raise WriterError(f"Unknown provider {provider!r}.")
    _, default, _, _ = PROVIDERS[provider]
    prompt = PROMPT.format(facts=describe(f), title=TITLE_LIMIT, caption=CAPTION_LIMIT, end=END_LIMIT)
    # A key typed into the dialog is an explicit request for the API. Otherwise
    # a subscription already on the machine is used, then an env key, then
    # Claude's own `ant auth login` profile.
    if key:
        raw = CALLS[provider](_sdk(provider), key, model or default, prompt)
    elif provider in SUBSCRIPTION and subscription_ready(provider):
        raw = complete_subscription(provider, model or subscription_model(provider), prompt)
    elif has_key(provider) or provider == "claude":
        raw = CALLS[provider](_sdk(provider), None, model or default, prompt)
    else:
        raise WriterError(_sign_in_message(provider))
    return {**validate(raw, f), "provider": provider}
