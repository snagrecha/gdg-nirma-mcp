"""Step 3: the same loop as step 2, but the tools come from an MCP server.

my-semester:    uv run agent_from_scratch/03_mcp_agent.py
The class board: uv run agent_from_scratch/03_mcp_agent.py --server http://localhost:8000/mcp "What's due this week?"
Someone else's: uv run agent_from_scratch/03_mcp_agent.py --server https://mcp.deepwiki.com/mcp "What is the modelcontextprotocol/python-sdk repo for?"
"""
import argparse
import asyncio
import sys
from datetime import date
from pathlib import Path

from google.genai import types
from mcp import Client, MCPError, StdioServerParameters
from mcp.client.oauth import BrowserAuth
from mcp.types import ElicitResult

from helpers import MODEL, connect, friendly_errors

SERVER = Path(__file__).parent.parent / "my_semester" / "server.py"
QUESTION = "Can I skip Friday's classes?"


# ---------- you stay in charge ----------

def ask(question: str) -> str:
    try:
        return input(question).strip()
    except EOFError:  # nobody is at the keyboard
        return ""


async def answer_server(context, params) -> ElicitResult:
    """The server has a question for you. Show it and send back your answer."""
    print(f"\n  The server asks: {params.message}")
    answers = {}
    for name, field in params.requested_schema["properties"].items():
        options = field.get("enum")
        answer = ask(f"  {name} {options or ''}: ")
        if options and answer.lower() in options:
            answer = answer.lower()  # accept "Veg" as well as "veg"
        if not answer or (options and answer not in options):
            print("  No valid answer, so we told the server no.")
            return ElicitResult(action="decline")
        answers[name] = answer
    return ElicitResult(action="accept", content=answers)


# ---------- the plumbing between the model and the MCP server ----------

async def run_tool(server: Client, call):
    """Ask you first, then send the call to the MCP server."""
    print(f"\n  model asks for: {call.name}({call.args or ''})")
    if ask("  Allow this? [y/N] ").lower() != "y":
        result = "The user said no to this tool call."
    else:
        try:
            reply = await server.call_tool(call.name, call.args or {})
            result = "\n".join(c.text for c in reply.content if c.type == "text")
        except MCPError as e:
            result = f"Error: {e}"
        print(f"  tool returns:   {result[:70]!r}")
    return types.Part(function_response=types.FunctionResponse(
        id=call.id, name=call.name, response={"result": result}))


async def read_resources(server: Client) -> str:
    """Resources are the app's choice, and we are the app. We read them all."""
    if not server.server_capabilities.resources:
        return ""
    text = ""
    for r in (await server.list_resources()).resources:
        for c in (await server.read_resource(r.uri)).contents:
            text += f"\n\n{r.uri}\n{getattr(c, 'text', '(not text)')}"
    return text


def user_turn(parts):
    return types.Content(role="user", parts=parts)


async def main(target, question: str):
    client = connect()
    # If a server on the web wants a sign-in, this opens your browser and keeps the token in memory
    auth = BrowserAuth("My small agent") if isinstance(target, str) else None
    async with Client(target, auth=auth, elicitation_callback=answer_server) as server:
        tools = (await server.list_tools()).tools
        print(f"Connected. Tools: {', '.join(t.name for t in tools)}")

        config = types.GenerateContentConfig(
            system_instruction=f"You are a helpful assistant. Today is {date.today():%A, %Y-%m-%d}. "
                               "Use your tools to look things up. Never guess."
                               + await read_resources(server),
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(name=t.name, description=t.description,
                                          parameters_json_schema=t.input_schema)
                for t in tools])],
        )
        print(f"You: {question}")
        history = [user_turn([types.Part(text=question)])]

        # ---------- the same loop as step 2 ----------
        for turn in range(8):
            reply = await client.aio.models.generate_content(
                model=MODEL, contents=history, config=config)
            history.append(reply.candidates[0].content)

            if not reply.function_calls:
                print(f"\n{reply.text}")
                break

            results = [await run_tool(server, c) for c in reply.function_calls]
            history.append(user_turn(results))
        else:
            print("\nStopped after 8 turns without an answer.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="An agent that uses the tools of any MCP server.")
    parser.add_argument("question", nargs="?", default=QUESTION)
    parser.add_argument("--server", help="the web address of an MCP server (default: my-semester, with invented data)")
    args = parser.parse_args()

    # A web address, or a command that starts a server on this computer
    target = args.server or StdioServerParameters(command=sys.executable, args=[str(SERVER), "--demo"])
    with friendly_errors():
        asyncio.run(main(target, args.question))
