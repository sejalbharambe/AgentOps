"""AgentOps Python SDK — monitor externally-built AI agents.

Usage:
    from agentops_sdk import AgentOps

    client = AgentOps(api_key="ao_live_...", endpoint="https://your-api-host")
    with client.trace(agent_name="Support Agent", input="Where is my order?") as ex:
        result = run_my_agent(...)
        ex.set_output(result)
"""
from .client import AgentOps, ExecutionTrace

__all__ = ["AgentOps", "ExecutionTrace"]
__version__ = "0.1.0"
