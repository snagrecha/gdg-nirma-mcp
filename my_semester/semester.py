"""The database and the maths behind my-semester. There's no MCP in this file.

Everything is saved in one SQLite file next to this one: semester.db
"""
import csv
import math
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).parent
SAMPLE = HERE.parent / "data"
FILE = HERE / "semester.db"
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


class Problem(Exception):
    """Something the person or the model can fix. The message says how."""


def now() -> datetime:
    return datetime.now()


# ---------- the database ----------

@contextmanager
def database():
    db = sqlite3.connect(FILE)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS classes (subject TEXT, day TEXT, start TEXT, end TEXT, first_day TEXT, removed_on TEXT);
        CREATE TABLE IF NOT EXISTS totals  (subject TEXT PRIMARY KEY, attended INTEGER, held INTEGER, counted_until TEXT);
        CREATE TABLE IF NOT EXISTS records (day TEXT, subject TEXT, start TEXT, status TEXT, PRIMARY KEY (day, subject, start));
        CREATE TABLE IF NOT EXISTS marks   (subject TEXT, exam TEXT, scored REAL, out_of REAL, weight REAL, PRIMARY KEY (subject, exam));
        CREATE TABLE IF NOT EXISTS todos   (id INTEGER PRIMARY KEY, title TEXT, due TEXT, done INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT);
    """)
    try:
        with db:  # saves the changes, or undoes them if something fails
            yield db
    finally:
        db.close()


def subjects(db) -> list[str]:
    return [r[0] for r in db.execute("SELECT subject FROM classes WHERE removed_on IS NULL UNION "
                                     "SELECT subject FROM totals UNION SELECT subject FROM marks ORDER BY 1")]


def find_subject(db, name: str, may_be_new: bool = False) -> str:
    """Match a name, ignoring capitals. If it's unknown, list the real ones so the model can try again."""
    known = subjects(db)
    for subject in known:
        if subject.lower() == name.strip().lower():
            return subject
    has_timetable = db.execute("SELECT 1 FROM classes WHERE removed_on IS NULL").fetchone()
    if may_be_new and not has_timetable and name.strip():
        return name.strip()
    raise Problem(f"There's no subject called {name!r}. Your subjects: {', '.join(known) or 'none yet, so add your classes first'}.")


# ---------- the timetable ----------

def add_classes(classes: list[dict], replace: bool = False) -> int:
    """Each class is {"subject", "day", "start", "end"}, with times as datetime.time."""
    if not classes:
        raise Problem("There were no classes to add.")
    for c in classes:
        if c["end"] <= c["start"]:
            raise Problem(f"{c['subject']} on {c['day']} ends before it starts. Use 24-hour times, such as 14:00 for 2 pm.")
        if c["start"] < time(6):
            raise Problem(f"{c['subject']} on {c['day']} starts at {c['start']:%H:%M}, before 6 am. "
                          "Use 24-hour times, such as 14:00 for 2 pm.")
    today = now().date().isoformat()
    added = 0
    with database() as db:
        if replace:  # keep the old rows, because past attendance was counted with them
            db.execute("UPDATE classes SET removed_on = ? WHERE removed_on IS NULL", (today,))
        for c in classes:
            row = (c["subject"].strip(), c["day"], f"{c['start']:%H:%M}", f"{c['end']:%H:%M}")
            if not db.execute("SELECT 1 FROM classes WHERE removed_on IS NULL AND lower(subject) = lower(?) "
                              "AND day = ? AND start = ?", row[:3]).fetchone():
                db.execute("INSERT INTO classes VALUES (?, ?, ?, ?, ?, NULL)", (*row, today))
                added += 1
    return added


def timetable(day: str | None = None) -> list[dict]:
    with database() as db:
        rows = db.execute("SELECT subject, day, start, end FROM classes WHERE removed_on IS NULL ORDER BY start").fetchall()
    return [dict(r) for r in sorted(rows, key=lambda r: DAYS.index(r["day"])) if day in (None, r["day"])]


