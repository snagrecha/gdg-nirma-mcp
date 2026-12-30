"""My semester: your timetable, attendance, marks and to-dos, saved on your own computer.

An app such as Antigravity starts this file for you. There's no login, because only
apps on your computer can reach it.

With --demo it uses an invented semester, and never touches your own data.
"""
import sys
import tempfile
from datetime import date, time
from pathlib import Path
from typing import Annotated, Literal

import semester
from mcp.server import MCPServer
from mcp.server.mcpserver import Context, Elicit, Resolve
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

Day = Literal["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]

mcp = MCPServer(
    "my-semester",
    instructions="The student's own semester. Dates are YYYY-MM-DD and times are 24-hour HH:MM. "
                 "Do the attendance and marks maths with these tools, not in your head.",
)

# Tells the app that a tool changes nothing. An app can then skip asking the student before it runs.
ONLY_READS = ToolAnnotations(read_only_hint=True)


def helpful(work, *args, **kwargs):
    """Pass our own error messages to the model, so it can fix its request."""
    try:
        return work(*args, **kwargs)
    except semester.Problem as e:
        raise ToolError(str(e)) from None


# ---------- timetable ----------

class ClassTime(BaseModel):
    subject: str
    day: Day
    start: time = Field(description="24-hour time, such as 09:00 or 14:00")
    end: time = Field(description="24-hour time, such as 10:00 or 15:00")


@mcp.tool()
def add_classes(classes: list[ClassTime], replace_timetable: bool = False) -> str:
    """Save weekly classes. If they come from a photo, first show the student what you read and ask if it's right.
    If a subject is already saved, use the same name for it, so "CN" becomes "Computer Networks". Set replace_timetable to true only when the student wants a new timetable instead of the old one."""
    added = helpful(semester.add_classes, [c.model_dump() for c in classes], replace_timetable)
    return f"Saved {added} new classes. The timetable now has {len(semester.timetable())} classes a week."


@mcp.tool(annotations=ONLY_READS)
def my_classes(day: Day | None = None) -> list[dict]:
    """The weekly timetable, for one day or the whole week."""
    return semester.timetable(day)


# ---------- attendance ----------

@mcp.tool()
def set_attendance(subject: str, attended: int, held: int, counted_until: date | None = None) -> str:
    """Save the college's own attendance numbers for a subject. Later classes are counted on top of them.
    counted_until is the last day those numbers include. Leave it out if they're up to date."""
    subject = helpful(semester.set_totals, subject, attended, held, counted_until)
    return f"Saved: {attended} of {held} in {subject}."


@mcp.tool()
def mark_attendance(status: Literal["missed", "cancelled", "attended", "extra"], day: date,
                    subject: str | None = None, start: time | None = None) -> str:
    """Note what happened to a class. Classes count as attended by default, so only exceptions need a note.
    Leave out subject to mark the whole day, for a holiday or a sick day. "extra" adds a class that isn't on the timetable."""
    marked = helpful(semester.record, status, day, subject, start)
    return f"Marked as {status} on {day:%A, %d %B}: {', '.join(marked)}."


@mcp.tool(annotations=ONLY_READS)
def my_attendance() -> list[dict]:
    """Attendance in every subject, with how many classes in a row the student can still miss, or must attend."""
    return semester.attendance()


@mcp.tool(annotations=ONLY_READS)
def can_i_skip(day: date) -> list[dict] | str:
    """Check each class on a day: would missing it take the student below the attendance limit?
    It only knows about attendance. Check for tests and submissions too, if you have a tool for that."""
    return helpful(semester.skip_check, day) or f"There are no more classes on {day:%A, %d %B}."


@mcp.tool()
def set_attendance_limit(percent: float) -> str:
    """Change the minimum attendance the college asks for. It starts at 75."""
    helpful(semester.set_limit, percent)
    return f"The limit is now {percent:g}%."


# ---------- marks ----------

@mcp.tool()
def add_marks(subject: str, exam: str, scored: float, out_of: float, weight: float | None = None) -> str:
    """Save an exam result. weight is how many of the final 100 marks this exam is worth. It starts as out_of."""
    subject = helpful(semester.add_marks, subject, exam, scored, out_of, weight)
    return f"Saved: {scored:g} of {out_of:g} in the {subject} {exam}."


@mcp.tool(annotations=ONLY_READS)
def marks_needed(subject: str, target: float) -> dict:
    """How many of the remaining marks the student needs to finish a subject with a target score out of 100."""
    return helpful(semester.marks_needed, subject, target)


# ---------- to-dos ----------

@mcp.tool()
def add_todo(title: str, due: date | None = None) -> str:
    """Save a personal to-do. It doesn't send reminders."""
    return f"Saved as number {semester.add_todo(title, due)}: {title}"


@mcp.tool(annotations=ONLY_READS)
def my_todos() -> list[dict]:
    """The student's unfinished to-dos, soonest first."""
    return semester.todos()


@mcp.tool()
def finish_todo(id: int) -> str:
    """Tick off a to-do. Get the id from my_todos."""
    return f"Done: {helpful(semester.finish_todo, id)}"


# ---------- calendar ----------

@mcp.tool()
def export_calendar(last_day_of_classes: date) -> str:
    """Make a calendar file with the weekly classes and to-dos, to import into any calendar app."""
    return f"Saved {helpful(semester.write_calendar, last_day_of_classes)}. Import this file in your calendar app."


# ---------- a tool that asks the person first ----------

class Sure(BaseModel):
    start_over: Literal["yes", "no"]


def are_you_sure(ctx: Context) -> Sure | Elicit[Sure]:
    """Ask the person, not the model. MCP calls this "elicitation"."""
    if not (ctx.client_capabilities and ctx.client_capabilities.elicitation):
        raise ToolError("This app can't show the student a yes or no question, so nothing changed. "
                        f"To start over, they can rename this file: {semester.FILE}")
    return Elicit("Put this semester away and start with an empty one?", Sure)


@mcp.tool()
def start_new_semester(answer: Annotated[Sure, Resolve(are_you_sure)]) -> str:
    """Start an empty semester. The old one is kept in a separate file."""
    if answer.start_over != "yes":
        return "Nothing changed."
    old = semester.put_away()
    return f"Ready for a new semester. The old one is in {old}." if old else "It's already empty."


# ---------- a resource: something to read, with an address ----------

@mcp.resource("semester://timetable", mime_type="text/csv")
def timetable() -> str:
    """The student's weekly class timetable."""
    return "\n".join(["day,start,end,class"] + [f"{c['day']},{c['start']},{c['end']},{c['subject']}"
                                                for c in semester.timetable()])


# ---------- a prompt: a ready-made request to pick from a menu ----------

@mcp.prompt()
def plan_my_week() -> str:
    """Plan the week around classes, attendance and deadlines."""
    return ("Plan my next seven days. Look at my classes, my to-dos and any class deadlines. "
            "Warn me about subjects where I can't miss a class, and suggest when to study.")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        with tempfile.TemporaryDirectory() as folder:  # every start gets its own fresh copy
            semester.FILE = Path(folder) / "demo.db"
            semester.load_sample()
            mcp.run()
    else:
        mcp.run()
