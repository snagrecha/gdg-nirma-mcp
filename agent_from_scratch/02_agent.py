"""Step 2: an agent. The same model, plus two tools and a loop.

Run it:  uv run agent_from_scratch/02_agent.py
"""
import sys
from pathlib import Path

from google.genai import types

from helpers import MODEL, connect, friendly_errors

DATA = Path(__file__).parent.parent / "data"
QUESTION = "What classes do I have on Saturday, and when am I free?"


# ---------- the tools: two ordinary Python functions ----------

def list_files() -> str:
    """List the student's files."""
    return ", ".join(sorted(f.name for f in DATA.iterdir()))


def read_file(name: str) -> str:
    """Read one of the student's files."""
    if name not in list_files().split(", "):  # stay inside the data folder
        return f"There's no file called {name}. Files: {list_files()}"
    return (DATA / name).read_text(encoding="utf-8")


TOOLS = {"list_files": list_files, "read_file": read_file}


# ---------- the plumbing between the model and the tools ----------

def run_tool(call):
    """Run the function the model asked for, and wrap up the result."""
    print(f"  model asks for: {call.name}({call.args or ''})")
    try:
        result = TOOLS[call.name](**(call.args or {}))
    except Exception as e:  # tell the model, so it can try something else
        result = f"Error: {e!r}"
    print(f"  tool returns:   {result[:70]!r}")
    return types.Part(function_response=types.FunctionResponse(
        id=call.id, name=call.name, response={"result": result}))


def user_turn(parts):
    return types.Content(role="user", parts=parts)


client = connect()
config = types.GenerateContentConfig(
    system_instruction="You are a campus assistant. Use your tools to look things up. Never guess.",
    tools=list(TOOLS.values()),  # the SDK reads the names, docstrings and type hints
    # The SDK can run the whole loop for us. We turn that off to see how it works.
    automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
)

question = " ".join(sys.argv[1:]) or QUESTION
print(f"You: {question}\n")
history = [user_turn([types.Part(text=question)])]

# ---------- the loop ----------
with friendly_errors():
    for turn in range(8):
        reply = client.models.generate_content(
            model=MODEL, contents=history, config=config)
        history.append(reply.candidates[0].content)

        if not reply.function_calls:
            print(f"\n{reply.text}")
            break

        results = [run_tool(c) for c in reply.function_calls]
        history.append(user_turn(results))
    else:
        print("\nStopped after 8 turns without an answer.")