def classes_between(db, first: date, last: date) -> list[dict]:
    """Every class on the timetable from one date to another, in order."""
    rows, found = db.execute("SELECT * FROM classes ORDER BY start").fetchall(), []
    for n in range((last - first).days + 1):
        day = first + timedelta(days=n)
        for r in rows:
            if r["day"] == DAYS[day.weekday()] and r["first_day"] <= day.isoformat() < (r["removed_on"] or "9999"):
                found.append({"date": day, "subject": r["subject"], "start": r["start"], "end": r["end"],
                              "over": datetime.combine(day, time.fromisoformat(r["end"]))})
    return found


# ---------- attendance ----------

def limit(db) -> Fraction:
    row = db.execute("SELECT value FROM settings WHERE name = 'limit'").fetchone()
    return Fraction(row[0] if row else "75") / 100


def set_limit(percent: float) -> None:
    if not 1 <= percent <= 100:
        raise Problem("The limit has to be between 1 and 100.")
    with database() as db:
        db.execute("REPLACE INTO settings VALUES ('limit', ?)", (str(percent),))


def set_totals(subject: str, attended: int, held: int, counted_until: date | None = None) -> str:
    """Start from the college's own numbers. Later classes are added on top."""
    if not 0 <= attended <= held:
        raise Problem("Attended has to be between 0 and the number of classes held.")
    until = datetime.combine(counted_until, time.max) if counted_until else now()
    if until.date() > now().date():
        raise Problem("The totals can't include days that haven't happened yet.")
    with database() as db:
        subject = find_subject(db, subject, may_be_new=True)
        db.execute("REPLACE INTO totals VALUES (?, ?, ?, ?)", (subject, attended, held, until.isoformat()))
    return subject


def record(status: str, day: date, subject: str | None = None, start: time | None = None) -> list[str]:
    """Note that classes on a day were missed, cancelled, attended after all, or extra."""
    with database() as db:
        if status == "extra":
            if not subject:
                raise Problem("Say which subject the extra class was for.")
            if day > now().date():
                raise Problem("Add an extra class once it has happened.")
            subject = find_subject(db, subject)
            chosen = [{"subject": subject, "start": "extra", "over": datetime.combine(day, time.max)}]
        else:
            chosen = classes_between(db, day, day)
            if subject:
                subject = find_subject(db, subject)
                chosen = [c for c in chosen if c["subject"].lower() == subject.lower()]
            if start:
                chosen = [c for c in chosen if c["start"] == f"{start:%H:%M}"]
            if not chosen:
                raise Problem(f"Your timetable has no {subject or 'classes'} on {day:%A, %d %B}"
                              + (f" at {start:%H:%M}." if start else "."))
        for c in chosen:
            total = db.execute("SELECT * FROM totals WHERE subject = ?", (c["subject"],)).fetchone()
            if total and c["over"] <= datetime.fromisoformat(total["counted_until"]):
                raise Problem(f"{day:%d %B} is already part of the {c['subject']} totals you entered "
                              f"({total['attended']} of {total['held']}). Correct those totals instead.")
        for c in chosen:
            key = (day.isoformat(), c["subject"], c["start"])
            if status == "attended":  # attended is what we assume, so just remove the note
                db.execute("DELETE FROM records WHERE day = ? AND subject = ? AND start = ?", key)
            else:
                db.execute("REPLACE INTO records VALUES (?, ?, ?, ?)", (*key, status))
        return [c["subject"] for c in chosen]


def count(db, subject: str, until: datetime) -> tuple[int, int]:
    """Classes attended and held up to a moment. We assume you attended unless you said otherwise."""
    attended, held, since = 0, 0, datetime.min
    total = db.execute("SELECT * FROM totals WHERE subject = ?", (subject,)).fetchone()
    if total:
        attended, held, since = total["attended"], total["held"], datetime.fromisoformat(total["counted_until"])
    notes = {(r["day"], r["start"]): r["status"]
             for r in db.execute("SELECT * FROM records WHERE subject = ?", (subject,))}
    first = db.execute("SELECT min(first_day) FROM classes WHERE subject = ?", (subject,)).fetchone()[0]
    if first:
        for c in classes_between(db, max(date.fromisoformat(first), since.date()), until.date()):
            if c["subject"] == subject and since < c["over"] <= until:
                note = notes.get((c["date"].isoformat(), c["start"]))
                held += note != "cancelled"
                attended += note not in ("cancelled", "missed")
    for (day, _), status in notes.items():
        if status == "extra" and since < datetime.combine(date.fromisoformat(day), time.max) and day <= until.date().isoformat():
            attended, held = attended + 1, held + 1
    return attended, held


