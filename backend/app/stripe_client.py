"""Minimal Stripe API client (stdlib only) + webhook signature verification.

Deliberately tiny: only the calls AgentOps needs (Checkout Sessions and
Billing Portal sessions) plus the subscription webhook sync in main.py.
The transport is injectable so tests never touch the network.

Billing is UNCONFIGURED unless STRIPE_SECRET_KEY is set in the environment;
callers must surface that honestly (503 + disabled UI) rather than faking a
checkout. A checkout redirect is never proof of payment — only verified
webhooks change subscription state.
"""
import hashlib
import hmac
import json
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://api.stripe.com"


class StripeError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def _flatten(prefix, value, out):
    if isinstance(value, dict):
        for k, v in value.items():
            _flatten(f"{prefix}[{k}]" if prefix else str(k), v, out)
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            _flatten(f"{prefix}[{i}]", v, out)
    elif value is not None:
        out.append((prefix, value))


def _form_encode(params: dict) -> str:
    pairs = []
    _flatten("", params, pairs)
    return urllib.parse.urlencode(pairs)


def verify_webhook_signature(payload: bytes, sig_header: str, secret: str, tolerance: int = 300, now: int = None) -> bool:
    """Stripe-compatible verification: HMAC-SHA256 over '<ts>.<payload>'."""
    if not sig_header or not secret:
        return False
    timestamp = None
    signatures = []
    for part in sig_header.split(","):
        part = part.strip()
        if part.startswith("t="):
            try:
                timestamp = int(part[2:])
            except ValueError:
                return False
        elif part.startswith("v1="):
            signatures.append(part[3:])
    if timestamp is None or not signatures:
        return False
    now = int(time.time()) if now is None else int(now)
    if abs(now - timestamp) > tolerance:
        return False
    try:
        body = payload.decode("utf-8")
    except UnicodeDecodeError:
        return False
    expected = hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(expected, sig) for sig in signatures)


class StripeClient:
    def __init__(self, secret_key: str, transport=None, timeout: float = 15.0):
        if not secret_key:
            raise StripeError("Stripe secret key is not configured.")
        self._secret = secret_key
        self._transport = transport or self._urllib_transport
        self._timeout = timeout

    def _urllib_transport(self, method, url, headers, body):
        req = urllib.request.Request(url, method=method, data=body.encode() if body else None, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}

    def _request(self, method, path, params=None):
        body = _form_encode(params or {})
        headers = {
            "Authorization": f"Bearer {self._secret}",
            "Content-Type": "application/x-www-form-urlencoded",
        }
        status, data = self._transport(method, f"{API_BASE}{path}", headers, body)
        if status >= 400:
            detail = ""
            if isinstance(data, dict):
                err = (data.get("error") or {})
                detail = err.get("message", "") if isinstance(err, dict) else str(err)
            raise StripeError(f"Stripe {method} {path} failed ({status}){': ' + detail if detail else ''}", status=status)
        return data

    def create_checkout_session(self, *, price_id, success_url, cancel_url, organization_id, customer_id=None):
        params = {
            "mode": "subscription",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "line_items": [{"price": price_id, "quantity": 1}],
            "metadata": {"organization_id": organization_id},
            "subscription_data": {"metadata": {"organization_id": organization_id}},
        }
        if customer_id:
            params["customer"] = customer_id
        else:
            params["customer_creation"] = "always"
        return self._request("POST", "/v1/checkout/sessions", params)

    def create_billing_portal_session(self, *, customer_id, return_url):
        return self._request("POST", "/v1/billing_portal/sessions", {
            "customer": customer_id,
            "return_url": return_url,
        })
