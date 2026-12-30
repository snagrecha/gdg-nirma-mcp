"""Class board: deadlines, notices and notes for a whole class, behind a sign-in.

Everyone on the class list can read. Only the class rep can change things.

Try it with invented data:   uv run class_board/server.py --demo
Use it with your class:      see class_board/HOSTING.md
"""
import argparse
import os
import socket
import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from login import READ, WRITE, Login, message

load_dotenv(Path(__file__).parent.parent / ".env")
DATA = Path(os.getenv("BOARD_DATA") or Path(__file__).parent)  # where the board and sign-ins are saved

parser = argparse.ArgumentParser(description="A class notice board that needs a sign-in.")
parser.add_argument("--demo", action="store_true", help="invented data and a pretend login, on this computer only")
parser.add_argument("--port", type=int, default=int(os.getenv("PORT") or 8000))
args = parser.parse_args()


# ---------- who is in the class ----------

DEMO_PEOPLE = {"Asha": "student", "Ravi": "rep"}


def names(setting: str) -> list[str]:
    return [name.strip().lower() for name in os.getenv(setting, "").split(",") if name.strip()]


def find_role(person: str) -> str | None:
    if args.demo:
        return DEMO_PEOPLE.get(person)
    if person in names("CLASS_REPS"):
        return "rep"
    # A member can be one address, or a whole college such as @college.edu
    if person in names("CLASS_MEMBERS") or "@" + person.split("@")[-1] in names("CLASS_MEMBERS"):
        return "student"
    return None


if args.demo:
    URL, google = f"http://localhost:{args.port}", None
else:
    URL = os.getenv("BOARD_URL", "").rstrip("/")
    google = {"id": os.getenv("GOOGLE_CLIENT_ID"), "secret": os.getenv("GOOGLE_CLIENT_SECRET")}
    if not (URL and google["id"] and google["secret"] and names("CLASS_REPS")):
        sys.exit("To try the board with invented data, add --demo.\n"
                 "To use it with your class, set it up first: see class_board/HOSTING.md")
    if not URL.startswith("https://") and urlsplit(URL).hostname != "localhost":
        sys.exit("BOARD_URL has to start with https://, or sign-ins could be read on the way.")

login = Login(URL, DATA / ("demo_logins.db" if args.demo else "logins.db"), find_role,
              demo_people=DEMO_PEOPLE if args.demo else None, google=google)
mcp = MCPServer(
    "class-board",
    instructions="The shared notice board of one class. Dates are YYYY-MM-DD.",
    auth_server_provider=login,
    auth=AuthSettings(
        issuer_url=URL,
        resource_server_url=f"{URL}/mcp",
        validate_token_resource=True,  # refuse tokens that were made for some other server
        required_scopes=[READ],
        scopes_supported=[READ, WRITE],
        client_registration_options=ClientRegistrationOptions(enabled=True, default_scopes=[READ, WRITE]),
        revocation_options=RevocationOptions(enabled=True),
    ),
)
mcp.custom_route("/login", methods=["GET"])(login.page)
mcp.custom_route("/login", methods=["POST"])(login.submit)
mcp.custom_route("/google", methods=["GET"])(login.back_from_google)


@mcp.custom_route("/", methods=["GET"])
async def home(request):
    return message("The class board is running", f"Add <b>{URL}/mcp</b> to your AI app as an MCP server.")


# ---------- the board: one table ----------

BOARD = DATA / ("demo_board.db" if args.demo else "board.db")


@contextmanager
def board():
    db = sqlite3.connect(BOARD)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def add(kind: str, title: str, subject: str = "", due: date | None = None, details: str = "", by: str = "") -> int:
    with board() as db:
        return db.execute("INSERT INTO items (kind, title, subject, due, details, added_by) VALUES (?, ?, ?, ?, ?, ?)",
                          (kind, title, subject, due and due.isoformat(), details, by)).lastrowid


def show(row: sqlite3.Row) -> dict:
    item = {key: row[key] for key in ("id", "title", "subject", "details", "added_by") if row[key]}
    if row["due"]:
        due = date.fromisoformat(row["due"])
        # Models are bad at working out weekdays, so we do it for them.
        item |= {"due": row["due"], "weekday": f"{due:%A}", "days_left": (due - date.today()).days}
    return item


def person() -> str:
    return get_access_token().subject


def rep_only() -> None:
    """The check that matters. The model can ask for anything, but the server decides."""
    if WRITE not in get_access_token().scopes:
        raise ToolError(f"{person()} is signed in as a student. Only the class rep can change the board.")


# ---------- tools for everyone in the class ----------

# Tells the app that a tool changes nothing. An app can then skip asking the student before it runs.
ONLY_READS = ToolAnnotations(read_only_hint=True)

@mcp.tool(annotations=ONLY_READS)
def who_am_i() -> dict:
    """Who is signed in to the class board, and whether they can change it."""
    return {"name": person(), "role": find_role(person()), "can_change_the_board": WRITE in get_access_token().scopes}