def can_miss(attended: int, held: int, needed: Fraction) -> int:
    """How many classes in a row you can miss and still be at or above the limit."""
    return max(0, math.floor(attended / needed - held))


def must_attend(attended: int, held: int, needed: Fraction) -> int | None:
    """How many classes in a row you must attend to get back to the limit. None means it's impossible."""
    if attended >= needed * held:
        return 0
    return None if needed == 1 else math.ceil((needed * held - attended) / (1 - needed))


def percent(attended: int, held: int) -> float | None:
    # Round down, so 74.96 never shows up as a safe-looking 75.0
    return math.floor(Fraction(attended * 1000, held)) / 10 if held else None


def attendance() -> list[dict]:
    with database() as db:
        needed, report = limit(db), []
        for subject in subjects(db):
            attended, held = count(db, subject, now())
            if not held:
                continue
            row = {"subject": subject, "attended": attended, "held": held, "percent": percent(attended, held),
                   "limit": float(needed * 100)}
            behind = must_attend(attended, held, needed)
            if behind == 0:
                row["can_miss_next"] = can_miss(attended, held, needed)
            else:
                row["must_attend_next"] = "can't reach the limit" if behind is None else behind
            report.append(row)
    return report


def skip_check(day: date) -> list[dict]:
    """For each class on a day, what happens to your attendance if you miss it."""
    if day < now().date():
        raise Problem("That day is over. Use mark_attendance to note what you missed.")
    with database() as db:
        needed, report = limit(db), []
        notes = {(r["subject"], r["start"]): r["status"]
                 for r in db.execute("SELECT * FROM records WHERE day = ?", (day.isoformat(),))}
        classes = [c for c in classes_between(db, day, day)
                   if c["over"] > now() and notes.get((c["subject"], c["start"])) != "cancelled"]
        for subject in dict.fromkeys(c["subject"] for c in classes):
            mine = [c for c in classes if c["subject"] == subject]
            before = min(datetime.combine(day, time.fromisoformat(c["start"])) for c in mine)
            attended, held = count(db, subject, max(before, now()))
            held += len(mine)
            report.append({"subject": subject, "starts": [c["start"] for c in mine], "limit": float(needed * 100),
                           "percent_if_you_skip": percent(attended, held), "safe_to_skip": attended >= needed * held})
    return report


# ---------- marks ----------

def add_marks(subject: str, exam: str, scored: float, out_of: float, weight: float | None = None) -> str:
    weight = out_of if weight is None else weight
    if out_of <= 0 or not 0 <= scored <= out_of or not 0 < weight <= 100:
        raise Problem("Marks have to be between 0 and the maximum, and the weight between 0 and 100.")
    with database() as db:
        subject = find_subject(db, subject, may_be_new=True)
        others = db.execute("SELECT total(weight) FROM marks WHERE subject = ? AND exam != ?", (subject, exam)).fetchone()[0]
        if others + weight > 100:
            raise Problem(f"The exams in {subject} would add up to {others + weight:g} out of 100. "
                          "Set weight to how much this exam counts in the final 100.")
        db.execute("REPLACE INTO marks VALUES (?, ?, ?, ?, ?)", (subject, exam, scored, out_of, weight))
    return subject


def marks_needed(subject: str, target: float) -> dict:
    if not 0 < target <= 100:
        raise Problem("The target has to be between 0 and 100.")
    with database() as db:
        subject = find_subject(db, subject)
        rows = [dict(r) for r in db.execute("SELECT exam, scored, out_of, weight FROM marks WHERE subject = ?", (subject,))]
    earned = sum(r["scored"] / r["out_of"] * r["weight"] for r in rows)
    left = 100 - sum(r["weight"] for r in rows)
    needed = target - earned
    if needed <= 1e-9:
        verdict = "You've already reached it."
    elif needed > left + 1e-9:
        verdict = f"Out of reach. The most you can get is {earned + left:g} out of 100."
    else:
        verdict = f"You need {math.ceil(round(needed, 6) * 10) / 10:g} of the remaining {left:g} marks ({needed / left:.0%})."
    return {"subject": subject, "so_far": rows, "earned_out_of_100": round(earned, 1), "still_to_come": left,
            "target": target, "verdict": verdict}


