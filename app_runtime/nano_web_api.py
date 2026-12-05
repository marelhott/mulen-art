"""FastAPI router porting Mulen Nano's 5 lightweight backend endpoints onto Modal.

Endpoints (no Vercel, no Supabase — purely Modal + Cloudflare R2):
  - GET  /api/public-config
  - POST /api/bank
  - POST /api/provider-generate
  - POST /api/provider-key-test
  - POST /api/r2-presign
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import math
import os
import re
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

JSON_HEADERS = {"Cache-Control": "no-store"}

IMAGE_TYPES = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
}
KEY_PATTERN = re.compile(
    r"^(u/u[0-9a-f]{12}/)?(items|thumbs)/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.(jpg|png|webp|gif)$"
)
INDEX_KEY = "index.json"
USERS_KEY = "users.json"
DOWNLOAD_EXPIRES = 3600
UPLOAD_EXPIRES = 900
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
MAX_KEYS_PER_CALL = 200
MAX_INDEX_BYTES = 4 * 1024 * 1024
MAX_ITEMS = 50000
FAILED_LOGIN_DELAY_S = 1.2

OWNER_ID = "owner"
DEFAULT_OWNER_NAME = "mara"
PIN_PATTERN = re.compile(r"^\d{6,12}$")
MAX_FAILS = 5
LOCK_MS = 15 * 60 * 1000
INVITE_MS = 7 * 24 * 60 * 60 * 1000
MAX_USERS = 20
WRITE_RETRIES = 4
USER_CACHE_S = 15.0

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_TEXT_MODEL = "google/gemini-4-hydrogen"
DEFAULT_VISION_MODEL = "google/gemini-4-hydrogen"
DEFAULT_IMAGE_MODEL = "google/gemini-3-pro-image"

QWEN_MODELS = {
    "venice/qwen-edit-uncensored": {"id": "qwen-edit-uncensored", "max": 3, "promptMax": 1500},
    "venice/qwen-image-2-1-turbo-edit": {"id": "qwen-image-2-1-turbo-edit", "max": 6, "promptMax": 10000},
    "venice/qwen-image-2-1-pro-edit": {"id": "qwen-image-2-1-pro-edit", "max": 10, "promptMax": 10000},
}
QWEN_RATIOS = {"1:1", "3:2", "16:9", "21:9", "9:16", "2:3", "3:4", "4:3", "4:5"}
DATA_IMG_RE = re.compile(r"^data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=\s]+$")


class UserError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class ProviderError(Exception):
    def __init__(self, message: str, status: int = 500, provider: str | None = None, is_byok: Any = None, quota: Any = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.provider = provider
        self.is_byok = is_byok
        self.quota = quota


def _env(name: str) -> str:
    return str(os.environ.get(name, "") or "").strip()


def clean_key(value: Any) -> str:
    key = str(value if value is not None else "").strip()
    for _ in range(2):
        key = re.sub(r"\\n$", "", key).strip()
        if len(key) >= 2 and key[0] == key[-1] and key[0] in ("'", '"'):
            key = key[1:-1].strip()
    return key


def _json_response(status: int, payload: dict[str, Any]) -> JSONResponse:
    return JSONResponse(status_code=status, content=payload, headers=JSON_HEADERS)


# ---------------------------------------------------------------------------
# Crypto, Tokens, AWS SigV4 R2 Presigning (byte-for-byte compatible with Node)
# ---------------------------------------------------------------------------

def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * ((4 - len(text) % 4) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sha256_hex(msg: str) -> str:
    return hashlib.sha256(msg.encode("utf-8")).hexdigest()


def _hmac_bytes(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _hmac_hex(secret: str, msg: str) -> str:
    return hmac.new(secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()


def safe_equal(a: str, b: str) -> bool:
    ha = hashlib.sha256(str(a).encode("utf-8")).digest()
    hb = hashlib.sha256(str(b).encode("utf-8")).digest()
    return hmac.compare_digest(ha, hb)


def sign_token(secret: str, now_ms: int | None = None, ttl_ms: int | None = None, claims: dict[str, Any] | None = None) -> dict[str, Any]:
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    exp = None if ttl_ms is None else now_ms + ttl_ms
    body: dict[str, Any] = dict(claims or {})
    body["exp"] = exp
    if exp is None:
        body["remember"] = True
        body["nonce"] = str(uuid.uuid4())
    payload = _b64url_encode(json.dumps(body, separators=(",", ":")).encode("utf-8"))
    return {"token": f"{payload}.{_hmac_hex(secret, payload)}", "expiresAt": exp}


def read_claims(secret: str, token: str, now_ms: int | None = None) -> dict[str, Any] | None:
    if not secret or not isinstance(token, str):
        return None
    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    payload, sig = parts
    if not safe_equal(sig, _hmac_hex(secret, payload)):
        return None
    try:
        claims = json.loads(_b64url_decode(payload).decode("utf-8"))
    except Exception:
        return None
    now_ms = int(time.time() * 1000) if now_ms is None else now_ms
    exp = claims.get("exp")
    valid = (exp is None and claims.get("remember") is True and isinstance(claims.get("nonce"), str) and len(claims["nonce"]) > 0) or (
        isinstance(exp, (int, float)) and exp > now_ms
    )
    return claims if valid else None


def bearer_token(headers: Any) -> str:
    raw = str(headers.get("authorization") or headers.get("Authorization") or "")
    m = re.match(r"^Bearer\s+(.+)$", raw, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def encode_rfc3986(value: str) -> str:
    return quote(str(value), safe="-_.~")


def presign_object(
    *,
    method: str,
    account_id: str,
    bucket: str,
    key: str,
    access_key_id: str,
    secret_access_key: str,
    expires: int = 3600,
    content_type: str | None = None,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = amz_date[:8]
    host = f"{account_id}.r2.cloudflarestorage.com"
    region = "auto"
    scope = f"{date_stamp}/{region}/s3/aws4_request"

    headers = {"content-type": content_type, "host": host} if content_type else {"host": host}
    names = sorted(headers.keys())
    signed_headers = ";".join(names)
    canonical_headers = "".join(f"{name}:{headers[name]}\n" for name in names)

    query = {
        "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
        "X-Amz-Credential": f"{access_key_id}/{scope}",
        "X-Amz-Date": amz_date,
        "X-Amz-Expires": str(expires),
        "X-Amz-SignedHeaders": signed_headers,
    }
    canonical_query = "&".join(f"{encode_rfc3986(k)}={encode_rfc3986(query[k])}" for k in sorted(query.keys()))
    canonical_uri = "/" + encode_rfc3986(bucket) + "/" + "/".join(encode_rfc3986(seg) for seg in key.split("/"))
    canonical_request = "\n".join([method, canonical_uri, canonical_query, canonical_headers, signed_headers, "UNSIGNED-PAYLOAD"])
    string_to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, _sha256_hex(canonical_request)])

    k_date = _hmac_bytes(f"AWS4{secret_access_key}".encode("utf-8"), date_stamp)
    k_region = _hmac_bytes(k_date, region)
    k_service = _hmac_bytes(k_region, "s3")
    k_signing = _hmac_bytes(k_service, "aws4_request")
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"https://{host}{canonical_uri}?{canonical_query}&X-Amz-Signature={signature}"


def hash_pin(pin: str, salt: str | None = None) -> dict[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(str(pin).encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1, dklen=32).hex()
    return {"salt": salt, "hash": digest}


def pin_matches(pin: str, stored: dict[str, Any]) -> bool:
    return safe_equal(hash_pin(pin, stored["salt"])["hash"], stored["hash"])


def is_owned_key(key: Any, prefix: str) -> bool:
    if not isinstance(key, str) or not KEY_PATTERN.match(key):
        return False
    return key.startswith(prefix) if prefix else not key.startswith("u/")


def validate_index(index: Any, prefix: str = "") -> str | None:
    if not isinstance(index, dict):
        return "Index není objekt."
    if index.get("version") != 1:
        return "Nepodporovaná verze indexu."
    rev = index.get("rev")
    if not isinstance(rev, int) or isinstance(rev, bool) or rev < 0:
        return "Neplatná revize indexu."
    if not isinstance(index.get("folders"), list) or not isinstance(index.get("items"), list):
        return "Index musí mít složky i položky."
    if len(index["items"]) > MAX_ITEMS:
        return "Příliš mnoho položek."
    for item in index["items"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            return "Položka bez id."
        if "itemKey" in item and not is_owned_key(item["itemKey"], prefix):
            return "Položka má neplatný klíč."
        if "thumbKey" in item and not is_owned_key(item["thumbKey"], prefix):
            return "Položka má neplatný klíč náhledu."
    if len(json.dumps(index, separators=(",", ":")).encode("utf-8")) > MAX_INDEX_BYTES:
        return "Index je příliš velký."
    return None


# ---------------------------------------------------------------------------
# R2 Users Store & Bank Auth
# ---------------------------------------------------------------------------

_user_cache: dict[str, Any] = {"bucket": None, "data": None, "at": 0.0}


def _empty_users() -> dict[str, Any]:
    return {"version": 1, "owner": {"name": DEFAULT_OWNER_NAME, "ver": 0, "legacyRevoked": False}, "users": []}


def _normalize_name(name: Any) -> str:
    return re.sub(r"\s+", " ", str(name or "").strip()).lower()


def _accounts(data: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(OWNER_ID, data["owner"])] + [(rec["id"], rec) for rec in data.get("users", [])]


def _find_by_id(data: dict[str, Any], uid: str) -> tuple[str, dict[str, Any]] | None:
    for aid, rec in _accounts(data):
        if aid == uid:
            return (aid, rec)
    return None


def _public_user(uid: str, rec: dict[str, Any]) -> dict[str, Any]:
    return {"id": uid, "name": rec["name"], "role": "owner" if uid == OWNER_ID else "user"}


def _key_prefix(uid: str) -> str:
    return "" if uid == OWNER_ID else f"u/{uid}/"


def _bank_config() -> tuple[dict[str, str], list[str]]:
    cfg = {
        "accountId": _env("R2_ACCOUNT_ID"),
        "accessKeyId": _env("R2_ACCESS_KEY_ID"),
        "secretAccessKey": _env("R2_SECRET_ACCESS_KEY"),
        "bucket": _env("BANK_BUCKET") or "mulen-nano",
        "passphrase": _env("BANK_PASSPHRASE"),
        "tokenSecret": _env("BANK_TOKEN_SECRET"),
    }
    required = ["R2_ACCOUNT_ID", "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY", "BANK_PASSPHRASE", "BANK_TOKEN_SECRET"]
    mapping = {
        "R2_ACCOUNT_ID": cfg["accountId"],
        "R2_ACCESS_KEY_ID": cfg["accessKeyId"],
        "R2_SECRET_ACCESS_KEY": cfg["secretAccessKey"],
        "BANK_PASSPHRASE": cfg["passphrase"],
        "BANK_TOKEN_SECRET": cfg["tokenSecret"],
    }
    missing = [name for name in required if not mapping[name]]
    return cfg, missing


async def _r2_read_json(cfg: dict[str, str], key: str, default_factory) -> tuple[dict[str, Any], str | None]:
    url = presign_object(
        method="GET",
        account_id=cfg["accountId"],
        bucket=cfg["bucket"],
        key=key,
        access_key_id=cfg["accessKeyId"],
        secret_access_key=cfg["secretAccessKey"],
        expires=60,
    )
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.get(url, headers={"Accept-Encoding": "identity"})
    if resp.status_code == 404:
        return default_factory(), None
    if not resp.is_success:
        raise RuntimeError(f"R2 čtení {key} selhalo (HTTP {resp.status_code}).")
    return resp.json(), resp.headers.get("etag")


async def _r2_write_json(cfg: dict[str, str], key: str, data: dict[str, Any], etag: str | None) -> tuple[bool, str | None]:
    url = presign_object(
        method="PUT",
        account_id=cfg["accountId"],
        bucket=cfg["bucket"],
        key=key,
        access_key_id=cfg["accessKeyId"],
        secret_access_key=cfg["secretAccessKey"],
        expires=60,
    )
    headers = {"Content-Type": "application/json"}
    if etag:
        headers["If-Match"] = etag
    else:
        headers["If-None-Match"] = "*"
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.put(url, headers=headers, content=json.dumps(data, separators=(",", ":")).encode("utf-8"))
    if resp.status_code == 412:
        return True, None
    if not resp.is_success:
        raise RuntimeError(f"R2 zápis {key} selhalo (HTTP {resp.status_code}).")
    return False, resp.headers.get("etag")


async def _cached_users(cfg: dict[str, str]) -> dict[str, Any]:
    bucket_key = f"{cfg['accountId']}/{cfg['bucket']}"
    if _user_cache["bucket"] == bucket_key and _user_cache["data"] is not None and (time.monotonic() - _user_cache["at"]) < USER_CACHE_S:
        return _user_cache["data"]
    data, _ = await _r2_read_json(cfg, USERS_KEY, _empty_users)
    _user_cache["bucket"] = bucket_key
    _user_cache["data"] = data
    _user_cache["at"] = time.monotonic()
    return data


async def _mutate_users(cfg: dict[str, str], fn) -> Any:
    for _ in range(WRITE_RETRIES):
        data, etag = await _r2_read_json(cfg, USERS_KEY, _empty_users)
        result = fn(data)
        conflict, _ = await _r2_write_json(cfg, USERS_KEY, data, etag)
        _user_cache["data"] = None
        if not conflict:
            return result
    raise UserError(409, "Účty mezitím změnil někdo jiný. Zkus to znovu.")


async def authenticate_bank(headers: Any) -> dict[str, Any] | None:
    secret = _env("BANK_TOKEN_SECRET")
    claims = read_claims(secret, bearer_token(headers))
    if not claims:
        return None
    cfg, _ = _bank_config()
    if cfg["accountId"] and cfg["accessKeyId"] and cfg["secretAccessKey"]:
        data = await _cached_users(cfg)
    else:
        data = _empty_users()
    uid = claims.get("uid")
    if uid is None:
        return None if data["owner"].get("legacyRevoked") else _public_user(OWNER_ID, data["owner"])
    entry = _find_by_id(data, uid)
    if not entry or entry[1].get("ver") != claims.get("ver"):
        return None
    return _public_user(entry[0], entry[1])


# ---------------------------------------------------------------------------
# OpenRouter & Venice Providers
# ---------------------------------------------------------------------------

def _is_external_model(model: Any) -> bool:
    return model in QWEN_MODELS or model == "venice/lustify-v8"


def _clean_json_text(val: Any) -> str:
    return re.sub(r"```json\n?|```", "", str(val or "")).strip()


def _text_from_or(data: dict[str, Any]) -> str:
    content = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        return "".join(str(p.get("text") or "") for p in content if isinstance(p, dict)).strip()
    return ""


def _image_from_or(data: dict[str, Any]) -> str | None:
    msg = ((data.get("choices") or [{}])[0]).get("message") or {}
    candidates = [
        *(data.get("data") or []),
        *(msg.get("images") or []),
        *(data.get("images") or []),
        *(msg.get("content") if isinstance(msg.get("content"), list) else []),
    ]
    for item in candidates:
        if not isinstance(item, dict):
            continue
        url = (item.get("image_url") or {}).get("url") if isinstance(item.get("image_url"), dict) else None
        url = url or item.get("url") or item.get("data_url") or item.get("b64_json")
        if not url:
            continue
        if str(url).startswith("data:"):
            return str(url)
        if item.get("b64_json"):
            mime = item.get("media_type") or item.get("mime_type") or "image/png"
            return f"data:{mime};base64,{item['b64_json']}"
        return str(url)
    return None


def _openrouter_headers(api_key: str | None = None) -> dict[str, str]:
    key = clean_key(api_key or os.environ.get("OPENROUTER_API_KEY"))
    if not key:
        raise ProviderError("OPENROUTER_API_KEY není nastavený na serveru.", status=500)
    return {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "HTTP-Referer": _env("OPENROUTER_HTTP_REFERER") or "https://mailhospodarsky--i.modal.run",
        "X-Title": _env("OPENROUTER_X_TITLE") or "Mulen Nano",
    }


async def _or_request(path: str, payload: dict[str, Any], *, timeout_s: float = 120.0, api_key: str | None = None) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=timeout_s) as client:
        resp = await client.post(f"{OPENROUTER_BASE_URL}{path}", headers=_openrouter_headers(api_key), json=payload)
    try:
        data = resp.json()
    except Exception:
        data = {}
    if not resp.is_success:
        err_obj = data.get("error") if isinstance(data.get("error"), dict) else {}
        meta = err_obj.get("metadata") if isinstance(err_obj.get("metadata"), dict) else {}
        raw = meta.get("raw")
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except Exception:
                pass
        upstream_msg = raw if isinstance(raw, str) else ((raw.get("error") or {}).get("message") or raw.get("message") if isinstance(raw, dict) else None)
        summary = err_obj.get("message") or data.get("message") or f"OpenRouter HTTP {resp.status_code}"
        parts = [p for p in [meta.get("provider_name"), summary, upstream_msg] if p]
        msg = re.sub(r"data:[^\s\"']+", "[data]", " — ".join(str(p) for p in parts))[:2400]
        raise ProviderError(msg, status=resp.status_code, provider=meta.get("provider_name"), is_byok=meta.get("is_byok"))
    return data


async def _or_generate_text(prompt: str, *, images: list[str] | None = None, model: str = DEFAULT_TEXT_MODEL, temperature: float = 0.4, max_tokens: int = 2048, api_key: str | None = None) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img in (images or []):
        if img:
            content.append({"type": "image_url", "image_url": {"url": str(img)}})
    data = await _or_request(
        "/chat/completions",
        {"model": model, "messages": [{"role": "user", "content": content}], "temperature": temperature, "max_tokens": max_tokens},
        api_key=api_key,
    )
    text = _text_from_or(data)
    if not text:
        raise ProviderError("OpenRouter model nevrátil textový výstup.")
    return {"text": text, "modelId": data.get("model") or model}


async def _or_generate_image(prompt: str, *, images: list[Any] | None = None, model: str = DEFAULT_IMAGE_MODEL, aspect_ratio: str | None = None, resolution: str | None = None, api_key: str | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"model": model, "prompt": str(prompt or "")}
    refs = []
    for img in (images or []):
        if isinstance(img, dict):
            refs.append(img)
        elif img:
            refs.append({"type": "image_url", "image_url": {"url": str(img)}})
    if refs:
        payload["input_references"] = refs
    if aspect_ratio and aspect_ratio != "Original":
        payload["aspect_ratio"] = aspect_ratio
    if resolution:
        payload["resolution"] = resolution
    data = await _or_request("/images", payload, timeout_s=300.0, api_key=api_key)
    image = _image_from_or(data)
    if not image:
        text = _text_from_or(data)
        raise ProviderError(f"Model nevrátil obrázek: {text[:300]}" if text else "OpenRouter model nevrátil obrázek.")
    return {"imageBase64": image, "modelId": data.get("model") or model}


async def _venice_generate(body: dict[str, Any]) -> dict[str, Any]:
    model = body.get("preferredModel")
    key = clean_key(body.get("externalApiKey") or os.environ.get("VENICE_API_KEY"))
    if not key:
        raise ProviderError("Chybí VENICE_API_KEY. Zadej klíč v nastavení nebo jej nastav na serveru.", status=500)
    raw_imgs = body.get("images") if isinstance(body.get("images"), list) else []
    images = [item.get("data") if isinstance(item, dict) else item for item in raw_imgs]
    for img in images:
        if not isinstance(img, str) or not DATA_IMG_RE.match(img):
            raise ProviderError("Vstup musí být obrázek PNG, JPEG nebo WebP v datovém formátu.", status=400)
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise ProviderError("Zadej prompt.", status=400)

    if model in QWEN_MODELS:
        qwen = QWEN_MODELS[model]
        if not images:
            raise ProviderError("Qwen Edit vyžaduje alespoň jeden vstupní obrázek.", status=400)
        if len(images) > qwen["max"]:
            raise ProviderError(f"Tento Qwen podporuje nejvýše {qwen['max']} vstupních obrázků.", status=400)
        if len(prompt) > qwen["promptMax"]:
            raise ProviderError(f"Prompt pro tento Qwen smí mít nejvýše {qwen['promptMax']} znaků.", status=400)
        multi = len(images) > 1
        payload: dict[str, Any] = {"modelId": qwen["id"], "images": images, "prompt": prompt} if multi else {"model": qwen["id"], "image": images[0], "prompt": prompt}
        payload["safe_mode"] = False
        payload["output_format"] = "png"
        ar = body.get("aspectRatio")
        if ar and ar != "Original":
            if ar not in QWEN_RATIOS:
                raise ProviderError("Tento poměr stran Qwen nepodporuje.", status=400)
            payload["aspect_ratio"] = ar
        res = body.get("resolution")
        if qwen["id"] != "qwen-edit-uncensored" and res:
            if res not in ("1K", "2K"):
                raise ProviderError("Qwen Turbo a Pro podporují rozlišení 1K nebo 2K.", status=400)
            payload["resolution"] = res
        url = f"https://api.venice.ai/api/v1/image/{'multi-edit' if multi else 'edit'}"
        async with httpx.AsyncClient(timeout=270.0) as client:
            resp = await client.post(url, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload)
        if not resp.is_success:
            raise ProviderError(f"Venice HTTP {resp.status_code}.", status=resp.status_code)
        mime = (resp.headers.get("content-type") or "").split(";")[0]
        if mime not in ("image/png", "image/jpeg", "image/webp") or not resp.content:
            raise ProviderError("Venice nevrátil obrázek.")
        b64 = base64.b64encode(resp.content).decode("ascii")
        return {"imageBase64": f"data:{mime};base64,{b64}", "modelId": model}

    if model == "venice/lustify-v8":
        if images:
            raise ProviderError("Lustify v8 zde podporuje pouze generování z textu.", status=400)
        if len(prompt) > 1500:
            raise ProviderError("Prompt Lustify smí mít nejvýše 1500 znaků.", status=400)
        ratio = 1.0
        ar = body.get("aspectRatio")
        if ar and ar != "Original":
            m = re.match(r"^(\d+):(\d+)$", str(ar))
            if not m:
                raise ProviderError("Neplatný poměr stran.", status=400)
            ratio = int(m.group(1)) / max(1, int(m.group(2)))
        ratio = min(4.0, max(0.25, ratio))
        width = round((1024 if ratio >= 1 else 1024 * ratio) / 8) * 8
        height = round((1024 if ratio <= 1 else 1024 / ratio) / 8) * 8
        payload = {"model": "lustify-v8", "prompt": prompt, "width": width, "height": height, "format": "png", "return_binary": False, "safe_mode": False}
        async with httpx.AsyncClient(timeout=270.0) as client:
            resp = await client.post("https://api.venice.ai/api/v1/image/generate", headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, json=payload)
        if not resp.is_success:
            raise ProviderError(f"Venice HTTP {resp.status_code}.", status=resp.status_code)
        data = resp.json()
        imgs = data.get("images") or []
        if not imgs or not isinstance(imgs[0], str):
            raise ProviderError("Lustify nevrátil obrázek.")
        img_str = imgs[0]
        return {"imageBase64": img_str if img_str.startswith("data:image/") else f"data:image/png;base64,{img_str}", "modelId": model}

    raise ProviderError("Nepodporovaný externí model.", status=400)


# ---------------------------------------------------------------------------
# FastAPI Router
# ---------------------------------------------------------------------------

def create_nano_router() -> APIRouter:
    router = APIRouter()

    @router.get("/api/public-config")
    async def public_config():
        return _json_response(200, {
            "r2PublicModelsBaseUrl": "",
            "r2PublicLorasBaseUrl": "",
            "workflowUrl": "",
            "openRouter": bool(_env("OPENROUTER_API_KEY")),
            "venice": bool(_env("VENICE_API_KEY")),
        })

    @router.post("/api/bank")
    async def bank_endpoint(request: Request):
        try:
            try:
                body = await request.json()
                if not isinstance(body, dict):
                    body = {}
            except Exception:
                return _json_response(400, {"error": "Invalid JSON body"})

            op = str(body.get("op") or "")
            cfg, missing = _bank_config()
            if op == "status":
                return _json_response(200, {"configured": len(missing) == 0, "missing": missing})
            if missing:
                return _json_response(503, {"error": "Databanka není nakonfigurovaná.", "missing": missing})

            def _session(user: dict[str, Any], ver: int) -> JSONResponse:
                tok = sign_token(cfg["tokenSecret"], claims={"uid": user["id"], "ver": ver})
                return _json_response(200, {**tok, "user": user})

            if op == "login":
                name = body.get("name")
                pin = body.get("passphrase")
                now_ms = int(time.time() * 1000)
                owner_reset = _env("BANK_OWNER_RESET") == "1"
                try:
                    data, etag = await _r2_read_json(cfg, USERS_KEY, _empty_users)
                    wanted = _normalize_name(name)
                    recovering = owner_reset and (not wanted or wanted == DEFAULT_OWNER_NAME or wanted == _normalize_name(data["owner"]["name"]))
                    entry = _find_by_id(data, OWNER_ID) if recovering else None
                    if not entry:
                        for aid, rec in _accounts(data):
                            if _normalize_name(rec["name"]) == wanted:
                                entry = (aid, rec)
                                break
                    if not entry and not wanted and not data["owner"].get("pin"):
                        entry = _find_by_id(data, OWNER_ID)
                    if not entry:
                        raise UserError(401, "Nesprávné jméno nebo PIN.")
                    aid, rec = entry
                    if (rec.get("lockedUntil") or 0) > now_ms:
                        mins = math.ceil((rec["lockedUntil"] - now_ms) / 60000)
                        raise UserError(429, f"Příliš mnoho špatných pokusů. Zkus to znovu za {mins} min.")
                    if rec.get("lockedUntil"):
                        rec.pop("lockedUntil", None)
                        rec["fails"] = 0
                    rec["fails"] = (rec.get("fails") or 0) + 1
                    if rec["fails"] >= MAX_FAILS:
                        rec["lockedUntil"] = now_ms + LOCK_MS
                    conflict, _ = await _r2_write_json(cfg, USERS_KEY, data, etag)
                    _user_cache["data"] = None
                    if conflict:
                        raise UserError(429, "Probíhá jiný pokus o přihlášení. Zkus to za chvíli.")
                    if rec.get("pin") and not (recovering and aid == OWNER_ID):
                        ok = isinstance(pin, str) and pin_matches(pin, rec["pin"])
                    else:
                        ok = aid == OWNER_ID and bool(cfg["passphrase"]) and isinstance(pin, str) and safe_equal(pin, cfg["passphrase"])
                    if not ok:
                        raise UserError(401, "Nesprávné jméno nebo PIN.")

                    def _clear_fails(fresh: dict[str, Any]):
                        cur = _find_by_id(fresh, aid)
                        if not cur or cur[1].get("ver") != rec.get("ver"):
                            raise UserError(401, "Nesprávné jméno nebo PIN.")
                        cur[1]["fails"] = 0
                        cur[1].pop("lockedUntil", None)
                        return _public_user(aid, cur[1]), cur[1]["ver"]

                    user, ver = await _mutate_users(cfg, _clear_fails)
                    return _session(user, ver)
                except UserError as err:
                    if err.status == 401:
                        await asyncio.sleep(FAILED_LOGIN_DELAY_S)
                    raise

            account = await authenticate_bank(request.headers)
            if not account:
                return _json_response(401, {"error": "Přihlášení vypršelo nebo chybí."})

            if op == "session":
                claims = read_claims(cfg["tokenSecret"], bearer_token(request.headers)) or {}
                kept = {} if "uid" not in claims else {"uid": claims["uid"], "ver": claims["ver"]}
                tok = sign_token(cfg["tokenSecret"], claims=kept)
                return _json_response(200, {**tok, "user": account})

            if op == "me":
                data = await _cached_users(cfg)
                return _json_response(200, {"user": account, "ownerPinSet": bool(data["owner"].get("pin"))})

            prefix = _key_prefix(account["id"])
            space = body.get("space")
            if space is not None and space not in ("library", "feed"):
                return _json_response(400, {"error": "Neplatný prostor knihovny."})
            index_key = prefix + ("feed.json" if space == "feed" else INDEX_KEY)

            if op == "index-get":
                idx, etag = await _r2_read_json(cfg, index_key, lambda: {"version": 1, "rev": 0, "folders": [], "items": []})
                return _json_response(200, {"index": idx, "etag": etag})

            if op == "index-put":
                nxt = body.get("index")
                problem = validate_index(nxt, prefix)
                if problem:
                    return _json_response(400, {"error": problem})
                cur_idx, cur_etag = await _r2_read_json(cfg, index_key, lambda: {"version": 1, "rev": 0, "folders": [], "items": []})
                if cur_idx.get("rev") != nxt["rev"] - 1:
                    return _json_response(409, {"error": "Index mezitím změnil jiný klient.", "index": cur_idx})
                conflict, _ = await _r2_write_json(cfg, index_key, nxt, cur_etag)
                if conflict:
                    fresh, _ = await _r2_read_json(cfg, index_key, lambda: {"version": 1, "rev": 0, "folders": [], "items": []})
                    return _json_response(409, {"error": "Index mezitím změnil jiný klient.", "index": fresh})
                return _json_response(200, {"rev": nxt["rev"]})

            if op == "upload-url":
                ct = str(body.get("contentType") or "")
                size = float(body.get("size") or 0)
                ext = IMAGE_TYPES.get(ct)
                if not ext:
                    return _json_response(400, {"error": "Nepodporovaný typ obrázku (JPEG, PNG, WebP, GIF)."})
                if not math.isfinite(size) or size <= 0 or size > MAX_UPLOAD_BYTES:
                    return _json_response(400, {"error": "Obrázek je prázdný nebo větší než 40 MB."})
                oid = str(uuid.uuid4())
                item_key = f"{prefix}items/{oid}.{ext}"
                thumb_key = f"{prefix}thumbs/{oid}.jpg"
                return _json_response(200, {
                    "id": oid,
                    "itemKey": item_key,
                    "thumbKey": thumb_key,
                    "itemUrl": presign_object(method="PUT", account_id=cfg["accountId"], bucket=cfg["bucket"], key=item_key, access_key_id=cfg["accessKeyId"], secret_access_key=cfg["secretAccessKey"], expires=UPLOAD_EXPIRES, content_type=ct),
                    "thumbUrl": presign_object(method="PUT", account_id=cfg["accountId"], bucket=cfg["bucket"], key=thumb_key, access_key_id=cfg["accessKeyId"], secret_access_key=cfg["secretAccessKey"], expires=UPLOAD_EXPIRES, content_type="image/jpeg"),
                    "expires": UPLOAD_EXPIRES,
                })

            if op == "download-urls":
                keys = body.get("keys")
                if not isinstance(keys, list) or not keys or len(keys) > MAX_KEYS_PER_CALL or not all(is_owned_key(k, prefix) for k in keys):
                    return _json_response(400, {"error": "Neplatný seznam klíčů."})
                urls = {
                    k: presign_object(method="GET", account_id=cfg["accountId"], bucket=cfg["bucket"], key=k, access_key_id=cfg["accessKeyId"], secret_access_key=cfg["secretAccessKey"], expires=DOWNLOAD_EXPIRES)
                    for k in keys
                }
                return _json_response(200, {"urls": urls, "expires": DOWNLOAD_EXPIRES})

            if op == "delete-objects":
                keys = body.get("keys")
                if not isinstance(keys, list) or not keys or len(keys) > MAX_KEYS_PER_CALL or not all(is_owned_key(k, prefix) for k in keys):
                    return _json_response(400, {"error": "Neplatný seznam klíčů."})
                deleted = 0
                failed = 0
                async with httpx.AsyncClient(timeout=30.0) as client:
                    for k in keys:
                        url = presign_object(method="DELETE", account_id=cfg["accountId"], bucket=cfg["bucket"], key=k, access_key_id=cfg["accessKeyId"], secret_access_key=cfg["secretAccessKey"], expires=60)
                        resp = await client.delete(url)
                        if resp.is_success or resp.status_code == 404:
                            deleted += 1
                        else:
                            failed += 1
                return _json_response(200, {"deleted": deleted, "failed": failed})

            return _json_response(400, {"error": "Neznámá operace."})
        except UserError as err:
            return _json_response(err.status, {"error": err.message})
        except Exception as err:
            return _json_response(500, {"error": "Databanka selhala.", "detail": str(err)})

    @router.post("/api/provider-generate")
    async def provider_generate(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                body = {}
            action = str(body.get("action") or "")
            api_key = str(body.get("apiKey") or "").strip() or None

            if action == "generateImage":
                if _is_external_model(body.get("preferredModel")):
                    result = await _venice_generate(body)
                else:
                    imgs = [i.get("data") if isinstance(i, dict) else i for i in (body.get("images") or [])]
                    result = await _or_generate_image(
                        str(body.get("prompt") or ""),
                        images=[i for i in imgs if i],
                        model=str(body.get("preferredModel") or "").strip() or DEFAULT_IMAGE_MODEL,
                        aspect_ratio=body.get("aspectRatio"),
                        resolution=body.get("resolution"),
                        api_key=api_key,
                    )
            elif action == "enhancePrompt":
                resp = await _or_generate_text(
                    f"Jsi profesionální prompt engineer. Rozšiř následující prompt pro generování obrázku. Vrať pouze výsledný prompt v češtině.\n\n{body.get('shortPrompt') or body.get('prompt') or ''}",
                    model=str(body.get("textModel") or "").strip() or DEFAULT_TEXT_MODEL,
                    max_tokens=1024,
                    api_key=api_key,
                )
                result = resp["text"]
            elif action == "generate3PromptVariants":
                resp = await _or_generate_text(
                    f"Vytvoř přesně tři malé, ale znatelné varianty promptu pro AI generování obrázků. Vrať pouze JSON pole: [{{\"variant\":\"...\",\"approach\":\"...\",\"prompt\":\"...\"}}].\n\nPrompt: {body.get('prompt') or ''}",
                    model=str(body.get("textModel") or "").strip() or DEFAULT_TEXT_MODEL,
                    temperature=0.7,
                    max_tokens=4096,
                    api_key=api_key,
                )
                parsed = json.loads(_clean_json_text(resp["text"]))
                result = parsed if isinstance(parsed, list) else parsed.get("variants")
                if not isinstance(result, list) or len(result) != 3:
                    raise ProviderError("Model nevrátil tři platné varianty promptu.")
            elif action == "analyzeImageForJson":
                resp = await _or_generate_text(
                    "Analyze this image and return ONLY valid JSON describing subject, environment, lighting, camera, aesthetic, and technical quality.",
                    images=[body.get("imageDataUrl")] if body.get("imageDataUrl") else [],
                    model=str(body.get("visionModel") or "").strip() or DEFAULT_VISION_MODEL,
                    max_tokens=2048,
                    api_key=api_key,
                )
                result = _clean_json_text(resp["text"])
            elif action == "composeCollageConcept":
                imgs = [i.get("data") if isinstance(i, dict) else i for i in (body.get("images") or [])]
                imgs = [i for i in imgs if i]
                prompt = "\n\n".join([
                    f"You are a restrained photo editor. Look at the {len(imgs)} attached images and write ONE precise instruction for fusing them into a single organic picture.",
                    "Decide: (1) which image is the carrier (about 70% of the frame, its medium, grain, colour and light are kept as they are); (2) the single place where the other image(s) enter; (3) what they merge through: a shared tone, a line that continues from one into the other, a similar shape or the direction of light; (4) the kind of blend: a soft semi-transparent overlay or a gradual dissolve at exactly that place.",
                    "Hard rules: add NOTHING that is not visible in the attached images; keep the medium; keep every subject whole and recognisable; one light, one perspective; the rest of the picture stays calm and untouched. Less is more.",
                    "Output ONLY the instruction, in English, 70-120 words, concrete about WHAT is placed WHERE and THROUGH WHAT they merge.",
                ])
                resp = await _or_generate_text(
                    prompt,
                    images=imgs,
                    model=str(body.get("visionModel") or "").strip() or DEFAULT_VISION_MODEL,
                    temperature=0.4,
                    max_tokens=500,
                    api_key=api_key,
                )
                result = resp["text"].strip()
            else:
                raise ProviderError(f"Unsupported OpenRouter action: {action}", status=400)
            return _json_response(200, {"success": True, "result": result})
        except ProviderError as err:
            return _json_response(err.status, {"success": False, "error": err.message, "provider": err.provider, "isByok": err.is_byok, "quota": err.quota})
        except Exception as err:
            return _json_response(500, {"success": False, "error": str(err)})

    @router.post("/api/provider-key-test")
    async def provider_key_test(request: Request):
        try:
            body = await request.json()
            api_key = str((body or {}).get("apiKey") or "").strip() or None
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(f"{OPENROUTER_BASE_URL}/models", headers=_openrouter_headers(api_key))
            if not resp.is_success:
                return _json_response(401, {"success": False, "error": f"OpenRouter HTTP {resp.status_code}"})
            return _json_response(200, {"success": True})
        except Exception as err:
            return _json_response(401, {"success": False, "error": str(err)})

    @router.post("/api/r2-presign")
    async def r2_presign(request: Request):
        try:
            cfg, _ = _bank_config()
            body = await request.json()
            op = str((body or {}).get("op") or "get").lower()
            bucket = str((body or {}).get("bucket") or cfg["bucket"]).strip()
            key = str((body or {}).get("key") or "").lstrip("/")
            expires = min(3600, max(60, int((body or {}).get("expires") or 900)))
            if not key or ".." in key:
                return _json_response(400, {"error": "Neplatný klíč objektu."})
            method = "PUT" if op == "put" else "GET"
            signed_url = presign_object(
                method=method,
                account_id=cfg["accountId"],
                bucket=bucket,
                key=key,
                access_key_id=cfg["accessKeyId"],
                secret_access_key=cfg["secretAccessKey"],
                expires=expires,
            )
            host = f"{cfg['accountId']}.r2.cloudflarestorage.com"
            return _json_response(200, {"signedUrl": signed_url, "objectUrl": f"https://{host}/{bucket}/{key}", "bucket": bucket, "key": key, "expires": expires})
        except Exception as err:
            return _json_response(500, {"error": "r2 presign failed", "detail": str(err)})

    return router
