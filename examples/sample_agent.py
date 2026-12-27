"""Sample AI agent monitored by AgentOps.

Demonstrates wrapping an externally-built agent with AgentOps tracing.
The agent calls an LLM (OpenAI) when OPENAI_API_KEY is set. Without a key
it prints a clear message and does NOT pretend a simulated reply is a live
AI response — run it with --demo to record a clearly labelled demo trace.

Usage:
    export AGENTOPS_API_KEY=ao_live_...        # from AgentOps dashboard > Connect Agent
    export AGENTOPS_ENDPOINT=http://localhost:8000
    export OPENAI_API_KEY=sk-...               # optional, enables live LLM calls
    pip install ../sdk
    python sample_agent.py "Where is my order?"
    python sample_agent.py --demo              # labelled demo trace, no LLM key needed
"""
import argparse, os, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "sdk"))
from agentops_sdk import AgentOps  # noqa: E402


def track_order(order_id: str) -> dict:
    """A simple tool the agent can invoke."""
    time.sleep(0.05)
    return {"order_id": order_id, "status": "shipped", "eta": "tomorrow"}


def run_agent(question: str, client: AgentOps, demo: bool = False) -> str:
    with client.trace(agent_name="Sample Support Agent", input=question, framework="custom") as ex:
        # Phase 2 nested span: shows up in the waterfall trace explorer.
        # Legacy record_tool_call below remains supported for backward compatibility.
        with ex.span("track_order", span_type="tool", input={"order_id": "A-1024"}) as tool_span:
            tool_result = track_order("A-1024")
            tool_span.set_output(tool_result)

        api_key = os.getenv("OPENAI_API_KEY")
        if api_key and not demo:
            import urllib.request, json as _json  # stdlib call to OpenAI-compatible API
            t1 = time.perf_counter()
            req = urllib.request.Request(
                "https://api.openai.com/v1/chat/completions",
                data=_json.dumps({
                    "model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    "messages": [
                        {"role": "system", "content": "You are a helpful support assistant."},
                        {"role": "user", "content": f"{question}\nTool result: {tool_result}"},
                    ],
                }).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = _json.loads(resp.read().decode())
            answer = data["choices"][0]["message"]["content"]
            usage = data.get("usage", {})
            ex.record_llm_call(model=data.get("model", "gpt-4o-mini"),
                               input=question, output=answer,
                               prompt_tokens=usage.get("prompt_tokens"),
                               completion_tokens=usage.get("completion_tokens"),
                               duration_ms=int((time.perf_counter() - t1) * 1000))
            ex.set_output(answer)
            return answer

        if demo:
            answer = "[demo trace — not a live AI response] Your order A-1024 has shipped and will arrive tomorrow."
            ex.record_llm_call(name="Demo (no LLM call)", model="gpt-4o-mini", input=question, output=answer,
                               prompt_tokens=None, completion_tokens=None)  # tokens unavailable -> shown as Unavailable
            ex.set_output(answer)
            return answer

        raise SystemExit(
            "No OPENAI_API_KEY configured, so no live LLM call can be made.\n"
            "Set OPENAI_API_KEY for a live run, or re-run with --demo to send a clearly labelled demo trace."
        )


def main():
    parser = argparse.ArgumentParser(description="Sample agent monitored by AgentOps")
    parser.add_argument("question", nargs="?", default="Where is my order?")
    parser.add_argument("--demo", action="store_true", help="Send a labelled demo trace without an LLM key")
    args = parser.parse_args()

    api_key = os.getenv("AGENTOPS_API_KEY")
    if not api_key:
        raise SystemExit("AGENTOPS_API_KEY is not set. Create a key in AgentOps > Connect Agent, then export it.")
    endpoint = os.getenv("AGENTOPS_ENDPOINT", "http://localhost:8000")
    client = AgentOps(api_key=api_key, endpoint=endpoint, redact=True)

    answer = run_agent(args.question, client, demo=args.demo)
    print(answer)


if __name__ == "__main__":
    main()
