"""Your first MCP server: one tool. my_semester/server.py is the same idea, grown up."""
from mcp.server import MCPServer

mcp = MCPServer("first-server")


@mcp.tool()
def classes_i_can_miss(attended: int, held: int, limit: int = 75) -> int:
    """How many classes in a row I can miss and stay at or above the attendance limit."""
    return max(0, attended * 100 // limit - held)


if __name__ == "__main__":
    mcp.run()
