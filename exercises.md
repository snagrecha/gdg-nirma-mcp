# Exercises

Do these in order. Each one is a small change to code you already have. Only the last one needs an API key.

## 1. Add a tool to your first server

In `first_server/server.py`, add a tool called `days_until(day)` that returns how many days are left until a date.

- Write it as a normal function, with a docstring and type hints. The model reads both.
- Put `@mcp.tool()` above it, then refresh the server in your AI app.
- Ask: "How many days until 26 January 2027?"

**Check:** the app shows that it called `days_until`.

**Then try:** make the docstring vague, such as "Does date things." Does the model still pick the right tool?

## 2. Teach my-semester something new

Add something you'd use yourself: the mess menu, bus timings, library due dates or money friends owe you.

- Put the saving and the maths in `my_semester/semester.py`, and a short tool in `my_semester/server.py`.
- Add a test in `tests/test_semester.py`, and run `uv run pytest`.

**Then try:** add a resource with a blank in its address, so an app can read one day's classes:

```python
@mcp.resource("semester://timetable/{day}")
def classes_on(day: str) -> str:
    """The classes on one day."""
    ...
```

## 3. Add a new role to the class board

The class now has a notes team. They can share notes, but they can't move deadlines.

- In `class_board/login.py`, add a permission called `board:notes` and a role that has it. Look for `allowed`.
- In `class_board/server.py`, let `share_notes` accept either permission, and add an invented person with the new role. Look for `rep_only` and `DEMO_PEOPLE`.

**Check:** the new person can share notes, but gets refused when they try to move a deadline. Asha still can't do either.

**Think about:** why does the server check this, when you could just tell the model "only the class rep may move deadlines"?

## 4. Run a board for your real class

Follow [class_board/HOSTING.md](class_board/HOSTING.md). Start with two or three friends on the list.

## 5. Connect the small agent to two servers

This one needs a Gemini key. Change `agent_from_scratch/03_mcp_agent.py` so it uses `my-semester` and the class board together. You'll need to join the two tool lists, and remember which server each tool came from.

**Check:** ask "Can I skip Friday's classes?" The answer should use your attendance and the class deadlines.