# ---------- to-dos ----------

def add_todo(title: str, due: date | None) -> int:
    with database() as db:
        return db.execute("INSERT INTO todos (title, due) VALUES (?, ?)", (title, due and due.isoformat())).lastrowid


def todos() -> list[dict]:
    with database() as db:
        rows = db.execute("SELECT id, title, due FROM todos WHERE NOT done ORDER BY due IS NULL, due").fetchall()
    found = []
    for r in rows:
        item = {"id": r["id"], "title": r["title"]}
        if r["due"]:  # models are bad at working out weekdays, so we do it for them
            due = date.fromisoformat(r["due"])
            item |= {"due": r["due"], "weekday": DAYS[due.weekday()], "days_left": (due - now().date()).days}
        found.append(item)
    return found


def finish_todo(id: int) -> str:
    with database() as db:
        row = db.execute("UPDATE todos SET done = 1 WHERE id = ? RETURNING title", (id,)).fetchall()
    if not row:
        raise Problem(f"There's no to-do with id {id}. Use my_todos to find it.")
    return row[0]["title"]


# ---------- calendar file ----------

def write_calendar(last_day: date) -> Path:
    """Write an .ics file, which Google Calendar, Apple Calendar and Outlook can all import."""
    today = now().date()
    if last_day < today:
        raise Problem("The last day of classes has to be in the future.")

    def text(s: str) -> str:
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

    def utc(day: date, clock: str) -> str:
        return f"{datetime.combine(day, time.fromisoformat(clock)).astimezone(timezone.utc):%Y%m%dT%H%M%SZ}"

    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//my-semester//EN"]
    stamp = f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}"
    for c in timetable():
        first = today + timedelta(days=(DAYS.index(c["day"]) - today.weekday()) % 7)
        if first <= last_day:
            lines += ["BEGIN:VEVENT", f"UID:{c['day']}-{c['start'].replace(':', '')}-{c['subject'].replace(' ', '-')}@my-semester",
                      stamp, f"DTSTART:{utc(first, c['start'])}", f"DTEND:{utc(first, c['end'])}",
                      f"RRULE:FREQ=WEEKLY;UNTIL={utc(last_day, '23:59')}", f"SUMMARY:{text(c['subject'])}", "END:VEVENT"]
    for t in todos():
        if "due" in t:
            due = date.fromisoformat(t["due"])
            lines += ["BEGIN:VEVENT", f"UID:todo-{t['id']}@my-semester", stamp, f"DTSTART;VALUE=DATE:{due:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{due + timedelta(days=1):%Y%m%d}", f"SUMMARY:{text('Due: ' + t['title'])}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    file = HERE / "my-semester.ics"
    file.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8", newline="")
    return file


# ---------- starting over, and the sample semester ----------

def put_away() -> Path | None:
    """Move the saved semester aside, so nothing is ever deleted."""
    if not FILE.exists():
        return None
    old = FILE.with_name(f"{FILE.stem}-until-{now():%Y-%m-%d-%H%M%S}.db")
    FILE.rename(old)
    return old


def load_sample() -> None:
    """Fill an empty semester with invented data."""
    def rows(name):
        with open(SAMPLE / name, newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    add_classes([{"subject": r["class"], "day": r["day"], "start": time.fromisoformat(r["start"]),
                  "end": time.fromisoformat(r["end"])} for r in rows("timetable.csv")])
    yesterday = now().date() - timedelta(days=1)
    for r in rows("attendance.csv"):
        set_totals(r["class"], int(r["attended"]), int(r["held"]), yesterday)
    for r in rows("marks.csv"):
        add_marks(r["class"], r["exam"], float(r["scored"]), float(r["out_of"]))
    add_todo("Return library books", now().date() + timedelta(days=3))
