"""Optional LLM explanation layer (Phase 5 §8).

Deterministic findings never depend on this module. When AI_PROVIDER is
unset (default), ai_configured() is False and the explain endpoint returns
503 — core anomaly/insight functionality is unaffected.

When configured (OpenAI-compatible chat completions):
- Only numeric/categorical evidence summaries are sent. Raw telemetry
  inputs/outputs/error text are never included (payload builder whitelists
  finding fields and drops long strings).
- Remaining strings are redacted (emails, API-key-shaped tokens, bearer
  tokens, long hex/base64 blobs) before leaving the instance.
- Provider outages/timeouts surface as AIUnavailable; callers degrade to
  the deterministic explanation.
- The AI response is returned to the caller for display, clearly labelled.
  It is never persisted as, and can never modify, telemetry or findings.
"""
import json
import re
import urllib.error
import urllib.request

from .config import AI_API_KEY, AI_BASE_URL, AI_MODEL, ai_configured

__all__ = ["ai_configured", "AIUnavailable", "redact_text", "build_explanation_payload", "explain_finding"]

SECRET_PATTERNS = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[email]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+"), r"\1[redacted]"),
    (re.compile(r"(?i)\b(sk-[A-Za-z0-9_\-]{8,}|ao_(live|test)_[A-Za-z0-9_\-]{4,}|ghp_[A-Za-z0-9]{8,}|xox[baprs]-[A-Za-z0-9\-]{8,})\b"), "[redacted-secret]"),
    (re.compile(r"(?i)(api[_-]?key|password|secret|token)\s*[:=]\s*\S+"), r"\1=[redacted]"),
    (re.compile(r"\b[0-9a-f]{32,}\b"), "[redacted-hex]"),
    (re.compile(r"https?://\S+"), "[url]"),
]


class AIUnavailable(Exception):
    pass


def redact_text(text: str) -> str:
    if text is None:
        return ""
    out = str(text)
    for pattern, repl in SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def _safe_evidence(evidence):
    """Whitelist evidence for external sending: numbers, short strings,
    booleans, and lists thereof. Long free-text (error messages, inputs)
    is dropped outright — the AI does not need it to explain numbers."""
    safe = {}
    if not isinstance(evidence, dict):
        return safe
    for k, v in evidence.items():
        if any(w in k.lower() for w in ("input", "output", "error", "message", "body", "content")):
            continue
        if isinstance(v, bool) or isinstance(v, (int, float)) or v is None:
            safe[k] = v
        elif isinstance(v, str) and len(v) <= 80:
            safe[k] = redact_text(v)
        elif isinstance(v, list) and len(v) <= 20 and all(isinstance(x, (int, float, str)) and len(str(x)) <= 80 for x in v):
            safe[k] = [redact_text(x) if isinstance(x, str) else x for x in v]
    return safe


def build_explanation_payload(*, title, summary, severity, kind, category, evidence, agent_name=None):
    return {
        "agent_name": redact_text(agent_name)[:80] if agent_name else None,
        "finding_title": redact_text(title)[:200],
        "category": category,
        "kind": kind,  # measured | estimate — must be preserved in the explanation
        "severity": severity,
        "deterministic_summary": redact_text(summary)[:1000],
        "evidence_numbers": _safe_evidence(evidence or {}),
    }


def explain_finding(payload: dict, timeout: float = 20.0, transport=None) -> str:
    """Ask the configured provider to explain the finding in plain English.
    Returns the explanation text; raises AIUnavailable on any failure."""
    if not ai_configured():
        raise AIUnavailable("AI provider is not configured on this instance.")
    system = (
        "You explain software telemetry findings to developers. You are given a deterministic "
        "finding and its measured evidence numbers. Explain in 2-4 sentences what changed, why it "
        "matters, and what to check first. Never invent numbers that are not in the evidence. "
        "If kind is 'estimate', say the figures are estimates. Do not claim causes you cannot support."
    )
    user = "Finding (JSON):\n" + json.dumps(payload, indent=2)
    body = json.dumps({
        "model": AI_MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0.2,
        "max_tokens": 400,
    }).encode()
    url = f"{AI_BASE_URL}/chat/completions"
    headers = {"Authorization": f"Bearer {AI_API_KEY}", "Content-Type": "application/json"}
    try:
        if transport is not None:
            status, data = transport("POST", url, headers, body.decode())
        else:
            req = urllib.request.Request(url, method="POST", data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                status, data = r.status, json.loads(r.read() or b"{}")
    except AIUnavailable:
        raise
    except Exception as e:
        raise AIUnavailable(f"AI provider request failed ({type(e).__name__}).") from e
    if status >= 400 or not isinstance(data, dict):
        raise AIUnavailable(f"AI provider returned HTTP {status}.")
    try:
        text = data["choices"][0]["message"]["content"].strip()
    except (KeyError, IndexError, TypeError, AttributeError):
        raise AIUnavailable("AI provider returned an unexpected response shape.")
    if not text:
        raise AIUnavailable("AI provider returned an empty explanation.")
    return text
