"""The AI services Jarvis can use, and their keys: list, test, save, remove. Used by the setup window and the Settings page.
A key is stored encrypted (core/vault.py); it is never printed, logged or shown again."""
import os, re
from core import config, vault

# (id, name, where to get the key, what to say about it, free?)
SERVICES = [
    ("gemini", "Google Gemini", "https://aistudio.google.com/apikey",
     "Best start: free, sees the screen, no card needed.", True),
    ("groq", "Groq", "https://console.groq.com/keys", "Free and very fast. Takes over when Gemini is used up.", True),
    ("openrouter", "OpenRouter", "https://openrouter.ai/keys", "Free models from many companies, about 50 questions a day.", True),
    ("nvidia", "NVIDIA", "https://build.nvidia.com", "Free strong models.", True),
    ("zai", "Z.ai (GLM)", "https://z.ai/manage-apikey/apikey-list", "Free Flash models.", True),
    ("cloudflare", "Cloudflare", "https://dash.cloudflare.com/?to=/:account/ai/workers-ai", "Free daily allowance. Needs the token and the account id.", True),
    ("cohere", "Cohere", "https://dashboard.cohere.com/api-keys", "Free trial key. Slow, used last.", True),
    ("anthropic", "Claude (Anthropic)", "https://platform.claude.com/keys/api-keys", "Paid by use. Used first when you add it.", False),
    ("openai", "OpenAI", "https://platform.openai.com/api-keys", "Paid by use. Used first when you add it.", False),
]


def provider(sid):
    return config.get(f"models.providers.{sid}") or {}


def names(sid):
    """The secrets this service needs: its key, then things like Cloudflare's account id."""
    p = provider(sid)
    return [p["key_env"]] + list(p.get("needs_env") or []) if p.get("key_env") else []


def has(sid):
    need = names(sid)
    return bool(need) and all(os.environ.get(n, "").strip() for n in need)


def any_brain():
    """At least one service can answer (or a brain on this PC is set up)."""
    return any(has(s[0]) for s in SERVICES) or bool(config.get("models.tiers.local"))


def tidy(value):
    """What people paste: spaces, quotes, 'Bearer ...', NAME=value."""
    v = re.sub(r"[\s\u200b-\u200f\u202a-\u202e\ufeff]+", " ", str(value or "")).strip().strip("\"'`").strip()
    v = re.sub(r"(?i)^(?:bearer\s+|[A-Z_]{4,40}\s*=\s*)", "", v)
    return v.strip().strip("\"'")


def test(sid, values=None, get=None, post=None):
    """(ok, sentence for the user). ok None = could not be checked now (no internet, service busy): the key may be fine.
    values: {secret name: value} not saved yet. A real, tiny question is asked: a model list can open without a good key."""
    import requests
    get, post = get or requests.get, post or requests.post
    p, values = provider(sid), {**{n: os.environ.get(n, "") for n in names(sid)}, **(values or {})}
    if not p or not all(values.get(n, "").strip() for n in names(sid)):
        return False, "The key is empty."
    key = values[p["key_env"]]
    if re.search(r"\s", key) or not key.isascii():
        return False, "That does not look like a key: it has spaces or strange characters. Copy it again."
    url = re.sub(r"\{(\w+)\}", lambda m: values.get(m.group(1), ""), p["url"])
    models = [m.split(":", 1)[1] for t in ("fast", "smart") for m in config.get(f"models.tiers.{t}", []) or [] if m.startswith(sid + ":")]
    head = {"Authorization": f"Bearer {key}"}
    try:
        if models and models[0] == "auto-free":
            r = get("https://openrouter.ai/api/v1/key", headers=head, timeout=15)
        else:
            body = {"model": models[0], "messages": [{"role": "user", "content": "Say OK"}], "stream": False}
            r = post(url, headers=head, json=body, timeout=30)
    except requests.RequestException:
        return None, "I could not reach the service. Check the internet connection and test again."
    text = r.text[:400]
    if r.status_code == 200:
        return True, "The key works."
    if r.status_code == 429:
        return True, "The key works, but its free limit is used up right now."
    if r.status_code in (401, 403) or re.search(r"(?i)api.?key.{0,20}(not valid|invalid|expired)|invalid.{0,12}(api.?)?key", text):
        return False, "The service says this key is wrong or expired. Copy it again, all of it."
    if r.status_code == 402 or re.search(r"(?i)credit|billing|payment", text):
        return False, "The key is right, but the account has no credit."
    if r.status_code == 404:
        return None, "The key was accepted, but the first model is not offered to this account. Jarvis will try the others."
    return None, f"The service is not answering normally now (code {r.status_code}). Try again in a minute."


def save(values):
    """{secret name: value}: encrypted, and used from the next question on."""
    from core import llm
    for name, value in values.items():
        value = tidy(value)
        if not value:
            continue
        vault.set_secret(name, value)
        os.environ[name] = value
        if os.path.isfile(vault.ENV):              # an old plain line in .env would win at the next start
            with open(vault.ENV, encoding="utf-8-sig") as f:
                old = {k for _, k, _ in vault.parse_env(f.read()) if k}
            if name in old:
                vault._rewrite_env(vault.ENV, {name: vault.MARK})
    llm.forget_failures(values)


def remove(sid):
    p = provider(sid)
    env = p.get("key_env")
    if not env:
        return
    gone = {n for n in [env] + [f"{env}_{i}" for i in range(2, 10)] + list(p.get("needs_env") or [])}
    vault.delete_secrets(gone)
    for n in gone:
        os.environ.pop(n, None)
