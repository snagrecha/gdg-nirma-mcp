# Run a board for your real class

You need one computer that stays on, a web address that starts with `https://`, and a Google account. People sign in with Google, so the board never sees anyone's password.

**Ask your class first.** You'll be storing their email addresses.

## 1. Get a web address

Put this repo on any host that can run Python and keep files between restarts. The board and the sign-ins are saved in files, so a host that wipes its disk will lose them. Your host gives you an address, such as `https://our-class.example.com`.

To test it on your own computer first, use `http://localhost:8000` as the address.

## 2. Set up Google sign-in

1. Open the [Clients page](https://console.developers.google.com/auth/clients) in Google Cloud. Create a project if it asks for one.
2. Choose **Create client**, then **Web application**.
3. Under the redirect URIs, add your address followed by `/google`, such as `https://our-class.example.com/google`. It has to match exactly.
4. Create it, then copy the client ID and the client secret. Google shows the secret only once.

The board asks Google only for each person's email address.

## 3. Fill in the settings

Copy `.env.example` to `.env` and fill in the class board part:

```
BOARD_URL=https://our-class.example.com
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
CLASS_REPS=rep@gmail.com
CLASS_MEMBERS=friend1@gmail.com, friend2@gmail.com
```

- **Reps** can change the board. **Members** can only read it.
- `@college.edu` in `CLASS_MEMBERS` lets in everyone at your college. It works only if Google runs your college's email.
- Other addresses, such as Outlook, can't sign in, because Google can't vouch for who owns them today.

Never share the client secret or upload `.env`.

## 4. Start it

```
uv run class_board/server.py
```

It listens on port 8000. If your host sets a `PORT`, it uses that. To save the files somewhere else, such as a disk your host keeps, put that folder in `BOARD_DATA`.

Open your address in a browser. You should see "The class board is running".

## 5. Tell your class

Everyone adds this to their AI app, then signs in:

```json
"class-board": {
  "serverUrl": "https://our-class.example.com/mcp"
}
```

## Looking after it

- **Someone left the class?** Take them off the list and restart. Their access stops right away, even if they're signed in.
- **Sign everyone out:** stop the server and delete `logins.db`.
- **Back up** `board.db`. It's the whole board.
- Don't put anything private on it, such as marks or phone numbers. Everyone on the list can read everything, and so can the AI models they use.
