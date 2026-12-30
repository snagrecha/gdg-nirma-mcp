"""Checks for the attendance and marks maths. Run them with: uv run pytest"""
import sys
from datetime import date, datetime, time, timedelta
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "my_semester"))
import semester

L = Fraction(3, 4)
MON = date(2027, 1, 4)


@pytest.fixture(autouse=True)
def clock(tmp_path, monkeypatch):
    """Start every test on Monday 4 January 2027 at 8 am, with an empty semester."""
    moment = {"now": datetime(2027, 1, 4, 8)}
    monkeypatch.setattr(semester, "FILE", tmp_path / "semester.db")
    monkeypatch.setattr(semester, "HERE", tmp_path)
    monkeypatch.setattr(semester, "now", lambda: moment["now"])
    return moment


def maths(day="Monday", start="09:00", end="10:00", subject="Maths"):
    return {"subject": subject, "day": day, "start": time.fromisoformat(start), "end": time.fromisoformat(end)}


def row(subject="Maths"):
    return next(r for r in semester.attendance() if r["subject"] == subject)


def test_skip_maths_matches_brute_force():
    for needed in (Fraction(65, 100), L, Fraction(80, 100)):
        for held in range(1, 61):
            for attended in range(held + 1):
                n = 0
                while Fraction(attended, held + n + 1) >= needed:
                    n += 1
                assert semester.can_miss(attended, held, needed) == n
                m = 0
                while Fraction(attended + m, held + m) < needed:
                    m += 1
                assert semester.must_attend(attended, held, needed) == m


def test_the_example_from_the_talk():
    assert semester.can_miss(32, 40, L) == 2
    assert semester.percent(32, 43) == 74.4


def test_a_100_percent_limit():
    assert semester.can_miss(10, 10, Fraction(1)) == 0
    assert semester.must_attend(9, 10, Fraction(1)) is None


def test_percent_never_rounds_up_to_the_limit():
    assert semester.percent(2999, 4000) == 74.9


def test_classes_count_as_attended_once_they_end(clock):
    semester.add_classes([maths()])
    assert semester.attendance() == []
    clock["now"] = datetime(2027, 1, 4, 9, 30)
    assert semester.attendance() == []
    clock["now"] = datetime(2027, 1, 18, 10)
    assert (row()["attended"], row()["held"]) == (3, 3)


def test_missed_cancelled_extra_and_undo(clock):
    semester.add_classes([maths()])
    clock["now"] = datetime(2027, 1, 18, 12)
    semester.record("missed", MON, "maths")
    assert (row()["attended"], row()["held"]) == (2, 3)
    semester.record("cancelled", MON, "Maths")
    assert (row()["attended"], row()["held"]) == (2, 2)
    semester.record("extra", date(2027, 1, 6), "Maths")
    assert (row()["attended"], row()["held"]) == (3, 3)
    semester.record("attended", MON, "Maths")
    assert (row()["attended"], row()["held"]) == (4, 4)


def test_college_totals_are_the_starting_point(clock):
    semester.add_classes([maths()])
    clock["now"] = datetime(2027, 1, 4, 12)
    semester.set_totals("Maths", 32, 40)
    assert (row()["attended"], row()["held"]) == (32, 40)
    with pytest.raises(semester.Problem, match="already part"):
        semester.record("missed", MON, "Maths")
    clock["now"] = datetime(2027, 1, 11, 12)
    assert (row()["attended"], row()["held"]) == (33, 41)


def test_new_timetable_keeps_the_past(clock):
    semester.add_classes([maths()])
    clock["now"] = datetime(2027, 1, 12, 8)  # Tuesday, after two Mondays
    semester.add_classes([maths("Wednesday")], replace=True)
    assert (row()["attended"], row()["held"]) == (2, 2)
    clock["now"] = datetime(2027, 1, 18, 12)  # a Wednesday and a Monday later
    assert (row()["attended"], row()["held"]) == (3, 3)
    assert [c["day"] for c in semester.timetable()] == ["Wednesday"]


