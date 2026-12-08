import os

from fastmcp import FastMCP

from hospital_agent.backend import BackendClient
from hospital_agent.tools import create_agent_tools

mcp = FastMCP("Hospital Benchmark")


def register_tools() -> None:
    backend = BackendClient()
    tools = create_agent_tools(
        backend,
        include_writes=os.getenv("ENABLE_AGENT_WRITES", "false").lower() == "true",
        include_code=os.getenv("ENABLE_AGENT_CODE", "true").lower() == "true",
    )

    for tool in tools:
        mcp.tool(name=tool.name, description=tool.description)(tool.func)


def main() -> None:
    register_tools()
    mcp.run()


if __name__ == "__main__":
    main()
