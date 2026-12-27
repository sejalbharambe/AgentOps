"use client";
import Link from "next/link";
import { ArrowRight, Bot, Coins, FileSearch, Gauge, GitBranch, KeyRound, Plug, Search, Timer, TriangleAlert } from "lucide-react";
import { Logo } from "@/components/logo";
import { ThemeToggle } from "@/components/theme";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/lib/auth";
import { useRouter } from "next/navigation";
import { CreativeButton } from "@/components/marketing/CreativeButton";
import Magnetic from "@/components/marketing/Magnetic";
import ScrollOpacityText from "@/components/marketing/ScrollOpacityText";
import RevealWords from "@/components/marketing/RevealWords";
import ParallaxPreview from "@/components/marketing/ParallaxPreview";
import SideMenu from "@/components/marketing/SideMenu";
import StickyFooter from "@/components/marketing/StickyFooter";

const previewRows = [
  { agent: "Customer Support Agent", input: "Where is my order?", status: "Success", dur: "1.84 s", tokens: "60", cost: "$0.000017" },
  { agent: "Research Agent", input: "Summarise these papers", status: "Success", dur: "4.21 s", tokens: "1,284", cost: "$0.001912" },
  { agent: "Support Agent", input: "Reset my password", status: "Failed", dur: "0.92 s", tokens: "—", cost: "Unavailable" },
];

