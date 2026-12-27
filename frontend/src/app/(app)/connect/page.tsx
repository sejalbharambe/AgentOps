"use client";
import * as React from "react";
import Link from "next/link";
import { Check, Copy, KeyRound, Play, ShieldAlert, TriangleAlert } from "lucide-react";
import { api, type Agent, type Project } from "@/lib/api";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Badge, Input, Label, Select } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/shared";

function CodeBlock({ code, title }: { code: string; title?: string }) {
  const [copied, setCopied] = React.useState(false);
  const copy = async () => { await navigator.clipboard.writeText(code); setCopied(true); setTimeout(() => setCopied(false), 2000); };
  return (
    <div className="overflow-hidden rounded-xl border border-zinc-200 bg-zinc-950 dark:border-zinc-800">
      <div className="flex items-center justify-between border-b border-zinc-800 px-4 py-2">
        <span className="text-xs text-zinc-400">{title || "code"}</span>
        <button onClick={copy} className="inline-flex items-center gap-1 text-xs text-zinc-300 hover:text-white">{copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}{copied ? "Copied" : "Copy"}</button>
      </div>
      <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-zinc-200"><code>{code}</code></pre>
    </div>
  );
}

function Step({ n, title, done, children }: { n: number; title: string; done?: boolean; children: React.ReactNode }) {
  return (
    <Card><CardContent className="py-6">
      <div className="flex items-center gap-3">
        <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold ${done ? "bg-emerald-600 text-white" : "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"}`}>{done ? <Check className="h-4 w-4" /> : n}</span>
        <h3 className="font-semibold">{title}</h3>
      </div>
      <div className="mt-4 pl-11">{children}</div>
    </CardContent></Card>
  );
}

export default function ConnectPage() {
  const [projects, setProjects] = React.useState<Project[]>([]);
  const [agents, setAgents] = React.useState<Agent[]>([]);
  const [projectId, setProjectId] = React.useState("");
  const [newProject, setNewProject] = React.useState("");
  const [agentName, setAgentName] = React.useState("");
  const [framework, setFramework] = React.useState("custom");
  const [agentId, setAgentId] = React.useState("");
  const [plainKey, setPlainKey] = React.useState<string | null>(null);
  const [keySaved, setKeySaved] = React.useState(false);
  const [tab, setTab] = React.useState<"python" | "javascript" | "http" | "opentelemetry">("python");
  const [testResult, setTestResult] = React.useState<string | null>(null);
  const [testBusy, setTestBusy] = React.useState(false);
  const [error, setError] = React.useState<string | null>(null);
  const [busy, setBusy] = React.useState(false);

  const endpoint = typeof window !== "undefined" ? window.location.origin : "";
  const loadProjects = React.useCallback(async () => {
    const ps = await api<Project[]>("/api/v1/projects");
    setProjects(ps);
    if (ps[0] && !projectId) setProjectId(ps[0].id);
    return ps;
  }, [projectId]);
  React.useEffect(() => { loadProjects().catch(() => {}); }, [loadProjects]);
  React.useEffect(() => {
    if (!projectId) { setAgents([]); return; }
    api<Agent[]>(`/api/v1/agents?project_id=${projectId}`).then(setAgents).catch(() => {});
  }, [projectId]);

  const createProject = async () => {
    setBusy(true); setError(null);
    try {
      const p = await api<Project>("/api/v1/projects", { method: "POST", body: JSON.stringify({ name: newProject }) });
      setProjects((prev) => [...prev, p]); setProjectId(p.id); setNewProject("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not create project."); } finally { setBusy(false); }
  };

  const createAgent = async () => {
    setBusy(true); setError(null);
    try {
      const a = await api<Agent>("/api/v1/agents", { method: "POST", body: JSON.stringify({ project_id: projectId, name: agentName, framework }) });
      setAgents((prev) => [...prev, a]); setAgentId(a.id); setAgentName("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not register agent."); } finally { setBusy(false); }
  };

  const generateKey = async () => {
    setBusy(true); setError(null);
    try {
      const r = await api<{ api_key: string }>(`/api/v1/projects/${projectId}/api-keys`, { method: "POST", body: JSON.stringify({ name: "SDK key" }) });
      setPlainKey(r.api_key); setKeySaved(false);
    } catch (e) { setError(e instanceof Error ? e.message : "Could not generate key."); } finally { setBusy(false); }
  };

  const sendTest = async () => {
    setTestBusy(true); setTestResult(null); setError(null);
    try {
      const r = await api<{ id: string }>(`/api/v1/projects/${projectId}/test-event`, { method: "POST", body: JSON.stringify({ agent_id: agentId || undefined, integration: tab }) });
      setTestResult(r.id);
    } catch (e) { setError(e instanceof Error ? e.message : "Test event failed."); } finally { setTestBusy(false); }
  };

  const selectedAgent = agents.find((a) => a.id === agentId);
  const sdkCode = `pip install agentops-sdk   # or: pip install -e ./sdk

from agentops_sdk import AgentOps

client = AgentOps(
    api_key="${plainKey || "YOUR_AGENTOPS_API_KEY"}",
    endpoint="${endpoint || "https://your-agentops-api"}",
    redact=True,   # optional: scrub emails/secrets from recorded inputs & outputs
)

with client.trace(
    agent_name="${selectedAgent?.name || "Customer Support Agent"}",
    input="Where is my order?",
) as execution:
    # Optional nested spans -> waterfall trace explorer
    with execution.span("Generate reply", span_type="llm") as llm:
        result = run_my_existing_agent("Where is my order?")  # <-- your code
        llm.set_model_usage(model="gpt-4o-mini", prompt_tokens=42, completion_tokens=18)
        llm.set_output(result)

    execution.set_output(result)`;
  const httpCode = `# 1) Create a running execution
curl -X POST "${endpoint}/api/v1/ingest/executions" \\
  -H "X-API-Key: ${plainKey || "YOUR_AGENTOPS_API_KEY"}" \\
  -H "Content-Type: application/json" \\
  -d '{"agent_name": "${selectedAgent?.name || "Customer Support Agent"}",
       "status": "running", "input": "Where is my order?"}'
# -> {"execution_id": "...", ...}

# 2) Record an event (LLM call, tool call, ...)
curl -X POST "${endpoint}/api/v1/ingest/executions/<EXECUTION_ID>/events" \\
  -H "X-API-Key: ${plainKey || "YOUR_AGENTOPS_API_KEY"}" \\
  -H "Content-Type: application/json" \\
  -d '{"event_type": "llm_call", "name": "LLM call — gpt-4o-mini",
       "input": "Where is my order?", "output": "Arrives tomorrow.",
       "duration_ms": 900, "status": "success"}'

