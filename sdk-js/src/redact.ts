// Best-effort sensitive-data redaction, mirroring the Python SDK patterns.
// Automated redaction is incomplete by nature: it cannot reliably detect
// free-text secrets, encoded data, or context-dependent sensitivity. Do not
// send data you must not store.

const PATTERNS: Array<[RegExp, string]> = [
  [/[\w.+-]+@[\w-]+\.[\w.]+/g, "[redacted-email]"],
  [/\b(?:\d[ -]?){13,19}\b/g, "[redacted-card]"],
  [/ao_live_[A-Za-z0-9_-]+/g, "[redacted-api-key]"],
  [/\bAKIA[0-9A-Z]{16}\b/g, "[redacted-aws-key]"],
  [/\bsk-[A-Za-z0-9_-]{16,}\b/g, "[redacted-secret]"],
  [/\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b/g, "[redacted-jwt]"],
  [/bearer\s+[A-Za-z0-9._-]+/gi, "Bearer [redacted]"],
  [/\b(password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\s*[:=]\s*\S+/gi, "$1=[redacted]"],
];

export function redactText(text: string): string {
  let out = text;
  for (const [re, replacement] of PATTERNS) out = out.replace(re, replacement);
  return out;
}

/** Recursively redact strings inside plain JSON-like values. */
export function redactValue<T>(value: T): T {
  if (typeof value === "string") return redactText(value) as T;
  if (Array.isArray(value)) return value.map((v) => redactValue(v)) as T;
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value as Record<string, unknown>)) out[k] = redactValue(v);
    return out as T;
  }
  return value;
}

export function toText(value: unknown): string | undefined {
  if (value === undefined || value === null) return undefined;
  if (typeof value === "string") return value;
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}
