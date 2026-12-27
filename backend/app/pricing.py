"""Model pricing in USD per 1M tokens. Estimates only — overridable via PRICING_JSON env."""
import json, os

DEFAULT_PRICING = {
    # model prefix: (prompt_usd_per_1m, completion_usd_per_1m)
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gpt-3.5-turbo": (0.50, 1.50),
    "claude-3-5-sonnet": (3.00, 15.00),
    "claude-sonnet-4": (3.00, 15.00),
    "claude-3-haiku": (0.25, 1.25),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
}
try:
    _path = os.path.join(os.path.dirname(__file__), "pricing.json")
    if os.path.exists(_path):
        with open(_path) as f:
            for k, v in json.load(f).items():
                DEFAULT_PRICING[k.lower()] = (float(v[0]), float(v[1]))
except Exception:
    pass
try:
    _override = json.loads(os.getenv("PRICING_JSON", "{}"))
    for k, v in _override.items():
        DEFAULT_PRICING[k.lower()] = (float(v[0]), float(v[1]))
except Exception:
    pass

def estimate_cost(model, prompt_tokens, completion_tokens):
    """Return estimated USD cost, or None if pricing/tokens unavailable (never fabricate)."""
    if not model or prompt_tokens is None or completion_tokens is None:
        return None
    m = model.lower()
    for prefix, (pin, pout) in DEFAULT_PRICING.items():
        if m.startswith(prefix) or prefix in m:
            return (prompt_tokens / 1_000_000) * pin + (completion_tokens / 1_000_000) * pout
    return None

def known_models():
    return {k: {"prompt_per_1m_usd": v[0], "completion_per_1m_usd": v[1]} for k, v in DEFAULT_PRICING.items()}
