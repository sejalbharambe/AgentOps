"""Authentication primitives.

Two token types are accepted by protected endpoints, checked in this order:

1. Supabase Auth JWTs (production). Verified against the project JWKS
   (RS256/ES256 asymmetric keys, fetched from
   ``{SUPABASE_URL}/.well-known/jwks.json`` and cached) or, for legacy
   projects, HS256 with SUPABASE_JWT_SECRET. Issuer
   (``{SUPABASE_URL}/auth/v1``), audience (``authenticated``) and expiry are
   always validated when Supabase is configured.
2. Local evaluation tokens (HS256, AUTH_SECRET) — only accepted when
   ALLOW_LOCAL_AUTH is enabled (default on in development, OFF in
   production unless explicitly opted in; see config.py).

Ingestion API keys (ao_live_...) are a *different* credential: they can only
call /ingest/* endpoints and are rejected here; user JWTs are likewise
rejected by ingestion. Both directions are covered by tests.
"""
import base64, hashlib, hmac, json, secrets, time, urllib.request
from datetime import datetime, timezone, timedelta
from .config import (
    ALLOW_LOCAL_AUTH, AUTH_SECRET, SUPABASE_JWT_SECRET, SUPABASE_URL,
    SUPABASE_JWKS_URL, TOKEN_TTL_HOURS,
)

# --- passwords (pbkdf2, stdlib only) ---
def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 240_000)
    return "pbkdf2_sha256$240000$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()

def verify_password(pw: str, stored: str) -> bool:
    try:
        _, iters, salt_b64, hash_b64 = stored.split("$", 3)
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), base64.b64decode(salt_b64), int(iters))
        return hmac.compare_digest(base64.b64encode(dk).decode(), hash_b64)
    except Exception:
        return False

# --- JWT helpers ---
def _b64u(b: bytes) -> str: return base64.urlsafe_b64encode(b).rstrip(b"=").decode()
def _b64ud(s: str) -> bytes: return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))

def _decode_unverified(token: str):
    parts = token.split(".")
    if len(parts) != 3: return None, None
    try:
        return json.loads(_b64ud(parts[0])), json.loads(_b64ud(parts[1]))
    except Exception:
        return None, None

def _claims_ok(payload: dict, *, require_exp: bool = True) -> bool:
    exp = payload.get("exp")
    if require_exp and (not isinstance(exp, (int, float)) or exp < time.time()):
        return False
    if not payload.get("sub"):
        return False
    return True

def _supabase_claims_ok(payload: dict) -> bool:
    if not _claims_ok(payload): return False
    if SUPABASE_URL:
        if payload.get("iss") != f"{SUPABASE_URL}/auth/v1": return False
        aud = payload.get("aud")
        if aud != "authenticated" and not (isinstance(aud, list) and "authenticated" in aud): return False
    return True

