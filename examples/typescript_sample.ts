// Sample TypeScript agent monitored by AgentOps.
//
// Setup:
//   cd sdk-js && npm install && npm run build
//   export AGENTOPS_API_KEY=ao_live_...
//   export AGENTOPS_ENDPOINT=http://localhost:8000
//   ./sdk-js/node_modules/.bin/tsc examples/typescript_sample.ts --module nodenext \
//       --target es2022 --moduleResolution nodenext --types node \
//       --typeRoots ./sdk-js/node_modules/@types \
//       --outDir examples --skipLibCheck
//   node examples/typescript_sample.js "Where is my order?"
//
// Without OPENAI_API_KEY this sends a clearly labelled demo trace.
import { AgentOps } from "../sdk-js/dist/index.js";

const sleep = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

interface OrderInfo {
  order_id: string;
  status: string;
  eta: string;
}

async function trackOrder(orderId: string): Promise<OrderInfo> {
  await sleep(50);
  return { order_id: orderId, status: "shipped", eta: "tomorrow" };
}

async function main(): Promise<void> {
  const question: string = process.argv[2] || "Where is my order?";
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

  const answer: string = await client.trace(
    { agentName: "Sample TypeScript Support Agent", framework: "typescript", input: question },
    async (trace) => {
      const toolResult: OrderInfo = await trace.span(
        "track_order",
        { spanType: "tool", input: { order_id: "A-1024" } },
        async (span) => {
          const result = await trackOrder("A-1024");
          span.setOutput(result);
          return result;
        },
      );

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
          const data = (await res.json()) as {
            model?: string;
            usage?: { prompt_tokens?: number; completion_tokens?: number };
            choices: Array<{ message: { content: string } }>;
          };
          span.setModelUsage({
            model: data.model || process.env.OPENAI_MODEL || "gpt-4o-mini",
            promptTokens: data.usage?.prompt_tokens,
            completionTokens: data.usage?.completion_tokens,
          });
          const text = data.choices[0].message.content;
          span.setOutput(text);
          return text;
        });
      }

      const demo = `[demo trace — not a live AI response] Your order A-1024 has shipped and will arrive tomorrow.`;
      trace.recordLLMCall({ name: "Demo (no LLM call)", model: "gpt-4o-mini", input: question, output: demo });
      return demo;
    },
  );

  console.log(answer);
  if (client.lastError) console.error("AgentOps telemetry warning:", client.lastError.message);
}

main().catch((e: unknown) => {
  console.error(e);
  process.exit(1);
});
