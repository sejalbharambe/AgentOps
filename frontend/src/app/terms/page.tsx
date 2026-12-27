import Link from "next/link";
import { Logo } from "@/components/logo";

// DRAFT — replace bracketed placeholders and have this reviewed before public launch.
export default function TermsPage() {
  return (
    <div className="min-h-screen">
      <header className="mx-auto flex h-16 max-w-3xl items-center justify-between px-4 sm:px-6">
        <Logo />
        <Link href="/" className="text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-white">← Back to home</Link>
      </header>
      <main className="mx-auto max-w-3xl px-4 pb-24 sm:px-6">
        <h1 className="text-3xl font-semibold tracking-tight">Terms of Service</h1>
        <p className="mt-2 text-sm text-zinc-500">Draft — last updated: [EFFECTIVE_DATE]. This page is a template: replace all bracketed placeholders with the actual operator details before public launch. It is not legal advice.</p>
        <div className="mt-8 space-y-8 text-sm leading-relaxed text-zinc-700 dark:text-zinc-300">
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">1. The service</h2>
            <p className="mt-2">AgentOps, operated by [LEGAL_ENTITY_NAME], provides observability tooling for AI agents you build elsewhere: telemetry ingestion (SDKs, HTTP, OpenTelemetry), dashboards, tracing, alerts, anomaly/insight generation, and usage-based plans. AgentOps monitors agents through integrations you configure; it is not an agent builder and does not access third-party platforms on your behalf.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">2. Accounts &amp; organizations</h2>
            <p className="mt-2">You are responsible for your account credentials, your organization's members and their roles, and all activity under your ingestion API keys. Keep API keys secret; keys are shown once at creation and stored hashed. You must be authorized to process the data your agents send (see our Privacy Policy).</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">3. Plans, usage &amp; billing</h2>
            <p className="mt-2">Plans (Free, Pro, Team) have configurable usage limits per billing period. When a limit is reached, new trace creation may be paused (HTTP 402) under the default policy until the next period or an upgrade; already-started traces are not discarded. Paid subscriptions are billed through Stripe; prices are those shown at checkout. Plan changes take effect as confirmed by the payment provider over verified webhooks. Cancellation is available via the billing portal and takes effect as described there.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">4. Acceptable use</h2>
            <p className="mt-2">Do not abuse the service, attempt to access other customers' data, probe for vulnerabilities without authorization, send unlawful content, or use AgentOps to process data you have no right to process. We may suspend keys or accounts that violate these terms or threaten the service.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">5. Estimates &amp; AI explanations</h2>
            <p className="mt-2">Token costs are estimates from list pricing applied to reported usage; unpriced models show cost as unavailable. Anomaly, insight, and health findings are statistical signals from your telemetry, not guarantees. Optional AI-generated explanations may be produced by a third-party provider from numeric summaries and are provided for convenience — verify them against the underlying evidence.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">6. Availability &amp; liability</h2>
            <p className="mt-2">The service is provided &quot;as is&quot; without warranties to the maximum extent permitted by law. [INSERT LIABILITY CAP, INDEMNITY, AND GOVERNING LAW/ JURISDICTION PROVISIONS reviewed for your business.] To the extent permitted by law, [LEGAL_ENTITY_NAME] is not liable for indirect or consequential damages arising from use of the service.</p>
          </section>
          <section>
            <h2 className="text-base font-semibold text-zinc-900 dark:text-zinc-100">7. Changes &amp; contact</h2>
            <p className="mt-2">We will post changes here and update the date above. Material changes will be announced [DESCRIBE NOTICE METHOD]. Questions: [CONTACT_EMAIL].</p>
          </section>
        </div>
      </main>
    </div>
  );
}
