"""Checks that the right people get in, and that only the class rep can change things."""
import asyncio
import base64
import hashlib
import importlib
import json
import re
import socket
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from mcp import Client
from mcp.client.oauth import BearerAuth, BrowserAuth

FOLDER = Path(__file__).parent.parent / "class_board"
CALLBACK = "https://app.example/callback"
VERIFIER = "v" * 50


def start(monkeypatch, folder, *flags, **settings):
    """Start a class board on a free port, with its files in a temporary folder."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    names = ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "CLASS_REPS", "CLASS_MEMBERS")
    for name in names:
        monkeypatch.setenv(name, settings.get(name, ""))
    monkeypatch.setenv("BOARD_DATA", str(folder))
    monkeypatch.setenv("BOARD_URL", f"http://localhost:{port}")
    monkeypatch.setattr(sys, "argv", ["server.py", "--port", str(port), *flags])
    monkeypatch.syspath_prepend(str(FOLDER))
    for name in ("server", "login"):
        sys.modules.pop(name, None)
    server = importlib.import_module("server")
    threading.Thread(target=server.main, daemon=True).start()
    for _ in range(100):
        try:
            httpx2.get(server.URL)
            return server
        except httpx2.TransportError:
            time.sleep(0.05)
    raise RuntimeError("The board didn't start")


@pytest.fixture
def demo(monkeypatch, tmp_path):
    return start(monkeypatch, tmp_path, "--demo")


@pytest.fixture
def real(monkeypatch, tmp_path):
    """Google mode. `real.google` is what our pretend Google says about whoever signs in."""
    server = start(monkeypatch, tmp_path, GOOGLE_CLIENT_ID="id", GOOGLE_CLIENT_SECRET="secret",
                   CLASS_REPS="rep@gmail.com", CLASS_MEMBERS="friend@gmail.com, @college.edu")
    server.google_says = {}

    def pretend_google(request):
        if request.url.path == "/token":
            sent = parse_qs(request.content.decode())
            assert sent["client_secret"] == ["secret"] and sent["redirect_uri"] == [server.URL + "/google"]
            return httpx2.Response(200, json={"access_token": "google-token"})
        assert request.headers["authorization"] == "Bearer google-token"
        return httpx2.Response(200, json=server.google_says)

    class Web(httpx2.AsyncClient):
        def __init__(self):
            super().__init__(transport=httpx2.MockTransport(pretend_google))

    fake = type("fake", (), {"AsyncClient": Web})
    monkeypatch.setattr(sys.modules["login"], "httpx2", fake)
    return server


# ---------- a pretend app and browser, step by step ----------

def register(server, uri=CALLBACK):
    return httpx2.post(server.URL + "/register", json={
        "client_name": "<b>App</b>", "redirect_uris": [uri], "token_endpoint_auth_method": "none"})


def open_sign_in(server, browser):
    app_id = register(server).json()["client_id"]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
    page = browser.get(server.URL + "/authorize", follow_redirects=True, params={
        "client_id": app_id, "redirect_uri": CALLBACK, "response_type": "code", "code_challenge": challenge,
        "code_challenge_method": "S256", "state": "xyz", "resource": server.URL + "/mcp"})
    return app_id, page, re.search(r"name=visit value='([^']+)'", page.text)[1]


def get_token(server, app_id, code):
    return httpx2.post(server.URL + "/token", data={"grant_type": "authorization_code", "code": code, "client_id": app_id,
                                                    "redirect_uri": CALLBACK, "code_verifier": VERIFIER})


def google_sign_in(server, **says):
    """Go through the whole sign-in. Returns (app id, last browser response)."""
    server.google_says = {"email_verified": True, **says}
    with httpx2.Client() as browser:
        app_id, _, visit = open_sign_in(server, browser)
        to_google = browser.post(server.URL + "/login", data={"visit": visit, "person": "google"})
        assert urlsplit(to_google.headers["location"]).netloc == "accounts.google.com"
        return app_id, browser.get(server.URL + "/google", params={"state": visit, "code": "google-code"})


def code_from(reply):
    sent = parse_qs(urlsplit(reply.headers["location"]).query)
    assert reply.headers["location"].startswith(CALLBACK) and sent["state"] == ["xyz"]
    return sent["code"][0]


def use(server, auth, tool, **args):
    async def go():
        async with Client(server.URL + "/mcp", auth=auth) as client:
            reply = await client.call_tool(tool, args)
            return reply.is_error, " ".join(c.text for c in reply.content)
    return asyncio.run(go())


def knock(server, token=None, **headers):
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx2.post(server.URL + "/mcp", json={}, headers=headers).status_code


# ---------- the demo login ----------

def test_no_token_or_a_made_up_token_is_refused(demo):
    assert knock(demo) == 401 and knock(demo, "made-up") == 401 and knock(demo, "demo-nobody") == 401


@pytest.mark.parametrize("person, allowed", [("Asha", False), ("Ravi", True)])
def test_a_real_client_can_sign_in(demo, person, allowed):
    async def click(url):
        async def browser():
            async with httpx2.AsyncClient(follow_redirects=True) as web:
                page = await web.get(url)
                visit = re.search(r"name=visit value='([^']+)'", page.text)[1]
                await web.post(demo.URL + "/login", data={"visit": visit, "person": person})
        click.task = asyncio.create_task(browser())

    auth = BrowserAuth("Test", open_url=click)
    failed, text = use(demo, auth, "move_class_deadline", id=1, new_due="2027-01-04")
    assert failed is not allowed
    assert ("Only the class rep" in text) is not allowed


def test_every_tool_that_changes_the_board_refuses_a_student(demo):
    changes = {"add_class_deadline": {"title": "x", "subject": "y", "due": "2027-01-04"},
               "move_class_deadline": {"id": 1, "new_due": "2027-01-04"}, "post_notice": {"title": "x"},
               "share_notes": {"title": "x", "subject": "y", "link": "https://x.example"}, "remove_from_board": {"id": 1}}
    everyone = {"who_am_i", "class_deadlines", "class_notices", "class_notes"}
    assert {t.name for t in asyncio.run(demo.mcp.list_tools())} == everyone | set(changes)
    before = use(demo, BearerAuth("demo-asha"), "class_deadlines")
    for tool, args in changes.items():
        failed, text = use(demo, BearerAuth("demo-asha"), tool, **args)
        assert failed and "Only the class rep" in text
    assert use(demo, BearerAuth("demo-asha"), "class_deadlines") == before
    for tool, args in changes.items():
        assert not use(demo, BearerAuth("demo-ravi"), tool, **args)[0]


def test_only_safe_return_addresses_can_register(demo):
    assert register(demo).status_code == 201 and register(demo, "http://localhost:3000/x").status_code == 201
    for bad in ("http://evil.example/x", "javascript:alert(1)"):
        assert register(demo, bad).status_code == 400


def test_app_names_cannot_add_html_to_our_page(demo):
    with httpx2.Client() as browser:
        _, page, _ = open_sign_in(demo, browser)
    assert "&lt;b&gt;App" in page.text and "<b>App" not in page.text and "app.example" in page.text


# ---------- signing in with Google ----------

@pytest.mark.parametrize("says", [{"email": "Rep@gmail.com"}, {"email": "friend@gmail.com"},
                                  {"email": "someone@college.edu", "hd": "college.edu"}])
def test_people_on_the_list_get_in(real, says):
    app_id, reply = google_sign_in(real, **says)
    token = get_token(real, app_id, code_from(reply)).json()["access_token"]
    _, text = use(real, BearerAuth(token), "who_am_i")
    assert json.loads(text)["can_change_the_board"] is (says["email"] == "Rep@gmail.com")


@pytest.mark.parametrize("says", [
    {"email": "stranger@gmail.com"}, {"email": "rep@gmail.com", "email_verified": False}, {},
    {"email": "someone@college.edu"}, {"email": "someone@college.edu", "hd": "evil.example"}])
def test_everyone_else_stays_out(real, says):
    assert google_sign_in(real, **says)[1].status_code == 403


def test_demo_shortcuts_are_off_in_google_mode(real):
    assert knock(real, "demo-ravi") == 401
    with httpx2.Client() as browser:
        _, _, visit = open_sign_in(real, browser)
        reply = browser.post(real.URL + "/login", data={"visit": visit, "person": "Ravi"})
    assert "accounts.google.com" in reply.headers["location"]


def test_a_link_opened_in_another_browser_does_not_work(real):
    """Otherwise someone could send you a half-finished sign-in and get in as you."""
    with httpx2.Client() as attacker, httpx2.Client() as victim:
        _, _, visit = open_sign_in(real, attacker)
        assert victim.post(real.URL + "/login", data={"visit": visit, "person": "google"}).status_code == 400
        assert victim.get(real.URL + "/google", params={"state": visit, "code": "c"}).status_code == 400


def test_codes_and_refresh_tokens_work_once(real):
    app_id, reply = google_sign_in(real, email="friend@gmail.com")
    first = get_token(real, app_id, code_from(reply))
    assert first.status_code == 200 and get_token(real, app_id, code_from(reply)).status_code == 400
    renew = {"grant_type": "refresh_token", "refresh_token": first.json()["refresh_token"], "client_id": app_id}
    second = httpx2.post(real.URL + "/token", data=renew)
    assert second.status_code == 200 and httpx2.post(real.URL + "/token", data=renew).status_code == 400
    assert knock(real, second.json()["access_token"]) != 401


def test_a_removed_person_is_out_at_once(real, monkeypatch):
    app_id, reply = google_sign_in(real, email="friend@gmail.com")
    token = get_token(real, app_id, code_from(reply)).json()["access_token"]
    assert knock(real, token) not in (401, 403)
    monkeypatch.setenv("CLASS_MEMBERS", "")
    assert knock(real, token) == 403


def test_tokens_for_another_server_are_refused(real):
    token = real.login.give_tokens("app", "rep@gmail.com", "https://other.example/mcp").access_token
    assert knock(real, token) == 401


def test_other_host_names_and_websites_are_refused(real):
    token = real.login.give_tokens("app", "rep@gmail.com", real.URL + "/mcp").access_token
    assert knock(real, token, Host="evil.example") == 421
    assert knock(real, token, Origin="https://evil.example") == 403


def test_no_usable_token_is_saved(real, tmp_path):
    tokens = real.login.give_tokens("app", "rep@gmail.com", real.URL + "/mcp")
    saved = (tmp_path / "logins.db").read_bytes()
    assert tokens.access_token.encode() not in saved and tokens.refresh_token.encode() not in saved


def test_it_will_not_start_half_set_up(monkeypatch, tmp_path):
    with pytest.raises(SystemExit, match="HOSTING.md"):
        start(monkeypatch, tmp_path, CLASS_REPS="rep@gmail.com")


def test_it_will_not_run_without_https(monkeypatch, tmp_path):
    monkeypatch.setenv("BOARD_URL", "http://board.example")
    for name, value in {"GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "s", "CLASS_REPS": "rep@gmail.com"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(sys, "argv", ["server.py"])
    monkeypatch.syspath_prepend(str(FOLDER))
    for name in ("server", "login"):
        sys.modules.pop(name, None)
    with pytest.raises(SystemExit, match="https"):
        importlib.import_module("server")