def _sign_hs256(payload: dict, secret: str) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    msg = _b64u(json.dumps(header, separators=(",", ":")).encode()) + "." + _b64u(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()
    return msg + "." + _b64u(sig)

def _verify_hs256(token: str, secret: str):
    try:
        head, body, sig = token.split(".")
        expected = _b64u(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, sig): return None
        payload = json.loads(_b64ud(body))
        return payload if _claims_ok(payload) else None
    except Exception:
        return None

def create_user_token(user_id: str, email: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=TOKEN_TTL_HOURS)
    return _sign_hs256({"sub": user_id, "email": email, "exp": int(exp.timestamp())}, AUTH_SECRET)

# --- Supabase JWKS verification (RS256 / ES256) ---
_jwks_cache: dict = {"keys": {}, "fetched_at": 0.0}
_JWKS_TTL = 600

def _fetch_jwks() -> dict:
    now = time.time()
    if _jwks_cache["keys"] and now - _jwks_cache["fetched_at"] < _JWKS_TTL:
        return _jwks_cache["keys"]
    with urllib.request.urlopen(SUPABASE_JWKS_URL, timeout=5) as resp:  # noqa: S310 (configured Supabase URL)
        doc = json.loads(resp.read().decode())
    keys = {k.get("kid"): k for k in doc.get("keys", []) if k.get("kid")}
    _jwks_cache.update(keys=keys, fetched_at=now)
    return keys

def _jwk_to_public_key(jwk: dict):
    from cryptography.hazmat.primitives.asymmetric import rsa, ec
    from cryptography.hazmat.backends import default_backend
    def num(v): return int.from_bytes(_b64ud(v), "big")
    if jwk.get("kty") == "RSA":
        return rsa.RSAPublicNumbers(num(jwk["e"]), num(jwk["n"])).public_key(default_backend())
    if jwk.get("kty") == "EC":
        curve = {"P-256": ec.SECP256R1, "P-384": ec.SECP384R1, "P-521": ec.SECP521R1}[jwk["crv"]]
        return ec.EllipticCurvePublicNumbers(num(jwk["x"]), num(jwk["y"]), curve()).public_key(default_backend())
    raise ValueError(f"unsupported JWK kty: {jwk.get('kty')}")

def _verify_jwks(token: str):
    """Verify a Supabase JWT against the project JWKS. Returns payload or None (fail closed)."""
    header, payload = _decode_unverified(token)
    if not header or not payload: return None
    alg = header.get("alg")
    if alg not in ("RS256", "ES256", "ES384"): return None
    try:
        keys = _fetch_jwks()
        jwk = keys.get(header.get("kid"))
        if not jwk and len(keys) == 1 and not header.get("kid"):
            jwk = next(iter(keys.values()))
        if not jwk: return None
        public_key = _jwk_to_public_key(jwk)
        head, body, _sig = token.split(".")
        from cryptography.hazmat.primitives.asymmetric import padding, ec, utils
        from cryptography.hazmat.primitives import hashes
        from cryptography.exceptions import InvalidSignature
        signing_input = f"{head}.{body}".encode()
        signature = _b64ud(_sig)
        hash_alg = hashes.SHA384() if alg == "ES384" else hashes.SHA256()
        if jwk.get("kty") == "EC":
            # JWS ES256 signatures are raw R||S; cryptography wants DER.
            size = (public_key.curve.key_size + 7) // 8
            r = int.from_bytes(signature[:size], "big"); s = int.from_bytes(signature[size:], "big")
            der = utils.encode_dss_signature(r, s)
            public_key.verify(der, signing_input, ec.ECDSA(hash_alg))
        else:
            public_key.verify(signature, signing_input, padding.PKCS1v15(), hash_alg)
    except Exception:
        return None
    return payload if _supabase_claims_ok(payload) else None

def verify_user_token(token: str):
    """Verify a dashboard user JWT. Supabase first (when configured), then local (when allowed)."""
    if not token or token.startswith("ao_live_"):
        return None  # ingestion keys can never authenticate dashboard users
    header, _ = _decode_unverified(token)
    if not header: return None
    if SUPABASE_JWKS_URL and header.get("alg") in ("RS256", "ES256", "ES384"):
        p = _verify_jwks(token)
        if p: return p
    if SUPABASE_JWT_SECRET and header.get("alg") == "HS256":
        p = _verify_hs256(token, SUPABASE_JWT_SECRET)
        if p and _supabase_claims_ok(p): return p
    if ALLOW_LOCAL_AUTH and header.get("alg") == "HS256":
        return _verify_hs256(token, AUTH_SECRET)
    return None

# --- ingestion API keys: plaintext shown once, only sha256 hash stored ---
def generate_api_key() -> tuple[str, str, str]:
    plain = "ao_live_" + secrets.token_urlsafe(32)
    key_hash = hashlib.sha256(plain.encode()).hexdigest()
    return plain, key_hash, plain[:14]

def hash_api_key(plain: str) -> str:
    return hashlib.sha256(plain.encode()).hexdigest()

def api_key_matches(plain: str, stored_hash: str) -> bool:
    """Constant-time comparison for defence in depth (lookup is by indexed hash)."""
    return hmac.compare_digest(hash_api_key(plain), stored_hash or "")
