"""Step 1: one question, one answer. No tools.

Run it:  uv run agent_from_scratch/01_llm.py
"""
import sys

from helpers import MODEL, connect, friendly_errors

QUESTION = "What classes do I have on Saturday, and when am I free?"

question = " ".join(sys.argv[1:]) or QUESTION
client = connect()

print(f"You: {question}\n")
with friendly_errors():
    reply = client.models.generate_content(model=MODEL, contents=question)
    print(reply.text)
