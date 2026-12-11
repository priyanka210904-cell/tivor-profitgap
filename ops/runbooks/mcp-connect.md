# Connect Claude Code to Tivor (local dev, about 10 minutes)

For every developer on the team. Local only: the MCP server runs on your laptop with dev sign-in tokens
(PROGRESS.md D11). Staging uses WorkOS sign-in instead; the steps after "connect" stay the same.

## 1. Once per laptop (5 minutes)

```powershell
cd C:\Projects\Altiq\Tivor\tivor-profitgap
python app.py setup        # .venv and libraries
python app.py db           # Postgres in Docker (open Docker Desktop first)
python app.py migrate
python app.py seed
```

`.env` needs `DATABASE_URL` and `DEV_JWT_SECRET` (`python app.py init-env` makes it and fills the secret).

Avast (or similar antivirus) breaks plain-HTTP localhost traffic: add the exception `http://127.0.0.1/*` and always
use `127.0.0.1`, never `localhost`.

## 2. Each working day (2 minutes)

```powershell
python app.py mcp                 # MCP server on http://127.0.0.1:8001/mcp (leave it running)
python app.py orchestrator        # job engine, in a second window (optional for tool work)
```

If a change does not show up, an old server may still hold port 8001: stop it (`netstat -ano | findstr :8001`,
then end that process) and start again. Do not use `--reload` on Windows.

## 3. Your Claude Code work folder (3 minutes)

Use a separate folder for Tivor AI work, never the repo itself:

```powershell
python app.py worker-setup --dir C:\Projects\Altiq\worker --role analyst --user analyst@tivor.local
```

It writes `CLAUDE.md` there (the project instructions of `build/mcp/claude-project-instructions.md`, your role filled
in, nothing else changed) and prints one `claude mcp add …` command with **no token in it**. Run it once in the work
folder, then open Claude Code there, type `/mcp`, pick `tivor` and choose Authenticate: a browser page asks for your
Tivor email, password and 6-digit code (`python app.py dev-logins` gives the synthetic people theirs). Claude Code
keeps itself signed in after that.

Dev shortcut only: `--dev-token` connects the folder with an 8-hour token itself and never prints it;
`python app.py worker-refresh` renews it. Never paste a token into a command, a chat or a screenshot.

Check: in the work folder, `claude mcp list` shows `tivor … ✔ Connected`.

## 4. Try it

```powershell
python app.py presence            # "I'm at my desk" for the demo analyst (or use pg_checkin_prepare in chat)
python app.py demo-job            # a synthetic job; the engine posts its scope work
```

In the work folder, start `claude` and ask: "Start a Tivor session and do the next scope task." Claude calls
`pg_session_start`, claims, reads the brief and inputs, and submits. The blind check must be done by a different person
(or by you after 10 minutes, in a fresh chat). To confirm the scope, ask: "Show me the scope of job <code> and confirm
it"; Claude prepares it and Claude Code shows you a confirm form. Only your tick confirms; Claude cannot.

## 5. Without an AI

```powershell
python app.py scripted --user analyst@tivor.local --fixtures tests\fixtures\replay\demo --kinds scope
```

does queued work from recorded answers (CI uses the same client).

## Rules that apply to everyone

- Synthetic clients only on a personal plan; real client work needs a business seat (`REFUSED_PLAN` otherwise).
- One task per fresh chat when the brief says so. When the queue is empty, stop.
- Never paste client files into chat. Never type a password or one-time code in chat.
- Attended runs: write the evidence with `python app.py attended --test <id> --job <job_id> --who "<name>" --result
  pass|fail --env staging` (a `--env local` run is recorded but never counts as a pass).
