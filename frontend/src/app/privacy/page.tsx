import Link from "next/link";
import { Logo } from "@/components/logo";

// DRAFT — replace bracketed placeholders and have this reviewed before public launch.
export default function PrivacyPage() {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-3xl items-center justify-between px-4 sm:px-6">
        <Logo />
        <Link href="/" className="text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white">← Back to home</Link>
      </header>
      <main className="mx-auto max-w-3xl px-4 pb-24 sm:px-6">
        <h1 className="text-3xl font-semibold tracking-tight">Privacy Policy</h1>
        <p className="mt-2 text-sm text-zinc-500">Draft — last updated: [EFFECTIVE_DATE]. This page is a template: replace all bracketed placeholders with the actual operator details before public launch. It is not legal advice.</p>
        <div className="mt-8 space-y-8 text-sm leading-relaxed text-zinc-700 dark:text-zinc-300">
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">Who we are</h2>
            <p className="mt-2">AgentOps is operated by [LEGAL_ENTITY_NAME] (&quot;we&quot;, &quot;us&quot;). For privacy questions contact [CONTACT_EMAIL]. AgentOps is an observability service for AI agents: it stores telemetry that your agents send to it through our SDKs or HTTP/OpenTelemetry ingestion endpoints.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">What data we collect</h2>
            <ul className="mt-2 list-disc space-y-1 pl-5">
              <li><strong>Account data:</strong> email address and authentication credentials (managed by our auth provider).</li>
              <li><strong>Telemetry your agents send:</strong> execution inputs and outputs, span/tool names, model names, token counts, durations, statuses, and error messages — exactly what your instrumentation transmits. <strong>Do not send secrets or personal data you are not entitled to process</strong>; use the SDK redaction options where available.</li>
              <li><strong>Operational data:</strong> organization/project membership, subscription plan and Stripe customer/subscription identifiers, usage counters, and basic request logs.</li>
              <li><strong>Optional AI explanations:</strong> only if the deployment operator enables an AI provider, numeric evidence summaries (never raw inputs/outputs) are sent to that provider.</li>
            </ul>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">How we use it</h2>
            <p className="mt-2">To provide the dashboard, tracing, alerting, anomaly/insight generation, usage metering, and billing features you use; to secure the service (rate limiting, abuse prevention); and to operate and improve AgentOps. We do not sell personal data. Telemetry is used to serve your account — it is not used to train models.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">Subprocessors</h2>
            <p className="mt-2">Depending on deployment configuration: Supabase (database &amp; authentication), Render (API hosting), Vercel (frontend hosting), Stripe (payments, if billing is enabled), Redis (rate-limit state), and — only if enabled by the operator — an AI provider for explanations. [LIST ACTUAL SUBPROCESSORS AND REGIONS BEFORE LAUNCH.]</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">Retention &amp; deletion</h2>
            <p className="mt-2">Telemetry retention is configurable by the deployment operator and enforced by a scheduled retention job. Account and billing records are kept while your account/subscription is active and as required for tax/accounting. You may request deletion of your account and associated telemetry by contacting [CONTACT_EMAIL]; deletion may take up to [DELETION_PERIOD] to complete.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">Security</h2>
            <p className="mt-2">API keys are stored hashed, passwords are handled by the auth provider, transport is encrypted in transit, and access is scoped per user, project, and organization. No system is perfectly secure; report suspected vulnerabilities to [CONTACT_EMAIL].</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">Your rights</h2>
            <p className="mt-2">Subject to applicable law (including [APPLICABLE_PRIVACY_LAWS]), you may request access, correction, export, or deletion of your personal data, and may object to certain processing. Contact [CONTACT_EMAIL].</p>
          </section>
        </div>
      </main>
    </div>
  );
}
