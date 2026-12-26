# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# Modified for Jarvis, 2026-12: from NOCA's 3p_agents/codex/app/audit.py (redact). Changes: "key=value" in plain text and more names of
# secrets, only secret parts of a web address are removed (the rest is needed to find mistakes), key values known to Jarvis come from core/vault.py.
"""Takes secrets and pictures out of everything that is written to a log or a task file: passwords, tokens, cookies, keys, even when Jarvis has
never seen that key before. (core/vault.redact only hides keys it knows.)"""
import json, re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

HIDDEN = "[redacted]"
_PART = ("api_key", "apikey", "api-key", "auth_token", "access_token", "refresh_token", "id_token", "client_secret", "code_verifier", "device_code", "password", "passwd", "passcode", "authorization", "cookie",
         "private_key", "encrypted_content")
_WHOLE = {"token", "secret", "pin", "otp", "cvv", "screenshot", "base64", "headers"}
_URL_PART = re.compile(r"(?i)^(?:(?:x-)?(?:api[-_]?)?key|.*token|sig|signature|.*secret|password|pass|pwd|code|code_verifier|device_code|auth|session(?:id)?|x-amz-.*|x-goog-.*)$")
_PAIR = re.compile(r"(?i)\b(api[-_ ]?key|access[-_ ]?token|auth[-_ ]?token|refresh[-_ ]?token|id[-_]token|client[-_ ]?secret|code_verifier|device_code|authorization_code|password|passwd|passcode)(['\"]?\s*[:=]\s*['\"]?)(?!\[redacted)([^\s'\",;&}]{4,})")
_BEARER = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/-]{12,}=*")
_KNOWN = re.compile(r"\b(?:AIza[\w-]{30,}|gsk_\w{30,}|sk-[\w-]{20,}|nvapi-[\w-]{20,}|hf_\w{25,}|gh[pousr]_\w{30,}|github_pat_\w{30,}|xox[abprs]-[\w-]{10,}|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{10,})")


def _url(match):
    try:
        p = urlsplit(match.group())
        query = p.query
        if query:
            pairs = parse_qsl(query, keep_blank_values=True)
            if any(_URL_PART.match(k) for k, _ in pairs):
                query = urlencode([(k, "redacted" if _URL_PART.match(k) else v) for k, v in pairs])
        return urlunsplit((p.scheme, p.netloc.rsplit("@", 1)[-1], p.path, query, "" if re.search(r"(?i)token|key|secret", p.fragment) else p.fragment))
    except ValueError:
        return "[URL omitted]"


def _secret_name(k):
    k = str(k).lower()
    return k in _WHOLE or any(s in k for s in _PART)


def clean(value):
    """The same value without secrets. Works on text, lists and dictionaries, also JSON written as text."""
    if isinstance(value, bytes):
        return f"[{len(value)} bytes]"
    if isinstance(value, dict):
        return {k: HIDDEN if _secret_name(k) and v not in (None, "", False, True) else clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if not isinstance(value, str):
        return value
    if value.lstrip()[:1] in ("{", "[") and len(value) > 8:
        try:
            data = json.loads(value)
            new = clean(data)
            return value if new == data else json.dumps(new, ensure_ascii=False)
        except RecursionError:
            return "[nested JSON omitted]"
        except ValueError:
            pass
    if "data:image/" in value:
        value = re.sub(r"data:image/[^\s\"']+", "[image omitted]", value)
    if len(value) >= 2000:
        value = re.sub(r"[A-Za-z0-9+/]{2000,}={0,2}", "[binary text omitted]", value)
    value = _KNOWN.sub(HIDDEN, _BEARER.sub(lambda m: m.group(1) + " " + HIDDEN, value))
    value = _PAIR.sub(lambda m: m.group(1) + m.group(2) + HIDDEN, value)
    return re.sub(r"https?://[^\s\"'<>]+", _url, value) if "://" in value else value
