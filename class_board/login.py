"""Who are you, and what may you do? The sign-in half of the class board.

An app such as Antigravity can't just walk in. It goes through these steps, called OAuth:
  1. The app introduces itself, and gets an ID.            register_client
  2. It sends you to our sign-in page in your browser.     authorize
  3. You sign in. The browser takes a one-time code back.  finish
  4. The app swaps the code for a token.                   exchange_authorization_code
  5. It shows the token with every request.                load_access_token

The app never sees your password. The MCP library runs the web addresses for these
steps and checks each request. This file decides what happens at each step.
"""
import hashlib
import json
import secrets
import sqlite3
import time
from contextlib import contextmanager
from html import escape
from urllib.parse import urlencode, urlsplit

import httpx2
from mcp.server.auth.provider import (
    AccessToken, AuthorizationCode, AuthorizationParams, OAuthAuthorizationServerProvider,
    RefreshToken, RegistrationError, TokenError, construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

READ, WRITE = "board:read", "board:write"
MINUTE, HOUR, DAY = 60, 3600, 86400
NEVER = 10**11


def new_secret() -> str:
    return secrets.token_urlsafe(32)


class Login(OAuthAuthorizationServerProvider):
    def __init__(self, url, file, find_role, demo_people=None, google=None):
        self.url, self.file = url, str(file)
        self.find_role = find_role  # sign-in name -> "student", "rep" or None
        self.demo_people = demo_people or {}  # name -> role, for the demo login
        self.google = google  # {"id": ..., "secret": ...}, or None for the demo login
        with self.db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS kept "
                       "(kind TEXT, key TEXT, value TEXT, expires REAL, PRIMARY KEY (kind, key))")
            db.execute("DELETE FROM kept WHERE expires < ?", (time.time(),))

    # ---------- a small store. Secrets are saved as hashes, so a leaked file holds no usable token ----------

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.file)
        try:
            with db:  # saves the changes, or undoes them if something fails
                yield db
        finally:
            db.close()

    def keep(self, kind: str, secret: str, value: dict, seconds: float) -> None:
        with self.db() as db:
            db.execute("REPLACE INTO kept VALUES (?, ?, ?, ?)",
                       (kind, hashlib.sha256(secret.encode()).hexdigest(), json.dumps(value), time.time() + seconds))

    def find(self, kind: str, secret: str) -> dict | None:
        with self.db() as db:
            row = db.execute("SELECT value FROM kept WHERE kind = ? AND key = ? AND expires > ?",
                             (kind, hashlib.sha256(secret.encode()).hexdigest(), time.time())).fetchone()
        return json.loads(row[0]) if row else None

    def take(self, kind: str, secret: str) -> dict | None:
        """Find it and remove it, so it only works once."""
        with self.db() as db:
            row = db.execute("DELETE FROM kept WHERE kind = ? AND key = ? AND expires > ? RETURNING value",
                             (kind, hashlib.sha256(secret.encode()).hexdigest(), time.time())).fetchall()
        return json.loads(row[0][0]) if row else None

    def sign_everyone_out(self) -> None:
        with self.db() as db:
            db.execute("DELETE FROM kept WHERE kind != 'app'")

    # ---------- step 1: an app introduces itself ----------

    async def register_client(self, app: OAuthClientInformationFull) -> None:
        for uri in app.redirect_uris or []:
            here = uri.scheme == "http" and uri.host in ("localhost", "127.0.0.1", "[::1]")
            if uri.scheme != "https" and not here:
                raise RegistrationError("invalid_redirect_uri", "Use https, or http on this computer.")
        self.keep("app", app.client_id, app.model_dump(mode="json"), NEVER)

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        app = self.find("app", client_id)
        return OAuthClientInformationFull.model_validate(app) if app else None

    # ---------- step 2: send the person to our sign-in page ----------

    async def authorize(self, app: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        visit = new_secret()
        self.keep("visit", visit, {"app_id": app.client_id, "app_name": app.client_name or "An app",
                                   "params": params.model_dump(mode="json")}, 10 * MINUTE)
        return f"{self.url}/login?{urlencode({'visit': visit})}"

    async def page(self, request: Request) -> Response:
        """Show who is asking and where you'll be sent, so nobody can sign in for you by surprise."""
        visit = request.query_params.get("visit", "")
        found = self.find("visit", visit)
        if not found:
            return message("This sign-in link has expired", "Go back to your app and start again.", 400)
        place = urlsplit(found["params"]["redirect_uri"]).netloc
        if self.google:
            buttons = "<button name=person value=google>Continue with Google</button>"
            note = "Only people on the class list can get in."
        else:
            buttons = "".join(f"<button name=person value='{escape(name)}'>{escape(name)} <small>{role_name(role)}</small></button>"
                              for name, role in self.demo_people.items())
            note = "This is the demo login. It has no passwords, so it only works on this computer."
        page = message("Sign in to the class board",
                       f"<b>{escape(found['app_name'])}</b> wants to use the class board as you. "
                       f"After you sign in, you'll go back to <b>{escape(place)}</b>.", extra=
                       f"<form method=post action=/login><input type=hidden name=visit value='{escape(visit)}'>{buttons}</form>"
                       f"<p class=note>{note} If you didn't start this, close the page.</p>")
        # Remember which browser opened this page. Steps 3 and 4 only work in the same browser.
        page.set_cookie("visit", visit, max_age=10 * MINUTE, httponly=True, samesite="lax",
                        secure=self.url.startswith("https"))
        return page

    # ---------- step 3: the person signs in ----------

    async def submit(self, request: Request) -> Response:
        form = await request.form()
        visit, person = str(form.get("visit", "")), str(form.get("person", ""))
        if not self.same_browser(request, visit):
            return message("That didn't work", "Go back to your app and start again.", 400)
        if self.google:
            return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
                "client_id": self.google["id"], "redirect_uri": f"{self.url}/google", "response_type": "code",
                "scope": "openid email", "state": visit, "prompt": "select_account"}), 303)
        if person not in self.demo_people:
            return message("That didn't work", "Pick one of the names on the page.", 400)
        return self.finish(visit, person)

    async def back_from_google(self, request: Request) -> Response:
        """Google sends a code of its own. We swap it for the person's email address."""
        visit = request.query_params.get("state", "")
        code = request.query_params.get("code")
        if not (code and self.same_browser(request, visit)):
            return message("Google sign-in didn't finish", "Go back to your app and start again.", 400)
        async with httpx2.AsyncClient() as web:
            reply = await web.post("https://oauth2.googleapis.com/token", data={
                "code": code, "client_id": self.google["id"], "client_secret": self.google["secret"],
                "redirect_uri": f"{self.url}/google", "grant_type": "authorization_code"})
            reply.raise_for_status()
            who = await web.get("https://openidconnect.googleapis.com/v1/userinfo",
                                headers={"Authorization": f"Bearer {reply.json()['access_token']}"})
            who.raise_for_status()
        email, domain = who.json().get("email", "").lower(), who.json().get("hd", "").lower()
        # An address alone proves nothing. Google vouches for Gmail, and for a college whose accounts
        # it runs, which it reports as "hd" (hosted domain).
        vouched = email.endswith("@gmail.com") or (domain and email.endswith("@" + domain))
        if not (vouched and str(who.json().get("email_verified")).lower() == "true" and self.find_role(email)):
            return message("You're not on the class list", "Ask your class rep to add you. Use Gmail or your "
                           "college's Google account.", 403)
        return self.finish(visit, email)

    def same_browser(self, request: Request, visit: str) -> bool:
        return bool(visit) and secrets.compare_digest(request.cookies.get("visit", ""), visit)

    def finish(self, visit: str, person: str) -> Response:
        """Send the browser back to the app with a one-time code."""
        found = self.take("visit", visit)
        if not found:
            return message("This sign-in link has expired", "Go back to your app and start again.", 400)
        params, code = AuthorizationParams.model_validate(found["params"]), new_secret()
        self.keep("code", code, AuthorizationCode(
            code=code, scopes=self.allowed(person), expires_at=time.time() + 5 * MINUTE, client_id=found["app_id"],
            code_challenge=params.code_challenge, redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource, subject=person).model_dump(mode="json", exclude={"code"}), 5 * MINUTE)
        return RedirectResponse(construct_redirect_uri(str(params.redirect_uri), code=code, state=params.state), 303)

    # ---------- step 4: swap the code for a token ----------

    async def load_authorization_code(self, app, code: str) -> AuthorizationCode | None:
        found = self.find("code", code)
        return AuthorizationCode(code=code, **found) if found and found["client_id"] == app.client_id else None

    async def exchange_authorization_code(self, app, code: AuthorizationCode) -> OAuthToken:
        found = self.take("code", code.code)
        return self.give_tokens(app.client_id, code.subject, code.resource) if found else self.refuse()

    async def load_refresh_token(self, app, token: str) -> RefreshToken | None:
        found = self.find("refresh", token)
        return RefreshToken(token=token, **found) if found and found["client_id"] == app.client_id else None

    async def exchange_refresh_token(self, app, token: RefreshToken, scopes: list[str]) -> OAuthToken:
        found = self.take("refresh", token.token)
        return self.give_tokens(app.client_id, token.subject, token.resource) if found else self.refuse()

    def refuse(self):
        raise TokenError("invalid_grant", "This was already used. Sign in again.")

    def give_tokens(self, app_id: str, person: str, resource: str | None) -> OAuthToken:
        access, refresh = new_secret(), new_secret()
        about = {"client_id": app_id, "subject": person, "resource": resource}
        self.keep("access", access, about, HOUR)
        self.keep("refresh", refresh, {**about, "scopes": self.allowed(person)}, 30 * DAY)
        return OAuthToken(access_token=access, refresh_token=refresh, expires_in=HOUR,
                          scope=" ".join(self.allowed(person)))

    # ---------- step 5: check the token on every request ----------

    def allowed(self, person: str) -> list[str]:
        """What this person may do right now. This is the whole permission system."""
        return {"rep": [READ, WRITE], "student": [READ]}.get(self.find_role(person), [])

    async def load_access_token(self, token: str) -> AccessToken | None:
        found = self.find("access", token) or self.demo_token(token)
        # Looking up the role again means a removed person is out at once, not when the token runs out.
        return AccessToken(token=token, scopes=self.allowed(found["subject"]), **found) if found else None

    def demo_token(self, token: str) -> dict | None:
        """For apps that can't show a sign-in page: demo-asha and demo-ravi. Demo login only."""
        for name in self.demo_people if not self.google else ():
            if token == f"demo-{name.lower()}":
                return {"client_id": "demo", "subject": name, "resource": f"{self.url}/mcp"}
        return None

    async def revoke_token(self, token) -> None:
        self.take("access", token.token)
        self.take("refresh", token.token)


# ---------- the look of the pages ----------

def role_name(role: str) -> str:
    return {"rep": "class rep"}.get(role, role)


def message(title: str, text: str, status: int = 200, extra: str = "") -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html><html lang=en><meta charset=utf-8><title>{title}</title>
<meta name=viewport content="width=device-width, initial-scale=1">
<style>
body {{ font: 18px/1.5 system-ui, sans-serif; background: #f3f5fa; color: #1b2440; display: grid; place-items: center; min-height: 95vh; margin: 0 16px }}
main {{ background: #fff; padding: 32px; border-radius: 16px; max-width: 26em; box-shadow: 0 8px 30px #1b244022 }}
h1 {{ font-size: 1.5em; margin: 0 0 .4em }}
button {{ display: block; width: 100%; margin: 12px 0; padding: 14px; font: inherit; font-weight: 600; color: #fff; background: #2f4bd8; border: 0; border-radius: 10px; cursor: pointer }}
button:hover {{ background: #2239ad }} button small {{ font-weight: 400 }} .note {{ font-size: .85em; color: #56607c }}
</style><main><h1>{title}</h1><p>{text}</p>{extra}</main></html>""", status,
                        headers={"X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