export default function LandingPage() {
  const { user } = useAuth();
  const router = useRouter();
  const goStart = () => router.push(user ? "/dashboard" : "/signup");
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-40 border-b border-zinc-200/70 bg-white/80 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/80">
        <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
          <Logo />
          <nav className="hidden items-center gap-8 text-sm text-zinc-600 dark:text-zinc-300 lg:flex">
            <a href="#features" className="hover:text-zinc-900 dark:hover:text-white">Features</a>
            <a href="#how" className="hover:text-zinc-900 dark:hover:text-white">How it works</a>
            <a href="#integrations" className="hover:text-zinc-900 dark:hover:text-white">Integrations</a>
            <a href="#pricing" className="hover:text-zinc-900 dark:hover:text-white">Pricing</a>
            <a href="#faq" className="hover:text-zinc-900 dark:hover:text-white">FAQ</a>
          </nav>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            <SideMenu />
            {user ? <Link href="/dashboard"><Button>Open dashboard</Button></Link> : <>
              <span className="hidden sm:inline-flex"><Link href="/login"><Button variant="ghost">Log in</Button></Link></span>
              <Link href="/signup"><Button>Get started</Button></Link>
            </>}
          </div>
        </div>
      </header>

      <main>
        <section className="mx-auto max-w-6xl px-4 pt-20 pb-16 text-center sm:px-6 sm:pt-28">
          <h1 className="mx-auto max-w-3xl text-4xl font-semibold tracking-tight text-balance sm:text-6xl">Monitor every move your AI agents make.</h1>
          <p className="mx-auto mt-6 max-w-2xl text-base text-zinc-600 sm:text-lg dark:text-zinc-400">
            AgentOps is observability for AI agents you build anywhere. Connect your agent with our SDK or HTTP API and see every execution — inputs, outputs, tool calls, duration, tokens, cost and errors — in one place.
          </p>
          <div className="mt-8 flex flex-wrap justify-center gap-3">
            <Magnetic><CreativeButton variant="fill" size="lg" colors={{ background: "#18181b", text: "#ffffff", border: "#18181b", fill: "#059669", fillText: "#ffffff" }} onClick={goStart}>Get started <ArrowRight className="ml-2 h-4 w-4" /></CreativeButton></Magnetic>
            <CreativeButton variant="roll" size="lg" colors={{ background: "#ffffff", text: "#18181b", border: "#d4d4d8", fill: "#18181b", fillText: "#ffffff" }} onClick={() => document.getElementById("how")?.scrollIntoView({ behavior: "smooth" })}>See how it works</CreativeButton>
          </div>
          <p className="mt-4 text-xs text-zinc-500">Free to self-host · No credit card · Your agents run where they already run — AgentOps only observes.</p>
        </section>

        {/* Dashboard preview (illustrative) */}
        <section className="mx-auto max-w-6xl px-4 sm:px-6">
          <ParallaxPreview><div className="overflow-hidden rounded-2xl border border-zinc-200 bg-white shadow-xl shadow-zinc-950/5 dark:border-zinc-800 dark:bg-zinc-900">
            <div className="flex items-center gap-2 border-b border-zinc-200 px-5 py-3 dark:border-zinc-800">
              <span className="h-2.5 w-2.5 rounded-full bg-zinc-300" /><span className="h-2.5 w-2.5 rounded-full bg-zinc-300" /><span className="h-2.5 w-2.5 rounded-full bg-zinc-300" />
              <span className="ml-3 text-xs text-zinc-500">AgentOps dashboard — preview</span>
            </div>
            <div className="grid gap-px bg-zinc-100 md:grid-cols-4 dark:bg-zinc-800">
              {[{ l: "Total executions", v: "1,284" }, { l: "Success rate", v: "97.2%" }, { l: "Avg. duration", v: "2.41 s" }, { l: "Est. AI cost (30d)", v: "$4.18" }].map((m) => (
                <div key={m.l} className="bg-white px-5 py-4 dark:bg-zinc-900"><p className="text-xs text-zinc-500">{m.l}</p><p className="mt-1 text-2xl font-semibold">{m.v}</p></div>
              ))}
            </div>
            <div className="divide-y divide-zinc-100 dark:divide-zinc-800">
              {previewRows.map((r) => (
                <div key={r.agent + r.input} className="flex flex-wrap items-center gap-x-6 gap-y-1 px-5 py-3 text-sm">
                  <span className="font-medium">{r.agent}</span><span className="hidden text-zinc-500 sm:inline">“{r.input}”</span>
                  <span className="ml-auto flex items-center gap-4 text-xs text-zinc-500">
                    <span className={r.status === "Failed" ? "font-medium text-red-600" : "font-medium text-emerald-600"}>{r.status}</span>
                    <span>{r.dur}</span><span>{r.tokens} tok</span><span>{r.cost}</span>
                  </span>
                </div>
              ))}
            </div>
          </div>
          </ParallaxPreview>
          <p className="mt-3 text-center text-[11px] text-zinc-400">Illustrative preview. In the product, every number comes from executions your agents actually send.</p>
        </section>

        {/* Scroll-opacity statement (text-opacity-scroll Word mechanism) */}
        <section className="mx-auto max-w-5xl px-4 py-20 sm:px-6 sm:py-28">
          <ScrollOpacityText
            className="text-center text-3xl leading-snug font-medium tracking-tight text-zinc-900 dark:text-zinc-100 sm:text-5xl"
            text="Every execution, tool call, token, and error — recorded as it happens, and explained when it deviates."
          />
        </section>

        <section id="features" className="mx-auto max-w-6xl px-4 py-24 sm:px-6">
          <h2 className="text-center text-3xl font-semibold tracking-tight"><RevealWords text="Everything you need to trust your agents" /></h2>
          <p className="mx-auto mt-3 max-w-xl text-center text-zinc-600 dark:text-zinc-400">Deep visibility into externally-built agents — no need to move them onto our platform.</p>
          <div className="mt-12 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {[
              { icon: FileSearch, t: "Execution traces", d: "Every run with its recorded input, output, model, status and timing — searchable and filterable." },
              { icon: GitBranch, t: "Tool & LLM timeline", d: "See the LLM calls and tool invocations your agent actually recorded, in order." },
              { icon: Coins, t: "Tokens & estimated cost", d: "Token usage captured from your provider; costs estimated from configurable list pricing, clearly labelled. Never invented." },
              { icon: Timer, t: "Anomalies, health & trends", d: "Detectors compare each agent against its own history; health scores and insights explain the measured reasons — no guesswork." },
              { icon: TriangleAlert, t: "Error visibility", d: "Failed executions and recorded errors surfaced on the dashboard the moment they happen." },
              { icon: KeyRound, t: "Secure ingestion keys", d: "Per-project API keys, hashed at rest, shown once, revocable and rotatable at any time." },
            ].map((f) => (
              <div key={f.t} className="rounded-xl border border-zinc-200 p-6 dark:border-zinc-800">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-zinc-100 dark:bg-zinc-800"><f.icon className="h-5 w-5" /></div>
                <h3 className="mt-4 font-semibold">{f.t}</h3><p className="mt-1.5 text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">{f.d}</p>
              </div>
            ))}
          </div>
        </section>

        <section id="how" className="border-y border-zinc-200 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900/40">
          <div className="mx-auto max-w-6xl px-4 py-24 sm:px-6">
            <h2 className="text-center text-3xl font-semibold tracking-tight">How it works</h2>
            <div className="mt-12 grid gap-8 md:grid-cols-3">
              {[
                { n: "1", icon: Bot, t: "Register your agent", d: "Create a project, register the agent you already built, and generate a secure ingestion API key." },
                { n: "2", icon: Plug, t: "Connect with the SDK or HTTP", d: "Wrap your existing agent code with a trace. The Python SDK sends executions and events to AgentOps." },
                { n: "3", icon: Gauge, t: "Watch it run", d: "Executions appear in your dashboard with timelines, token usage, estimated cost and errors." },
              ].map((s) => (
                <div key={s.n} className="text-center">
                  <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-zinc-900 text-white dark:bg-white dark:text-zinc-900"><s.icon className="h-5 w-5" /></div>
                  <h3 className="mt-4 font-semibold">{s.n}. {s.t}</h3><p className="mx-auto mt-1.5 max-w-xs text-sm text-zinc-600 dark:text-zinc-400">{s.d}</p>
                </div>
              ))}
            </div>
            <div className="mx-auto mt-14 max-w-3xl overflow-hidden rounded-xl border border-zinc-200 bg-zinc-950 text-left dark:border-zinc-800">
              <div className="flex items-center gap-2 border-b border-zinc-800 px-4 py-2.5 text-xs text-zinc-400"><span className="h-2.5 w-2.5 rounded-full bg-zinc-700" />your_agent.py</div>
              <pre className="overflow-x-auto p-4 text-[13px] leading-relaxed text-zinc-200"><code>{`from agentops_sdk import AgentOps

client = AgentOps(
    api_key="ao_live_...",            # from AgentOps → Connect Agent
    endpoint="https://your-agentops-api",
)

with client.trace(agent_name="Customer Support Agent",
                  input="Where is my order?") as execution:
    result = run_my_existing_agent("Where is my order?")
    execution.set_output(result)`}</code></pre>
            </div>
          </div>
        </section>

        <section id="integrations" className="mx-auto max-w-6xl px-4 py-24 sm:px-6">
          <div className="mx-auto max-w-2xl text-center">
            <h2 className="text-3xl font-semibold tracking-tight"><RevealWords text="Works with the agents you already have" /></h2>
            <p className="mt-3 text-zinc-600 dark:text-zinc-400">Any agent that can make an HTTPS request — or any Python agent using our SDK. LangChain, LangGraph, custom code, or your own framework: if it can send events, AgentOps can monitor it.</p>
            <div className="mt-8 flex flex-wrap justify-center gap-2">
              {["Python SDK", "JavaScript / TypeScript SDK", "HTTP ingestion API", "OpenTelemetry (OTLP/JSON)", "LangChain", "LangGraph", "OpenAI", "Anthropic", "Custom agents"].map((x) => (
                <span key={x} className="rounded-full border border-zinc-200 px-3 py-1 text-sm dark:border-zinc-800">{x}</span>
              ))}
            </div>
            <p className="mt-6 flex items-center justify-center gap-2 text-sm text-zinc-500"><Search className="h-4 w-4" /> AgentOps monitors agents through supported integrations only — it never claims automatic access to platforms that don’t expose one.</p>
            <div className="mt-10 flex justify-center"><CreativeButton variant="dot" size="lg" colors={{ background: "#18181b", text: "#ffffff", border: "#18181b", fill: "#059669", fillText: "#ffffff" }} onClick={goStart}>Start monitoring</CreativeButton></div>
          </div>
        </section>

        <section id="pricing" className="border-t border-zinc-200 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900/40">
          <div className="mx-auto max-w-6xl px-4 py-24 sm:px-6">
            <h2 className="text-center text-3xl font-semibold tracking-tight">Simple, usage-based plans</h2>
            <p className="mx-auto mt-3 max-w-2xl text-center text-zinc-600 dark:text-zinc-400">Every plan includes full traces, nested spans, alerts, and all integrations. Limits below are per organization, per month — upgrade any time in Billing, downgrade or cancel in the billing portal.</p>
            <div className="mt-12 grid gap-6 md:grid-cols-3">
              {[
                { name: "Free", price: "Free", features: ["5,000 executions / month", "25,000 spans / month", "500K tokens of reported usage", "All integrations & Trace Explorer", "Failure alerts + notification center", "1 personal organization"] },
                { name: "Pro", price: "Paid plan · price shown at checkout", features: ["50,000 executions / month", "250,000 spans / month", "5M tokens of reported usage", "Everything in Free", "Higher ingestion & API limits", "Priority processing paths"] },
                { name: "Team", price: "Paid plan · price shown at checkout", features: ["250,000 executions / month", "1.25M spans / month", "25M tokens of reported usage", "Everything in Pro", "Organizations, roles & invitations", "Organization-level billing & usage"] },
              ].map((p) => (
                <div key={p.name} className="rounded-2xl border border-zinc-200 bg-white px-6 py-6 dark:border-zinc-800 dark:bg-zinc-950">
                  <h3 className="text-lg font-semibold">{p.name}</h3>
                  <p className="mt-1 text-sm text-zinc-500">{p.price}</p>
                  <ul className="mt-5 space-y-2 text-sm text-zinc-600 dark:text-zinc-300">
                    {p.features.map((f) => <li key={f} className="flex gap-2"><span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-600" />{f}</li>)}
                  </ul>
                </div>
              ))}
            </div>
            <p className="mx-auto mt-8 max-w-2xl text-center text-xs text-zinc-500">Paid checkout is enabled per deployment by the instance owner (Stripe). Until then, paid plans show their limits honestly in-app without a checkout button. Usage is always calculated from your actual stored telemetry — successes, failures, and everything between.</p>
            <div className="mt-8 flex justify-center"><Magnetic><CreativeButton variant="fill" size="lg" colors={{ background: "#18181b", text: "#ffffff", border: "#18181b", fill: "#059669", fillText: "#ffffff" }} onClick={goStart}>Start free <ArrowRight className="ml-2 h-4 w-4" /></CreativeButton></Magnetic></div>
          </div>
        </section>

        <section id="faq" className="mx-auto max-w-3xl px-4 py-24 sm:px-6">
          <h2 className="text-center text-3xl font-semibold tracking-tight"><RevealWords text="Frequently asked questions" /></h2>
          <div className="mt-10 space-y-3">
            {[
              { q: "Is AgentOps an agent builder?", a: "No. AgentOps is observability for agents you build elsewhere. Your agents keep running in your own stack; AgentOps receives their telemetry through supported integrations and helps you understand, diagnose, and improve them." },
              { q: "Which integrations are supported?", a: "Python SDK, JavaScript/TypeScript SDK, a plain HTTP ingestion API, and OpenTelemetry (OTLP/JSON, traces — see the docs for the exact supported subset). Anything that can send HTTPS requests can report to AgentOps." },
              { q: "Does AgentOps automatically access ChatGPT custom GPTs or skills?", a: "No — and it doesn't claim to. Closed platforms that don't expose an integration can't be monitored automatically. AgentOps only receives telemetry that your agents explicitly send through a supported connection you configure." },
              { q: "How is cost calculated? What about models without pricing?", a: "Costs are estimates from configurable list pricing applied to the token usage your agents report. If a model has no configured pricing, its cost shows as Unavailable — AgentOps never invents a price. Insights label pricing-derived figures as estimates." },
              { q: "Can I self-host AgentOps?", a: "Yes. The backend deployment is described in the documentation (Render blueprint included), with Supabase for Postgres/Auth or a local SQLite + local-auth evaluation mode. Plan limits and usage metering work the same either way." },
              { q: "What happens when an agent hits its plan limit?", a: "By default, new trace creation pauses with a clear 402 response until the next period or an upgrade — already-started traces still complete, and nothing accepted is discarded. Deployments can switch to a warn-only policy in configuration." },
            ].map((f) => (
              <details key={f.q} className="rounded-xl border border-zinc-200 px-5 py-4 dark:border-zinc-800">
                <summary className="cursor-pointer font-medium">{f.q}</summary>
                <p className="mt-2 text-sm leading-relaxed text-zinc-600 dark:text-zinc-400">{f.a}</p>
              </details>
            ))}
          </div>
        </section>
      </main>

      <StickyFooter height={480}>
        <div className="flex h-full w-full flex-col justify-between bg-zinc-950 px-6 py-10 text-zinc-300 sm:px-12">
          <div className="flex flex-wrap justify-between gap-10">
            <div className="max-w-xs">
              <div className="text-white"><Logo href="/" /></div>
              <p className="mt-4 text-sm leading-relaxed text-zinc-400">Observability and intelligence for externally-built AI agents — through SDKs, HTTP, and OpenTelemetry. Your agents run where they already run.</p>
            </div>
            <div className="flex gap-16 text-sm">
              <div className="flex flex-col gap-2">
                <p className="mb-1 text-xs font-semibold tracking-wider text-zinc-500 uppercase">Product</p>
                <a href="#features" className="hover:text-white">Features</a>
                <a href="#how" className="hover:text-white">How it works</a>
                <a href="#pricing" className="hover:text-white">Pricing</a>
                <a href="#faq" className="hover:text-white">FAQ</a>
              </div>
              <div className="flex flex-col gap-2">
                <p className="mb-1 text-xs font-semibold tracking-wider text-zinc-500 uppercase">Account</p>
                <Link href="/signup" className="hover:text-white">Get started</Link>
                <Link href="/login" className="hover:text-white">Log in</Link>
                <Link href="/privacy" className="hover:text-white">Privacy</Link>
                <Link href="/terms" className="hover:text-white">Terms</Link>
              </div>
            </div>
          </div>
          <div className="flex items-end justify-between gap-4">
            <p className="text-[16vw] leading-[0.8] font-semibold tracking-tight text-white sm:text-[11vw] lg:text-[8.5rem]">AgentOps</p>
            <p className="shrink-0 text-xs text-zinc-500">© {new Date().getFullYear()} AgentOps</p>
          </div>
        </div>
      </StickyFooter>
    </div>
  );
}