def test_adding_the_same_class_twice_does_nothing():
    assert semester.add_classes([maths(), maths(subject="MATHS")]) == 1
    assert semester.add_classes([maths()]) == 0


def test_afternoon_times_written_as_2_00_are_caught():
    with pytest.raises(semester.Problem, match="14:00"):
        semester.add_classes([maths(start="02:00", end="03:00")])


def test_skip_check(clock):
    semester.add_classes([maths(), maths("Friday"), maths("Friday", "14:00", "15:00"), maths("Friday", subject="DBMS")])
    semester.set_totals("Maths", 30, 40)
    semester.set_totals("DBMS", 39, 40)
    found = {r["subject"]: r for r in semester.skip_check(date(2027, 1, 8))}
    # Monday's class is attended first: 31 of 41. Then two are missed on Friday: 31 of 43.
    assert found["Maths"]["percent_if_you_skip"] == 72.0 and not found["Maths"]["safe_to_skip"]
    assert found["DBMS"]["safe_to_skip"]
    semester.record("cancelled", date(2027, 1, 8), "DBMS")
    assert [r["subject"] for r in semester.skip_check(date(2027, 1, 8))] == ["Maths"]
    with pytest.raises(semester.Problem):
        semester.skip_check(date(2027, 1, 3))


def test_exactly_at_the_limit_is_safe():
    semester.add_classes([maths()])
    semester.set_totals("Maths", 33, 43)
    assert semester.skip_check(MON)[0] == {"subject": "Maths", "starts": ["09:00"], "limit": 75.0,
                                           "percent_if_you_skip": 75.0, "safe_to_skip": True}


def test_limit_can_change():
    semester.set_totals("Maths", 28, 40)
    assert row()["must_attend_next"] == 8
    semester.set_limit(65)
    assert row()["can_miss_next"] == 3


def test_marks_needed():
    semester.add_marks("DBMS", "Midterm", 18, 30)
    assert "42 of the remaining 70" in semester.marks_needed("dbms", 60)["verdict"]
    assert "already" in semester.marks_needed("DBMS", 18)["verdict"]
    assert "most you can get is 88" in semester.marks_needed("DBMS", 90)["verdict"]
    with pytest.raises(semester.Problem, match="add up to 110"):
        semester.add_marks("DBMS", "Final", 50, 80)


def test_unknown_subject_lists_the_real_ones():
    semester.add_classes([maths()])
    with pytest.raises(semester.Problem, match="Your subjects: Maths"):
        semester.set_totals("Physics", 1, 2)


def test_calendar(clock):
    semester.add_classes([maths("Wednesday", subject="Networks, Lab")])
    semester.add_todo("Pay fees", date(2027, 1, 9))
    text = semester.write_calendar(date(2027, 4, 30)).read_bytes().decode()
    start = datetime(2027, 1, 6, 9).astimezone().astimezone(tz=__import__("datetime").timezone.utc)
    assert f"DTSTART:{start:%Y%m%dT%H%M%SZ}\r\n" in text
    assert "SUMMARY:Networks\\, Lab" in text and "DTSTART;VALUE=DATE:20270109" in text
    assert text.count("BEGIN:VEVENT") == text.count("END:VEVENT") == 2


def test_put_away_keeps_the_old_file():
    semester.add_todo("Old", None)
    old = semester.put_away()
    assert old.exists() and semester.todos() == []


def test_sample_semester_loads_on_any_weekday(clock):
    for n in range(7):
        clock["now"] = datetime(2027, 1, 4, 13) + timedelta(days=n)
        semester.FILE.unlink(missing_ok=True)
        semester.load_sample()
        assert len(semester.timetable()) == 12 and len(semester.attendance()) == 8
        friday = MON + timedelta(days=4 if n <= 4 else 11)
        assert all(r["safe_to_skip"] for r in semester.skip_check(friday)) or n == 4