@mcp.tool(annotations=ONLY_READS)
def class_deadlines(days: int = 14) -> list[dict]:
    """The class's assignments, tests and submissions due in the next few days."""
    today = date.today()
    with board() as db:
        rows = db.execute("SELECT * FROM items WHERE kind = 'deadline' AND due BETWEEN ? AND ? ORDER BY due",
                          (today.isoformat(), (today + timedelta(days=min(max(days, 0), 365))).isoformat())).fetchall()
    return [show(row) for row in rows]


@mcp.tool(annotations=ONLY_READS)
def class_notices() -> list[dict]:
    """The latest notices for the class, newest first."""
    with board() as db:
        return [show(r) for r in db.execute("SELECT * FROM items WHERE kind = 'notice' ORDER BY id DESC LIMIT 20")]


@mcp.tool(annotations=ONLY_READS)
def class_notes(subject: str = "") -> list[dict]:
    """Links to shared notes and past papers, for one subject or for all of them."""
    with board() as db:
        rows = db.execute("SELECT * FROM items WHERE kind = 'notes' ORDER BY subject, id").fetchall()
    return [show(r) for r in rows if subject.lower() in r["subject"].lower()]


# ---------- tools for the class rep ----------

@mcp.tool()
def add_class_deadline(title: str, subject: str, due: date, details: str = "") -> str:
    """Class rep only: add a deadline for the whole class."""
    rep_only()
    add("deadline", title, subject, due, details, person())
    return f"Added: {title} is due on {due:%A, %d %B %Y}."


@mcp.tool()
def move_class_deadline(id: int, new_due: date) -> str:
    """Class rep only: change when something is due. Get the id from class_deadlines."""
    rep_only()
    with board() as db:
        item = db.execute("UPDATE items SET due = ? WHERE id = ? AND kind = 'deadline' RETURNING title",
                          (new_due.isoformat(), id)).fetchall()
    if not item:
        raise ToolError(f"There's no deadline with id {id}. Use class_deadlines to find it.")
    return f"Moved: {item[0]['title']} is now due on {new_due:%A, %d %B %Y}."


@mcp.tool()
def post_notice(title: str, details: str = "") -> str:
    """Class rep only: post a notice to the whole class."""
    rep_only()
    add("notice", title, details=details, by=person())
    return f"Posted: {title}"


@mcp.tool()
def share_notes(title: str, subject: str, link: str) -> str:
    """Class rep only: share a link to notes or a past paper."""
    rep_only()
    if urlsplit(link).scheme not in ("http", "https"):
        raise ToolError("The link has to start with http:// or https://")
    add("notes", title, subject, details=link, by=person())
    return f"Shared: {title}"


@mcp.tool()
def remove_from_board(id: int) -> str:
    """Class rep only: take a deadline, notice or notes link off the board."""
    rep_only()
    with board() as db:
        item = db.execute("DELETE FROM items WHERE id = ? RETURNING title", (id,)).fetchall()
    if not item:
        raise ToolError(f"There's nothing on the board with id {id}.")
    return f"Removed: {item[0]['title']}"


# ---------- start ----------

def fill_with_demo_data() -> None:
    def next_day(weekday: int) -> date:  # 0 is Monday. Always 1 to 7 days from now.
        return date.today() + timedelta(days=(weekday - date.today().weekday() - 1) % 7 + 1)

    add("deadline", "Assignment 3: subnetting", "Computer Networks", next_day(4),
        "Hand it in on paper, in class, at 09:00.", "Ravi")
    add("deadline", "ER diagram for the mini project", "Database Systems", next_day(3) + timedelta(days=7),
        "One per team.", "Ravi")
    add("deadline", "Scheduling lab record", "Operating Systems", next_day(3) + timedelta(days=14), "", "Ravi")
    add("notice", "Saturday's DBMS Lab is in Lab 4", details="Lab 2 is being repaired.", by="Ravi")
    add("notice", "Project teams: send your names by Wednesday", details="Three or four people per team.", by="Ravi")
    add("notes", "Unit 2: subnetting, worked examples", "Computer Networks", details="https://example.com/cn-unit-2", by="Ravi")
    add("notes", "Last year's midterm", "Database Systems", details="https://example.com/dbms-midterm", by="Ravi")


def main() -> None:
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", args.port)) == 0:
            sys.exit(f"Something is already running on port {args.port}. Stop it first, or add --port 8001.")
    if args.demo:
        BOARD.unlink(missing_ok=True)
    with board() as db:
        db.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY, kind TEXT, title TEXT, "
                   "subject TEXT, due TEXT, details TEXT, added_by TEXT)")
    if args.demo:
        fill_with_demo_data()
        login.sign_everyone_out()  # so every demo starts from the sign-in page
        host, hosts = "127.0.0.1", None
    else:
        host = "127.0.0.1" if urlsplit(URL).hostname == "localhost" else "0.0.0.0"
        # Only answer to our own address. This stops other websites from reaching the server.
        hosts = TransportSecuritySettings(allowed_hosts=[urlsplit(URL).netloc], allowed_origins=[URL])
    print(f"Class board: {URL}/mcp\nPress Ctrl+C to stop.", file=sys.stderr)
    mcp.run("streamable-http", host=host, port=args.port, transport_security=hosts)


if __name__ == "__main__":
    main()
