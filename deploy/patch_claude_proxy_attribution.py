#!/usr/bin/env python3
"""Apply 后置-5 header strip to /opt/newapi/claude-cache-proxy.py on server."""

from pathlib import Path

p = Path("/opt/newapi/claude-cache-proxy.py")
text = p.read_text(encoding="utf-8")
if "_strip_client_noise_headers" in text:
    print("already patched")
    raise SystemExit(0)

snippet = '''
# --- LiMa: strip cache-busting client headers (后置-5) ---
_DROP_HEADERS = {
    "x-stainless-package-version",
    "x-stainless-runtime",
    "x-stainless-runtime-version",
    "x-stainless-lang",
    "x-stainless-arch",
    "x-stainless-os",
    "x-stainless-retry-count",
    "x-stainless-timeout",
    "x-stainless-helper-method",
    "anthropic-dangerous-direct-browser-access",
    "x-app",
    "x-client-request-id",
}


def _strip_client_noise_headers(headers: dict) -> dict:
    out = {}
    for k, v in headers.items():
        lk = k.lower()
        if lk in _DROP_HEADERS or lk.startswith("x-stainless-") or "attribution" in lk:
            continue
        out[k] = v
    return out
# --- end LiMa ---
'''

marker = "app = FastAPI()"
if marker not in text:
    raise SystemExit("marker missing")
text = text.replace(marker, marker + "\n" + snippet, 1)

old = (
    "    headers = dict(request.headers)\n"
    '    headers.pop("host", None)\n'
    '    headers.pop("content-length", None)'
)
new = (
    "    headers = _strip_client_noise_headers(dict(request.headers))\n"
    '    headers.pop("host", None)\n'
    '    headers.pop("content-length", None)'
)
if old not in text:
    raise SystemExit("headers block missing")
text = text.replace(old, new, 1)
p.write_text(text, encoding="utf-8")
print("patched OK")
