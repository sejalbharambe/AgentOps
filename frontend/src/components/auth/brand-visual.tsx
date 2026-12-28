"use client";
import * as React from "react";
import { motion } from "framer-motion";
import { Activity, CheckCircle2, Cpu, GitBranch, ShieldCheck, Zap } from "lucide-react";

const METRICS = [
  { label: "Active Agents", value: "24", delta: "+3 today", icon: Cpu },
  { label: "Success Rate", value: "99.4%", delta: "last 24h", icon: CheckCircle2 },
  { label: "Median Latency", value: "312 ms", delta: "-18% p50", icon: Zap },
];

const TRACE_SPANS = [
  { name: "agent.plan", duration: "84 ms", width: "36%", offset: "0%", status: "ok" },
  { name: "tool.retrieve_context", duration: "112 ms", width: "48%", offset: "18%", status: "ok" },
  { name: "llm.synthesize", duration: "148 ms", width: "54%", offset: "38%", status: "ok" },
  { name: "guardrail.verify", duration: "28 ms", width: "20%", offset: "78%", status: "ok" },
];

export function AuthBrandVisual() {
  return (
    <div className="relative hidden overflow-hidden border-l border-zinc-200/80 bg-zinc-950 lg:flex lg:flex-col lg:justify-between lg:p-10 xl:p-14 dark:border-zinc-800/80">
      {/* Subtle architectural grid */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-[0.14]"
        style={{
          backgroundImage:
            "linear-gradient(to right, rgba(255,255,255,0.08) 1px, transparent 1px), linear-gradient(to bottom, rgba(255,255,255,0.08) 1px, transparent 1px)",
          backgroundSize: "44px 44px",
        }}
      />

      {/* Soft radial lighting */}
      <motion.div
        aria-hidden="true"
        animate={{ opacity: [0.35, 0.55, 0.35], scale: [1, 1.06, 1] }}
        transition={{ duration: 9, repeat: Infinity, ease: "easeInOut" }}
        className="pointer-events-none absolute -right-24 -top-24 h-96 w-96 rounded-full bg-indigo-500/20 blur-[110px]"
      />
      <motion.div
        aria-hidden="true"
        animate={{ opacity: [0.25, 0.42, 0.25], scale: [1, 1.08, 1] }}
        transition={{ duration: 11, repeat: Infinity, ease: "easeInOut", delay: 1.5 }}
        className="pointer-events-none absolute -bottom-28 -left-20 h-96 w-96 rounded-full bg-emerald-500/15 blur-[110px]"
      />

      {/* Top badge */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.55, ease: [0.22, 1, 0.36, 1] }}
        className="relative z-10 flex items-center justify-between"
      >
        <div className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-300 backdrop-blur-md">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-emerald-400 opacity-60" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-emerald-400" />
          </span>
          Real-time Agent Observability
        </div>
        <div className="flex items-center gap-1.5 text-xs text-zinc-500">
          <ShieldCheck className="h-3.5 w-3.5 text-zinc-400" />
          SOC 2 ready architecture
        </div>
      </motion.div>

      {/* Center layered observability illustration */}
      <div className="relative z-10 my-auto py-10">
        <div className="mx-auto max-w-md space-y-4">
          {/* Primary trace card */}
          <motion.div
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.65, delay: 0.12, ease: [0.22, 1, 0.36, 1] }}
            className="rounded-2xl border border-white/10 bg-zinc-900/80 p-5 shadow-2xl shadow-black/40 backdrop-blur-xl"
          >
            <div className="flex items-center justify-between border-b border-white/[0.07] pb-3.5">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-white/10 text-white">
                  <GitBranch className="h-4 w-4" />
                </div>
                <div>
                  <p className="text-xs font-semibold text-zinc-100">Execution Trace</p>
                  <p className="text-[11px] text-zinc-400">support-triage-agent · 4 spans</p>
                </div>
              </div>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/20">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-400" />
                Healthy
              </span>
            </div>

            <div className="mt-4 space-y-3">
              {TRACE_SPANS.map((span, idx) => (
                <div key={span.name} className="space-y-1.5">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-mono text-zinc-300">{span.name}</span>
                    <span className="tabular-nums text-zinc-500">{span.duration}</span>
                  </div>
                  <div className="relative h-2 w-full overflow-hidden rounded-full bg-white/[0.06]">
                    <motion.div
                      initial={{ scaleX: 0 }}
                      animate={{ scaleX: 1 }}
                      transition={{
                        duration: 0.7,
                        delay: 0.35 + idx * 0.1,
                        ease: [0.22, 1, 0.36, 1],
                      }}
                      style={{
                        width: span.width,
                        left: span.offset,
                        transformOrigin: "left center",
                      }}
                      className="absolute top-0 h-full rounded-full bg-gradient-to-r from-indigo-400/90 via-sky-300/90 to-emerald-400/90"
                    />
                  </div>
                </div>
              ))}
            </div>
          </motion.div>

          {/* Compact floating telemetry row */}
          <div className="grid grid-cols-3 gap-3">
            {METRICS.map((m, idx) => {
              const Icon = m.icon;
              return (
                <motion.div
                  key={m.label}
                  initial={{ opacity: 0, y: 16 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{
                    duration: 0.55,
                    delay: 0.3 + idx * 0.08,
                    ease: [0.22, 1, 0.36, 1],
                  }}
                  whileHover={{ y: -2 }}
                  className="rounded-xl border border-white/10 bg-zinc-900/70 p-3.5 backdrop-blur-lg transition-colors hover:border-white/20"
                >
                  <div className="flex items-center justify-between text-zinc-400">
                    <span className="text-[11px] font-medium">{m.label}</span>
                    <Icon className="h-3.5 w-3.5 text-zinc-500" />
                  </div>
                  <p className="mt-2 text-lg font-semibold tracking-tight text-white tabular-nums">
                    {m.value}
                  </p>
                  <p className="mt-0.5 text-[10px] text-zinc-500">{m.delta}</p>
                </motion.div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Bottom statement */}
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.6, delay: 0.45, ease: [0.22, 1, 0.36, 1] }}
        className="relative z-10 max-w-md"
      >
        <div className="mb-3 flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.05] text-zinc-200">
          <Activity className="h-4 w-4" />
        </div>
        <h2 className="text-xl font-semibold tracking-tight text-white">
          Full visibility across every agent, trace, and tool call.
        </h2>
        <p className="mt-2 text-sm leading-relaxed text-zinc-400">
          Detect anomalies, track latency and cost intelligence, and debug multi-step executions from one unified control plane.
        </p>
      </motion.div>
    </div>
  );
}