# 3) Complete the execution (server estimates cost from model + tokens)
curl -X POST "${endpoint}/api/v1/ingest/executions/<EXECUTION_ID>/complete" \\
  -H "X-API-Key: ${plainKey || "YOUR_AGENTOPS_API_KEY"}" \\
  -H "Content-Type: application/json" \\
  -d '{"status": "success", "output": "Your order will arrive tomorrow.",
       "model": "gpt-4o-mini", "prompt_tokens": 42, "completion_tokens": 18}'`;

  const jsCode = `# Install: npm install agentops-sdk   (Node >= 18; TypeScript types included)
# Environment: AGENTOPS_API_KEY=ao_live_...  AGENTOPS_ENDPOINT=${endpoint || "https://your-agentops-api"}

import { AgentOps } from "agentops-sdk";

const client = new AgentOps({
  apiKey: process.env.AGENTOPS_API_KEY!,
  endpoint: process.env.AGENTOPS_ENDPOINT,
  redact: true, // optional best-effort scrubbing of secrets/PII
});

const answer = await client.trace(
  { agentName: "${selectedAgent?.name || "Customer Support Agent"}", framework: "node", input: "Where is my order?" },
  async (trace) => {
    const result = await trace.span("track_order", { spanType: "tool" }, async (span) => {
      const r = await trackOrder("A-1024");       // <-- your existing tool
      span.setOutput(r);
      return r;
    });
    await trace.span("Generate reply", async (span) => {
      const text = await runMyExistingAgent(result); // <-- your existing LLM/agent code
      span.setModelUsage({ model: "gpt-4o-mini", promptTokens: 42, completionTokens: 18 });
      span.setOutput(text);
      return text;
    });
    return result;
  },
);`;
  const otelCode = `# Point any OpenTelemetry exporter (OTLP/JSON) at AgentOps:
#   POST ${endpoint || "https://your-agentops-api"}/api/v1/ingest/otlp/traces
#   Header: X-API-Key: ao_live_...
#
# Resource attributes that matter:
#   service.name          -> agent name (auto-registered in this project)
#   agentops.agent_id     -> existing agent UUID in this project (wins over service.name)
#   agentops.framework    -> framework label (default "opentelemetry")
#
# Span mapping: traceId/spanId/parentSpanId -> trace + nested spans,
# status.code 2 -> failed, "exception" events -> error message,
# attributes model / gen_ai.usage.*_tokens -> model usage,
# kind CLIENT/SERVER -> http spans, gen_ai.* attributes -> llm spans.
#
# Or send a payload directly (see examples/otel_example.py in the repo):
curl -X POST "${endpoint || "https://your-agentops-api"}/api/v1/ingest/otlp/traces" \\
  -H "X-API-Key: ${plainKey || "YOUR_AGENTOPS_API_KEY"}" \\
  -H "Content-Type: application/json" \\
  -d '{"resourceSpans":[{"resource":{"attributes":[{"key":"service.name","value":{"stringValue":"OTEL Agent"}}]},"scopeSpans":[{"scope":{"name":"my-agent"},"spans":[{"traceId":"0af7651916cd43dd8448eb211c80319c","spanId":"b9c7c989b915b9a1","name":"Support request","kind":1,"startTimeUnixNano":"1760000000000000000","endTimeUnixNano":"1760000001200000000","attributes":[],"status":{"code":1}}]}]}]}'`;

  return (
    <>
      <PageHeader title="Connect an agent" description="Four steps: project → agent → API key → run your agent. AgentOps observes your agent wherever it runs." />
      {error && <div className="mb-4 rounded-xl bg-red-50 px-4 py-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-300">{error}</div>}

      <div className="space-y-4">
        <Step n={1} title="Choose or create a project" done={!!projectId}>
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-64"><Label>Project</Label><Select value={projectId} onChange={(e) => setProjectId(e.target.value)}><option value="">Select a project…</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></div>
            <div className="w-64"><Label>New project name</Label><Input value={newProject} onChange={(e) => setNewProject(e.target.value)} placeholder="e.g. Support" /></div>
            <Button variant="outline" onClick={createProject} disabled={busy || !newProject.trim()}>Create project</Button>
          </div>
        </Step>

        <Step n={2} title="Register your agent" done={agents.length > 0}>
          {agents.length > 0 && (
            <div className="mb-4 w-72"><Label>Existing agent</Label><Select value={agentId} onChange={(e) => setAgentId(e.target.value)}><option value="">Select an agent…</option>{agents.map((a) => <option key={a.id} value={a.id}>{a.name} · {a.framework}</option>)}</Select></div>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <div className="w-64"><Label>Agent name</Label><Input value={agentName} onChange={(e) => setAgentName(e.target.value)} placeholder="Customer Support Agent" /></div>
            <div className="w-48"><Label>Framework</Label><Input value={framework} onChange={(e) => setFramework(e.target.value)} placeholder="custom" /></div>
            <Button variant="outline" onClick={createAgent} disabled={busy || !projectId || !agentName.trim()}>Register agent</Button>
          </div>
          <p className="mt-2 text-xs text-zinc-500">Tip: if you trace with an agent name that isn’t registered, AgentOps creates it automatically on first ingestion.</p>
        </Step>

        <Step n={3} title="Generate your ingestion API key" done={!!plainKey || keySaved}>
          <div className="flex flex-wrap items-center gap-3">
            <Button onClick={generateKey} disabled={busy || !projectId}><KeyRound className="h-4 w-4" /> Generate API key</Button>
            <span className="text-xs text-zinc-500">Keys are hashed at rest and shown only once. Manage or revoke them anytime in Settings.</span>
          </div>
          {plainKey && (
            <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4 dark:border-amber-900 dark:bg-amber-950/40">
              <p className="flex items-center gap-2 text-sm font-medium text-amber-800 dark:text-amber-200"><TriangleAlert className="h-4 w-4" /> Copy this key now — it will not be shown again.</p>
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <code className="break-all rounded-lg bg-white px-3 py-2 font-mono text-sm dark:bg-zinc-900">{plainKey}</code>
                <Button size="sm" variant="outline" onClick={async () => { await navigator.clipboard.writeText(plainKey); }}><Copy className="h-3.5 w-3.5" /> Copy</Button>
              </div>
              <label className="mt-3 flex items-center gap-2 text-sm text-amber-800 dark:text-amber-200">
                <input type="checkbox" checked={keySaved} onChange={(e) => setKeySaved(e.target.checked)} /> I’ve stored this key in a secrets manager (never commit it to git).
              </label>
            </div>
          )}
          <div className="mt-4 flex items-start gap-2 rounded-lg bg-zinc-50 px-3 py-2 text-xs leading-relaxed text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-300">
            <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" />
            <span><strong>Privacy:</strong> inputs and outputs you send to AgentOps may contain sensitive data. Avoid sending secrets or personal data, or enable redaction (<code>redact=True</code> in the SDK) and review your data-handling policy.</span>
          </div>
        </Step>

        <Step n={4} title="Wire up your agent" done={!!testResult}>
          <div className="mb-3 flex flex-wrap gap-1">
            {([
              ["python", "Python SDK"],
              ["javascript", "JavaScript / TypeScript SDK"],
              ["http", "HTTP API"],
              ["opentelemetry", "OpenTelemetry"],
            ] as const).map(([t, label]) => (
              <button key={t} onClick={() => { setTab(t); setTestResult(null); }} className={`rounded-lg px-3 py-1.5 text-sm font-medium ${tab === t ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-900" : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-800"}`}>{label}</button>
            ))}
          </div>
          {tab === "python" && <CodeBlock title="Python — pip install agentops-sdk" code={sdkCode} />}
          {tab === "javascript" && <CodeBlock title="JavaScript / TypeScript — npm install agentops-sdk" code={jsCode} />}
          {tab === "http" && <CodeBlock title="HTTP API — curl" code={httpCode} />}
          {tab === "opentelemetry" && <CodeBlock title="OpenTelemetry — OTLP/JSON endpoint" code={otelCode} />}
          <div className="mt-3 rounded-lg bg-zinc-50 px-3 py-2 text-xs leading-relaxed text-zinc-600 dark:bg-zinc-800/60 dark:text-zinc-300">
            <strong>Environment:</strong> <code>AGENTOPS_API_KEY</code> (your key above — server-side only, never browser code) and <code>AGENTOPS_ENDPOINT</code> = <code>{endpoint || "https://your-agentops-api"}</code>.{" "}
            {tab === "python" && <>The Python SDK records start/finish automatically, captures exceptions as failed executions, and never crashes your agent on telemetry errors (unless <code>strict=True</code>). Nested spans via <code>trace.span(name, span_type=…)</code>.</>}
            {tab === "javascript" && <>The JS/TS SDK mirrors the Python one: callback or manual traces, nested <code>trace.span(...)</code>, <code>setModelUsage</code>, retries with timeouts, offline buffering + <code>client.flush()</code>, optional <code>redact: true</code>. Telemetry failures never crash your agent unless <code>strict: true</code>.</>}
            {tab === "http" && <>Create a trace, add spans, then complete it. <code>client_trace_id</code>/<code>client_span_id</code> make retries safe — duplicates are deduplicated, never double-recorded. Full guide: <code>docs/INTEGRATIONS.md</code>.</>}
            {tab === "opentelemetry" && <>Supported subset: OTLP/JSON traces with hex trace/span IDs, parent links, nanosecond timestamps, status codes, exception events, and the attribute mapping shown above. Metrics/logs and sampling are not ingested — see the integration guide for the exact supported list.</>}
          </div>
          <div className="mt-5 border-t border-zinc-100 pt-4 dark:border-zinc-800">
            <h4 className="text-sm font-semibold">Verify the connection</h4>
            <p className="mt-1 text-sm text-zinc-500">Send a clearly-labelled test execution to this project’s dashboard to confirm end-to-end recording, then run your real agent above.</p>
            <div className="mt-3 flex flex-wrap items-center gap-3">
              <Button variant="outline" onClick={sendTest} disabled={testBusy || !projectId || agents.length === 0}><Play className="h-4 w-4" /> {testBusy ? "Sending…" : "Send test event"}</Button>
              {testResult && <span className="inline-flex items-center gap-2 text-sm text-emerald-700 dark:text-emerald-300"><Check className="h-4 w-4" /> Test execution recorded. <Link href={`/executions/${testResult}`} className="font-medium underline underline-offset-2">View it</Link> or see it in <Link href="/dashboard" className="font-medium underline underline-offset-2">Overview</Link>.</span>}
            </div>
            <p className="mt-2 text-xs text-zinc-500">Test events are labelled <Badge tone="amber">dashboard_test</Badge> and are not presented as real AI responses.</p>
          </div>
        </Step>
      </div>
    </>
  );
}
