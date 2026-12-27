"""Keeps a copy of each session's QR image in a private Supabase Storage bucket.

Does nothing unless SUPABASE_URL and SUPABASE_SECRET_KEY are set. A storage problem is logged
and never breaks the app: the QR can always be generated again from the database.
"""
import json
import logging
import os
import urllib.error
import urllib.request

URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
KEY = os.environ.get("SUPABASE_SECRET_KEY", "").strip()
BUCKET = "qr-codes"
log = logging.getLogger("uvicorn.error")


def enabled() -> bool:
    return bool(URL and KEY)


def _request(method: str, path: str, data: bytes | None = None, content_type: str | None = None) -> bytes:
    headers = {"apikey": KEY}
    if KEY.startswith("eyJ"):  # older service_role keys also need this; new sb_secret_ keys must not send it
        headers["Authorization"] = f"Bearer {KEY}"
    if content_type:
        headers["Content-Type"] = content_type
        headers["x-upsert"] = "true"
    request = urllib.request.Request(f"{URL}/storage/v1/{path}", data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=8) as response:
        return response.read()


def load(name: str) -> bytes | None:
    if not enabled():
        return None
    try:
        return _request("GET", f"object/{BUCKET}/{name}")
    except urllib.error.HTTPError:
        return None  # not saved yet
    except Exception as e:
        log.warning("QR bucket read failed: %s", e)
        return None


def save(name: str, png: bytes) -> None:
    if not enabled():
        return
    upload = lambda: _request("POST", f"object/{BUCKET}/{name}", png, "image/png")
    try:
        try:
            upload()
        except urllib.error.HTTPError:
            # Most likely the bucket doesn't exist yet: create it (private) and retry once.
            body = json.dumps({"id": BUCKET, "name": BUCKET, "public": False}).encode()
            _request("POST", "bucket", body, "application/json")
            upload()
    except Exception as e:
        log.warning("QR bucket save failed: %s", e)


def delete(name: str) -> None:
    if not enabled():
        return
    try:
        _request("DELETE", f"object/{BUCKET}/{name}")
    except Exception as e:
        log.warning("QR bucket delete failed: %s", e)
