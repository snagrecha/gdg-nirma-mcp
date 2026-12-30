# Campus Assistant

[![AI Agents & MCP, the title slide of the talk](images/talk-cover.png)](https://gdgnirma.sneh.one)

Two MCP servers for college life. Connect them to an AI app such as the ChatGPT desktop app or Google Antigravity, then ask questions like "Can I skip Friday's classes?"

| | `my_semester` | `class_board` |
|---|---|---|
| **What it knows** | Your timetable, attendance, marks and to-dos | Your class's deadlines, notices and notes |
| **Who can use it** | Only you | Everyone on the class list |
| **Where it runs** | On your computer | On one computer that the class can reach |
| **Sign-in** | None. Only apps on your computer can reach it. | Yes. Everyone can read, but only the class rep can change things. |

There are two smaller things to learn from:

- `first_server`: the smallest useful MCP server, with one tool
- `agent_from_scratch`: a small AI agent in three steps. This is the only part that needs an API key.

All the sample data is invented.

The slides from the talk are at [gdgnirma.sneh.one](https://gdgnirma.sneh.one). This one shows what happens when you connect both servers and Swiggy, then ask one question:

![A Friday plan. Attendance says Maths is safe to skip, the class board says Assignment 3 is handed in on paper in Computer Networks, and Swiggy finds dinner under ₹300.](images/friday-plan.png)

## Set up

1. Install [uv](https://docs.astral.sh/uv/getting-started/installation/). It installs Python and the packages for you.
2. Download this repo and open a terminal in its folder:

   ```
   git clone https://github.com/snagrecha/gdg-nirma-mcp.git
   cd gdg-nirma-mcp
   ```

   No git? On the GitHub page, choose **Code > Download ZIP** and unzip it.
3. Run `uv sync`. It downloads the packages now, so the first start is quick.

You don't need an API key. The app brings its own model.

## Use my-semester

1. Copy the servers you want from the example file into your app's own config file. If that file already lists servers, add these next to them.

   | App | Example to copy from | Your app's config file |
   |---|---|---|
   | ChatGPT desktop app (Codex) | `chatgpt/config.example.toml` | `~/.codex/config.toml` |
   | Google Antigravity | `antigravity/mcp_config.example.json` | `~/.gemini/config/mcp_config.json` |

2. Change `/path/to/repo` to the full path of this folder. On Windows, use forward slashes: `C:/Users/you/gdg-nirma-mcp`.
3. Restart the servers. In ChatGPT, that's under Settings > MCP servers. In Antigravity, it's under Plugins > Installed > MCP Servers.

**To try it with an invented semester first,** add `"--demo"` after `"my_semester/server.py"` in the config:

```json
"run", "my_semester/server.py", "--demo"
```

The invented semester starts fresh every time, and it never touches your own data. Take `"--demo"` out when you want to use your own.

### Add your data

There's nothing to fill in. Tell the assistant:

| What | What to say |
|---|---|
| Timetable | "Add my classes", with a photo of your timetable. Check what it read before it saves. |
| Attendance so far | "I've attended 32 of 40 in Computer Networks" |
| Marks | "I got 18 out of 30 in the DBMS midterm" |
| A missed class | "I missed Maths today" |
| A holiday | "All classes were cancelled on Friday" |
| Your college's rule | "My attendance limit is 80%" (it starts at 75%) |

You only report classes you missed or that were cancelled. It counts the rest as attended. If the numbers drift from your college portal, tell it the portal's latest numbers.

Then ask:

- "Can I skip Friday's classes?"
- "Which subjects am I in trouble with?"
- "What do I need in Database Systems to finish with 60?"
- "Make a calendar file. My last day of classes is 30 April."

### Where your data goes

It's saved in `my_semester/semester.db` on your computer. Git ignores that file. To start again, rename or delete it.

The assistant's model still sees whatever you type, upload or ask about, and that model runs on the AI company's computers. Crop your name and roll number out of screenshots.

## Try the class board

Start it, and leave the terminal open:

```
uv run class_board/server.py --demo
```

In your app's config, remove the `enabled = false` or `"disabled"` line from `class-board`. Restart the MCP servers, choose **Authenticate** next to `class-board`, and sign in as one of two invented people:

1. **Asha is a student.** Ask "What's due this week?", then "Move Assignment 3 to Monday". The server refuses the second one, whatever the model says.
2. **Ravi is the class rep.** Restart the server, which signs everyone out. Sign in as Ravi and try again. Now it works.

**If the sign-in page doesn't open,** send a token yourself. This works only with `--demo`. In Antigravity:

```json
"class-board": {
  "serverUrl": "http://localhost:8000/mcp",
  "headers": { "Authorization": "Bearer demo-asha" }
}
```

In ChatGPT, add this line under `[mcp_servers.class-board]`:

```toml
http_headers = { Authorization = "Bearer demo-asha" }
```

Use `demo-ravi` to be the class rep.

`class_board/login.py` shows how signing in works, step by step. To run a board for your real class with Google sign-in, see [class_board/HOSTING.md](class_board/HOSTING.md).

## Build your own server

`first_server/server.py` is the whole idea in one short file: write a normal Python function, describe it, and put `@mcp.tool()` above it.

To try it, copy the `my-semester` entry in the config, call it `first-server`, and change the file name to `first_server/server.py`. Then ask "I've attended 32 of 40 classes. How many can I miss?"

Next, try [exercises.md](exercises.md).

## Optional: build the agent too

The app you've been using is an agent: a model, some tools and a loop. These three files build a small one, so you can see how it works. They talk to Gemini directly, so they need a key.

1. Get a free Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).
2. Copy `.env.example` to a new file called `.env`, and paste your key after `GEMINI_API_KEY=`.

Your key is like a password. Git ignores `.env`, so keep the key there and never paste it into code. On Gemini's free tier, Google can use what you send to improve its products, so don't send anything private.

| Step | Run it | What it adds |
|---|---|---|
| 1 | `uv run agent_from_scratch/01_llm.py` | Just a model. It can't see your timetable. |
| 2 | `uv run agent_from_scratch/02_agent.py` | Two tools and a loop. Now it can look things up. |
| 3 | `uv run agent_from_scratch/03_mcp_agent.py` | The same loop, using the tools of any MCP server. |

Step 3 starts `my-semester` with the invented data, and asks you before every tool call. You can point it at other servers and ask your own question:

```
uv run agent_from_scratch/03_mcp_agent.py --server http://localhost:8000/mcp "What's due this week?"
uv run agent_from_scratch/03_mcp_agent.py --server https://mcp.deepwiki.com/mcp "What is the modelcontextprotocol/python-sdk repo for?"
```

## Other people's servers

The example configs have these:

- **DeepWiki** answers questions about public GitHub repos. It needs no sign-in.
- **Himalayas** (in the Antigravity example) is a site for remote jobs. Ask it for "3 remote software internships open to students in India". It needs no sign-in to search. It offers many tools, so `"enabledTools"` switches on only the job search. Some listings are old, so check that a post is still open.
- **Swiggy Food** needs no config in ChatGPT: switch it on in the plugin list and sign in with your own account. It can place real cash-on-delivery orders that can't be cancelled, so read every request before you allow it.

Only connect to servers you trust. What a server sends back goes straight to the model.

## Common problems

| What you see | What to do |
|---|---|
| The app can't start `my-semester` | Check the path in the config, and run `uv sync` once. If it still fails, replace `"uv"` with the full path that `which uv` (Windows: `where uv`) prints. |
| `uv: command not found` | Close the terminal and open a new one. |
| The assistant does the maths itself | Say "use my-semester". |
| `Something is already running on port 8000` | Stop the other program, or add `--port 8001` and change the address in the config too. |
| `class-board` can't connect | Check that its terminal is still open. After a restart, you have to sign in again. |
| `No Gemini key found` | Only `agent_from_scratch` needs one. Check that the file is called `.env`, not `.env.txt`, and sits next to this README. |
| `Gemini error 400` or `403` | Copy the key again from AI Studio, with no spaces or quotes. |
| `Gemini error 404` | The model name has changed. Pick a current one from the [model list](https://ai.google.dev/gemini-api/docs/models) and put it in `.env`. |
| `Gemini error 429` | You've hit the free limit. Wait a minute. If it keeps happening, today's quota is used up. |
| `No module named 'mcp.server.fastmcp'` | You're following an older tutorial. In version 2 of the MCP SDK, `FastMCP` became `MCPServer`: `from mcp.server import MCPServer`. |

## Good to know

- One class on the timetable counts as one, however long it is. If your college counts a two-hour lab as two, add it as two one-hour classes.
- To-dos don't send reminders. Export them to your calendar for that.
- `start_new_semester` asks you a yes or no question first. If your app can't show one, it changes nothing and tells you how to do it yourself.
- Run the tests with `uv run pytest`.
- The from-scratch agent uses Gemini's `generate_content`. Google still supports it, but its newest docs lead with the Interactions API, so examples there look different.

## Learn more

- [MCP documentation](https://modelcontextprotocol.io)
- [MCP Python SDK](https://py.sdk.modelcontextprotocol.io)
- [How sign-in works in MCP](https://modelcontextprotocol.io/specification/latest/basic/authorization)
- [MCP in the ChatGPT desktop app and Codex](https://learn.chatgpt.com/docs/extend/mcp)
- [MCP in Antigravity](https://antigravity.google/docs/mcp)
- [Gemini function calling](https://ai.google.dev/gemini-api/docs/function-calling)
