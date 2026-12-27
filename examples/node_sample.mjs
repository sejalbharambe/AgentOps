// Sample Node.js agent monitored by AgentOps (JavaScript SDK).
//
// Setup:
//   cd sdk-js && npm install && npm run build        # build the SDK first
//   export AGENTOPS_API_KEY=ao_live_...               # AgentOps dashboard > Connect Agent
//   export AGENTOPS_ENDPOINT=http://localhost:8000   # your AgentOps API
//   node examples/node_sample.mjs "Where is my order?"
//
// Without OPENAI_API_KEY this sends a clearly labelled demo trace and says
// so — it never pretends a simulated reply is a live AI response.
import { AgentOps } from "../sdk-js/dist/index.js";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function trackOrder(orderId) {
  await sleep(50);
  return { order_id: orderId, status: "shipped", eta: "tomorrow" };
}

async function main() {
  const question = process.argv[2] || "Where is my order?";
  const apiKey = process.env.AGENTOPS_API_KEY;
  if (!apiKey) {
    console.error("AGENTOPS_API_KEY is not set. Create a key in AgentOps > Connect Agent, then export it.");
    process.exit(1);
  }
  const client = new AgentOps({
    apiKey,
    endpoint: process.env.AGENTOPS_ENDPOINT || "http://localhost:8000",
    redact: true,
  });

  const answer = await client.trace({ agentName: "Sample Node Support Agent", framework: "node", input: question }, async (trace) => {
    const toolResult = await trace.span("track_order", { spanType: "tool", input: { order_id: "A-1024" } }, async (span) => {
      const result = await trackOrder("A-1024");
      span.setOutput(result);
      return result;
    });

    const openaiKey = process.env.OPENAI_API_KEY;
    if (openaiKey) {
      return await trace.span("LLM reply", async (span) => {
        const res = await fetch("https://api.openai.com/v1/chat/completions", {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${openaiKey}` },
          body: JSON.stringify({
            model: process.env.OPENAI_MODEL || "gpt-4o-mini",
            messages: [
              { role: "system", content: "You are a helpful support assistant." },
              { role: "user", content: `${question}\nTool result: ${JSON.stringify(toolResult)}` },
            ],
          }),
        });
        if (!res.ok) throw new Error(`OpenAI request failed: ${res.status}`);
        const data = await res.json();
        span.setModelUsage({
          model: data.model || process.env.OPENAI_MODEL || "gpt-4o-mini",
          promptTokens: data.usage?.prompt_tokens,
          completionTokens: data.usage?.completion_tokens,
        });
        span.setOutput(data.choices[0].message.content);
        return data.choices[0].message.content;
      });
    }

    // No live LLM configured: labelled demo span, tokens unavailable.
    const demo = `[demo trace — not a live AI response] Your order A-1024 has shipped and will arrive tomorrow.`;
    trace.recordLLMCall({ name: "Demo (no LLM call)", model: "gpt-4o-mini", input: question, output: demo });
    return demo;
  });

  console.log(answer);
  if (client.lastError) console.error("AgentOps telemetry warning:", client.lastError.message);
}

main().catch((e) => {
  console.error(e);
  process.exit(1);
});
