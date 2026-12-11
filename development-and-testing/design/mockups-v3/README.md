# Tivor: simple screens (v3)

Open `index.html` to start. Sample data only. Rules: see `CONTRACT.md`.

- `index.html`: list of every screen, one line each.
- `login.html`: sign in with email and password, then a 6-digit code.
- `home.html`: what we need from you, plus your jobs as simple cards. Main button: New job.
- `new-job.html`: pick the client, describe the problem, add files, pick who reviews. Main button: Start job.
- `job.html?id=j1..j5`: one job: the 5 stages, what we need from you, files, and the folded "How we checked this" panel.
- `questions.html?job=j3`: one question at a time, two answer cards, skip if unsure.
- `signoff.html?job=j4`: what we found, what to look at, who can approve, then approve or send back.
- `settings.html`: My AI helpers, Clients, plus Team, Rules and Activity log for admins (`#team`, `#rules`, `#activity`).
- `assets/data3.js`: the sample data (`window.PG3`).
- `assets/app3.js`: the shared top bar and helpers (`window.UI3`).
- `assets/tokens.css`: colours and type (black, white, greys). Do not edit.

Demo roles: use the round button at the top right. Each role shows one sample person:
Admin = Aswin, Analyst = Priya Raman, Reviewer = Daniel Brooks. Switching changes whose jobs and to-dos you see.
