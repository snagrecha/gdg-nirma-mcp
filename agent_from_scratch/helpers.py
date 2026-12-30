"""Setup shared by the three steps: reads your .env file and explains common errors.

There is nothing about agents or MCP in here, so you can skip it.
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

import httpx2
from dotenv import load_dotenv
from google import genai
from google.genai import errors
from mcp import MCPError

load_dotenv(Path(__file__).parent.parent / ".env")
MODEL = os.getenv("GEMINI_MODEL") or "gemini-helium"

ADVICE = {
    400: "Gemini didn't accept the request. Check GEMINI_API_KEY in your .env file.",
    401: "Gemini didn't accept your key. Check GEMINI_API_KEY in your .env file.",
    403: "This key isn't allowed to use the model. Check the key, or try another GEMINI_MODEL in .env.",
    404: f"There's no model called {MODEL!r}. Change GEMINI_MODEL in .env.",
    429: "You've hit the free limit. Wait a minute and try again. If it keeps happening, today's quota is used up.",
    500: "Gemini had a problem at its end. Try again in a minute.",
    503: "Gemini is busy. Try again in a minute.",
}


def connect() -> genai.Client:
    """Return a Gemini client, or stop with instructions if there's no key."""
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        sys.exit("No Gemini key found.\n"
                 "1. Get a free key: https://aistudio.google.com/apikey\n"
                 "2. Copy .env.example to .env\n"
                 "3. Paste the key after GEMINI_API_KEY=")
    return genai.Client(api_key=key)


@contextmanager
def friendly_errors():
    """Turn Gemini, network and MCP errors into a line of advice."""
    try:
        yield
    except Exception as e:
        while isinstance(e, ExceptionGroup):  # async code can wrap the real error
            e = e.exceptions[0]
        if isinstance(e, errors.APIError):
            sys.exit(f"\nGemini error {e.code}: {ADVICE.get(e.code, 'Something went wrong.')}\nDetails: {e.message}")
        if isinstance(e, httpx2.TransportError):
            sys.exit("\nCouldn't connect. Check your internet connection, and any --server address you typed.")
        if isinstance(e, MCPError):
            sys.exit(f"\nThe MCP server had a problem: {e}\n"
                     "If you used --server, check that the address is right and the server is running.")
        raise
