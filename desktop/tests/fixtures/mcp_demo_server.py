"""A tiny MCP server for tests: one read-only tool, one tool that writes, one that fails."""
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations

server = MCPServer("demo")


@server.tool(annotations=ToolAnnotations(read_only_hint=True))
def add(a: int, b: int) -> str:
    """Add two numbers."""
    return str(a + b)


@server.tool()
def save_note(text: str) -> str:
    """Pretend to save a note."""
    return f"saved: {text}"


@server.tool()
def broken() -> str:
    """Always fails."""
    raise ToolError("nope")


if __name__ == "__main__":
    server.run()
