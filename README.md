# Hub for Claude

A local web app and command line tool for your Claude Code setup. It runs on your own machine, on `127.0.0.1` only.

- Browse, search and edit your Claude Code memory notes.
- Edit instruction files (`CLAUDE.md`, `AGENTS.md` and similar) in place, grouped by project.
- See what each account has set up: skills, plugins, MCP servers, connectors, marketplaces, hooks, commands and agents (secrets hidden), and remove what you do not need.
- Find stale notes and clean them up. Nothing is deleted for good.
- Run health checks: dangling links, notes missing from the index, near-duplicates.
- Turn one or more notes into a skill.
- Watch every running Claude Code session live: its main agent, subagents and workflow runs, with tokens and an estimated price. Read what an agent did as code (files, commands and git changes), leave comments on lines and commands for it to act on, jump to its terminal (tmux, Zellij, Herdr or your own), send it a prompt, and start new sessions.
- See the Claude Code sessions on other computers (for example a VM) that have Remote Control on, grouped by machine, and open them on claude.ai. Or list computers that you reach with ssh, and see their live sessions without Remote Control.
- Let Claude Code and other tools read all of this through a read-only MCP server, including your review comments.
- If you use more than one Claude Code account (for example work and personal): share chosen notes between accounts. Sharing is opt-in for each note.

One account is the normal case, and everything except sharing works with it.

![Notes view](docs/notes.jpg)

## Requirements

- Python 3.10 or newer
- Linux or macOS (Windows works through WSL)
- `git` (only used for the local history of the shared bank)
- Claude Code, with notes in `~/.claude`

## Install

With [uv](https://docs.astral.sh/uv/):

```
uv tool install git+https://github.com/stevendejongnl/hub-for-claude
```

With pipx:

```
pipx install git+https://github.com/stevendejongnl/hub-for-claude
```

From a release (each release on GitHub has a wheel):

```
uv tool install https://github.com/stevendejongnl/hub-for-claude/releases/download/v0.12.0/hub_for_claude-0.12.0-py3-none-any.whl
```

From a clone:

```
git clone https://github.com/stevendejongnl/hub-for-claude
cd hub-for-claude
uv sync
uv run hub-for-claude serve
```

## Quick start

```
hub-for-claude serve
```

This opens `http://127.0.0.1:8791/`. Use `--port 9000` for another port and `--no-open` to skip opening the browser.

`hub-for-claude open` does the same without a terminal. It starts the server in the background if it is not running and opens Hub for Claude in its own app window (no tabs or address bar), and the server stops after 30 minutes without requests. If another program uses the port, it says so and does not touch it.

### Try it with demo data

To look around without touching your own notes, build a fake home folder:

```
python examples/make_demo.py /tmp/hub-demo            # two accounts
python examples/make_demo.py /tmp/hub-demo-1 --single # one account
HOME=/tmp/hub-demo/home/alex hub-for-claude --root /tmp/hub-demo/home/alex/.claude serve
```

The demo has two sessions with a pasted image and a created image, so the Media view and the Files tab are not empty. All screenshots in this README come from that demo data. `python examples/capture_docs.py <folder>` takes them again (it needs Playwright for Python, Pillow and Chromium, and the demo hubs on ports 8793 and 8794), and `python examples/capture_social.py docs/notes.jpg docs/social-preview.png` makes the social preview.

## Platform notes

**Linux.** Works as described above. Install `uv` or `pipx` from your package manager or from https://docs.astral.sh/uv/.

**macOS.** Install Python and uv with Homebrew, then install Hub for Claude:

```
brew install uv
uv tool install git+https://github.com/stevendejongnl/hub-for-claude
hub-for-claude open
```

Make sure `~/.local/bin` is on your `PATH` (`uv tool update-shell` does this). `hub-for-claude open` finds Chrome, Chromium, Brave or Edge in `/Applications` for the app window. CI runs the tests on macOS, but the app window is not tested there.

**Windows.** Native Windows is not supported: Hub for Claude relies on symlinks and POSIX paths. Use WSL 2:

1. Install Claude Code and Hub for Claude inside WSL, so the notes live in the WSL home folder (`~/.claude`).
2. Run `hub-for-claude serve --no-open`.
3. Open `http://127.0.0.1:8791/` in your Windows browser. WSL 2 forwards localhost.

If Claude Code runs natively on Windows, its notes are in `C:\Users\<you>\.claude`. From WSL you can browse and edit them with `--root /mnt/c/Users/<you>/.claude`. Do not use `sync` there, because symlinks on Windows drives are unreliable. The WSL route has not been tested by the author.

## Where it looks for notes

Claude Code keeps memory notes per project folder, in `<config dir>/projects/<project>/memory/`. Hub for Claude finds the config directories in this order:

1. Every `--account NAME=DIR` you pass (repeat it for each account).
2. Every folder `<root>/accounts/*` that has a `projects` folder inside.
3. Otherwise a single account called `default`, when `<root>/projects` exists.

The root is `~/.claude` by default. Change it with `--root DIR` or the `HUB_FOR_CLAUDE_ROOT` environment variable.

| Your setup | What to do |
|---|---|
| One account, notes in `~/.claude/projects` | Nothing. |
| One account with `CLAUDE_CONFIG_DIR=/path/x` | `hub-for-claude --root /path/x serve` |
| Several accounts in any folders | `hub-for-claude --account work=/path/a --account personal=/path/b serve` |
| Accounts under `~/.claude/accounts/<name>` | Nothing. |

![One account](docs/single-account.jpg)

With one account, the sharing controls and the scope filter are hidden.

## Sharing notes between accounts

This needs at least two accounts. A note is shared when its front matter has `scope: shared` under `metadata`:

```
---
name: feedback-reply-in-english
description: "Reply in English even when the user writes Dutch"
metadata:
  type: feedback
  scope: shared
---
```

Use the Share button on a note, or add the line yourself. Then `hub-for-claude sync`:

1. Moves each flagged note from an account into the bank, `<root>/shared/memory-bank/<project>/`.
2. Puts a symlink to it in the memory folder of every account.
3. Lists the shared notes in each account's `MEMORY.md`, between `<!-- memory-bank:start -->` and `<!-- memory-bank:end -->`. Lines outside these markers are never touched.
4. Removes links to notes that left the bank.
5. Commits the bank in a local git repository, so every change has a history.

Notes without the flag never leave their account. When two accounts changed the same shared note, the newer edit wins and an older, different copy is kept as `<name>.from-<account>.md` with a warning.

The bank folder keeps the name `memory-bank` (the tool was called that before), so older notes stay valid.

### Which account owns a project

The **Projects** page tags each project with its accounts. To give a folder one owner, add a rule to
`~/.config/hub-for-claude/project-accounts.txt`:

```
work ~/workspace/company
personal ~/workspace/personal
```

A project below such a folder shows the owner. Another account shows only if it keeps notes or an
MCP server there. Without a rule, an account shows if it keeps notes, sessions or a server there.

## Notes for every project

Claude Code loads the memory of a folder only when you work in that folder. For notes that apply
everywhere, put them in `~/.claude/shared/memory-bank/generic/` with `scope: shared`. `hub-for-claude sync`
writes an index in that folder. With one account, plain `sync` has nothing to share and stops early: use
`hub-for-claude sync --remote` or the Sync now button instead. Import the index in the instruction file of each account:

```markdown
@~/.claude/shared/memory-bank/generic/MEMORY.md
```

The web interface lists these notes as the **Generic** project.

## Sync the bank between machines

The bank has no remote until you add one. Use a private repository, because notes can hold private or work details.

```sh
cd ~/.claude/shared/memory-bank
git remote add origin <url of your private repository>
git push -u origin main
```

On another machine, clone that repository to the same folder before the first sync. From then on **Sync now** and `hub-for-claude sync --remote` link the accounts, pull, and push. Git runs without a terminal, so use an SSH key in an agent or a credential helper. A conflict leaves the bank as it was and shows a warning. Plain `hub-for-claude sync` stays on this machine. Only shared notes are in the bank.

### Run sync from a SessionStart hook

Add this to the `settings.json` of each account, so new shared notes appear when a session starts:

```json
{
  "hooks": {
    "SessionStart": [
      { "hooks": [ { "type": "command", "command": "hub-for-claude sync" } ] }
    ]
  }
}
```

Make sure `hub-for-claude` is on the `PATH` that Claude Code sees. Use the absolute path if it is not.

## The views

The seven views sit in a sidebar on the left, in four groups: Live (Sessions, Media), Memory (Notes, Projects), Setup (Tools) and Care (Cleanup, Health). Search, Sync now, Feedback and the theme are at the bottom of the sidebar. On a narrow window the sidebar becomes a row on top. Each view has its own address (`#projects`, `#tools`, `#cleanup`, `#health`, `#workflows` for Sessions, and `#media`; Notes has no address, and an open note has `#<account>/<slug>/<file>`), so reload and the browser back button work.

The page refreshes itself. Every few seconds it checks the notes, settings, skills, commands and agents on disk, and it redraws only what changed. It keeps your scroll position, and it does not replace a note that you are editing.

A new window starts with a short splash screen. Opening a file shows placeholders at once, until the text arrives. While content loads, placeholders in the shape of the content fade in one by one under a thin progress line. The real content then fades in without moving the page. This holds for every view, also the first load of Sessions, Tasks, Remotes, Media and the Files tab. A reload skips the splash screen. If your system asks for reduced motion, the animations are off.

![Splash screen and placeholders](docs/loading.jpg)

### Notes

A sidebar with live counts for scope, type, age and project. Click a filter again to clear it. A search box and a sort order sit above the card list.

- Rendered note with clickable `[[links]]`. Links to missing notes are struck through.
- Edit the raw note (front matter and body). A save fails if the file changed on disk after you opened it, so an edit by a running Claude session is not lost.
- Share, unshare (you choose which account keeps the note) and delete. Each needs a second click to confirm. Delete moves the note to the trash folder.

### Projects

![Projects view](docs/projects.jpg)

Groups everything by project folder. A project is named after its folder (`shop`), with the path in small text below it. Two folders with the same name get their parent in front. Folders that are gone show a best-effort name and a "folder gone" label.

Each project shows its notes for every account and the instruction files found in the folder: `CLAUDE.md`, `AGENTS.md`, `.claude/rules`, `.claude/commands` and similar. Hub for Claude edits these files in place and keeps no copy. Only paths that the server found itself can be opened or saved. Filter the list by account.

![File view](docs/file.jpg)

### Tools

![Tools view](docs/tools.jpg)

An inventory per account: skills, plugins, MCP servers, connectors, marketplaces, hooks, commands and agents, with where each one comes from. MCP servers include the ones that plugins bring; remove those by uninstalling the plugin. Connectors come from the records Claude Code keeps locally (`claudeAiMcpEverConnected` and `mcp-needs-auth-cache.json`), so that tab is not a live list, and you manage connectors on claude.ai. You can open the files of skills, commands and agents to read them. Filter the list by account and usage, and sort it by name, last use or number of uses.

Each card can be removed. The button asks for a second click and names the accounts it applies to.

| Entry | Button | What happens |
|---|---|---|
| Skill, command, agent | Delete | The skill folder or file moves to the trash |
| MCP server | Unregister | Removed from `.claude.json`; the definition is saved in the trash |
| Hook | Unregister | Removed from `settings.json`; a copy of the file is saved in the trash |
| Plugin | Uninstall | Runs `claude plugin uninstall` for each account (user scope only) |
| Marketplace | Remove | Runs `claude plugin marketplace remove` for each account, which also uninstalls its plugins |

Restart running Claude Code sessions after a removal. If you sync your configuration between machines, a removed entry can come back from the other machine.

Every card has a status line: when it was last used, how often in total and in the last 30 days, in how many projects, when it was first used, and for MCP servers the tools you call most. The numbers come from your session transcripts (`projects/*/*.jsonl`): the hub only counts skill, agent, command and MCP tool calls, and shell commands that run a script of a skill directly. It keeps names, dates and counts, never the text. Commands built into Claude Code are not counted as skills. The first scan can take a few seconds; the result is cached in `~/.cache/hub-for-claude/usage.json` and later scans only read changed files. Hooks have no usage data.

MCP secrets are never shown. Env and header values are not sent to the browser, URL paths and query strings are masked, and arguments after flags such as `--token` are masked.

### Cleanup

Some projects exist on one computer only. To keep their notes from showing as "folder missing" or "dead path" on the other computer, list their project folder names in `~/.config/hub-for-claude/peer-projects.txt`, one per line. The age check still applies to them.

![Cleanup view](docs/cleanup.jpg)

Lists notes that may be stale, each with its reason: the project folder no longer exists, a project or reference note is older than a chosen number of days (30 to 365, 90 by default), or the note cites a path that is gone. Filter the list by reason, and use Select all shown or Select none. Tick notes and trash them, or tick two and merge them: the older note is appended to the newer one under a "Merged from" heading and then trashed. Both actions need a second click to confirm.

Trashed notes move to `~/.local/share/hub-for-claude/trash/` (or `$XDG_DATA_HOME/hub-for-claude/trash/`). They are never deleted for good.

### Health

![Health view](docs/health.jpg)

A note with a health problem also shows it as a banner under its title, so you see it without opening this view.

When notes were deleted outside the hub, their lines stay in `MEMORY.md` and show up as "listed in the index but missing". The button `Remove dead index lines` cleans them up. Deleting a note in the hub removes its index line itself.

Dangling links, notes missing from the index, index lines without a file, near-duplicate notes across accounts, and shared notes that mention work terms. Each finding has an Open note button.

The work terms check helps you avoid sharing work details by accident. It has no terms by default. Put your own regular expressions, one per line, in `~/.config/hub-for-claude/work-terms.txt` (or `$XDG_CONFIG_HOME/hub-for-claude/work-terms.txt`), for example `\bacme\b` and `\bPROJ-\d+\b`. A hit is a warning only.

### Sessions

![Sessions view](docs/sessions.jpg)

Live view of every Claude Code session that is running now, across all accounts and projects: its main agent, the subagents it started and its workflow runs (the multi-agent runs that `ultracode` starts). It polls every 2 seconds while the view is open.

The session cards stay at the top. Below them, three tabs show one thing at a time: Agents, Graph and Code.

- Session cards: one per running session, with its account, project, the number of agents and workflows, and one line with where it runs (CLI or T3), how long it runs, its tokens and an estimated price. Filter by account and hide idle sessions. The cards work as tabs: exactly one session is selected, and a click on another card switches to it. By default Hub selects the session with a live workflow run, else the busy session that changed last.
- Agents tab: for the selected session a tree with the main agent, the plain subagents (a background agent in italics) and each workflow run with its phases and agents. Each row shows the model and a bar over time, with a line for now. Open and close a run or a phase with its arrow. Click an agent row to see its code. Click a workflow row to open its graph.
- Hover a card or a row to see how long it ran, how long it waited in the queue, the tool calls, the tokens (input, cache read, cache write, output) and an estimated price. The price uses the API list price of the model. Subscription use is not billed per token, so it only shows what the same work would cost on the API. A model without a known price shows a `+` after the amount.

![Workflow graph](docs/workflow-graph.jpg)

- Graph tab: switch between Columns (a column per phase, an agent as a small terminal card with its last tool call) and Orbit (a ring per phase, an agent as a dot; hover to see its card). Orbit has a side panel with the progress of each phase and the latest activity. When the session has more than one run, a switcher picks the run in focus. The tab is off when the session has no workflow run.
- The view keeps your choices after a reload: the selected session, the run in focus, Columns or Orbit, and Follow.
- Click an agent in the graph to open a drawer with its prompt, tool calls, result and the run log. The `Code` button in the drawer (or `i`) opens the Code tab on that agent.
- Follow (next to Columns and Orbit) keeps the drawer open on the agent with the newest activity. The graph scrolls to that agent. When no agent runs, it stays on the agent that changed last. Close the drawer or click another agent to stop following.
- When the account of a session hits its usage limit, the agents that wait for it turn amber, and the run header shows the limit message of Claude Code, which names the reset time. The agent's clock stops at the limit. When the run goes on, Claude Code starts the step again as a new agent. That new attempt takes the place of the stopped one, and the agent panel shows the attempt number.

The view reads files that Claude Code writes for its own use, read-only: `sessions/<pid>.json` for running sessions, the main transcript `projects/<project>/<session>.jsonl`, and per session `subagents/agent-*.jsonl` for plain subagents, `workflows/` and `subagents/workflows/`. A reply that a transcript writes over several lines counts once. A subagent counts as running while its transcript changed in the last two minutes, unless its meta file says it finished. A run that is still going has no summary file yet, so the view builds it from the run journal and the agent transcripts, and the queue time is not known until the run ends. These files are not a documented format. When one has a shape the view does not know, a warning bar says so instead of showing wrong numbers.

#### Code tab

![Code tab](docs/code.jpg)

The Code tab shows what one agent does, as code. It needs one selected session (or a run in focus). Pick the agent in the list at the top when a run has more than one.

- Left, a list with four groups. Files: the files the agent read, changed or wrote, marked R (read), M (modified) or A (added). Use the buttons above the list to show only one kind. The page shows the file name, and the full path appears when you hold the pointer over it. A script that runs from a heredoc, such as `python3 - <<'EOF'`, is a command and not a file, so it is not in this list. Commands: each shell command with its exit code. Git changes: the uncommitted changes in the folder of the session, as git sees them. Comments: your open comments.
- Middle, one pane that follows your pick. A file opens in an editor view: a Read shows the lines it read, with a gap for the lines it did not read, a Write shows the whole file, and an Edit shows its change at the real line numbers, with removed lines in red and new lines in green. A command opens as a terminal block with its output and exit code. A git change opens as a diff.
- Right, the tool calls of the agent, newest first. Click a call to replay from there, step with Left and Right, and press End or `Replay: back to latest` to follow the newest call again. Without a pick, the middle pane follows the newest call.
- File changes made with a shell command show as a diff too. The server reads the command text, and runs nothing: `cat > file <<'EOF'` and `tee file` (the heredoc becomes the new file), `sed -i 's/old/new/g' file` (each `s` rule runs on the lines of the file) and a Python heredoc that does `text.replace(old, new)` on a file and writes it back.
- A diff can only show at the real line numbers when the agent read the file earlier in the run with Read (or wrote it), because the transcript holds only what the tool calls showed. Otherwise a Python replace shows the old and new text without line numbers, and a `sed` change shows its rule. A change that the view cannot follow (a `sed` address, Python slicing) shows the part it can, with a note.
- Output arrives when a command ends. A command that still runs shows a clock. Lines with FAILED or an error are red.
- The agent part keeps the last 200 calls of an agent, and at most 20,000 characters of each file or output. It reads the agent transcript (`subagents/workflows/<run>/agent-<id>.jsonl`), read-only.
- Git changes: the list shows each changed file with A, M, D (deleted) or R (renamed) and its added and removed lines. Staged, unstaged and new files are all in it. Files that git ignores are not. It updates every 4 seconds. A folder that is not a git repository shows a note. A session in your home folder is never read. At most 100 files are listed, and a diff is cut after 20,000 characters. The content of files with a secret-looking name (`.env`, `.env.*`, `*.pem`, `*.key`, `*.p12`, `id_rsa*`, `id_ed25519*`, `id_ecdsa*`) is not shown.
- Git changes are read-only: Hub for Claude runs `git diff`, `git ls-files` and `git rev-parse` in the folder from the session file, and nothing else. A request can never name a folder. Git runs with `GIT_OPTIONAL_LOCKS=0`, so it does not touch the index. A session in a worktree shows that worktree.

#### Comments for the agent

Click a line of a diff or a file, or press `Comment` on a command, write a note and press `Save comment`. The note shows under the line or the command. A comment has `Done` (the agent did it, or you no longer need it) and `Delete`.

- Saving a comment does not type anything into a terminal. Only the **Send prompt** button does that (see Terminals below). Hub for Claude keeps each comment in `<account>/hub-for-claude/comments/<session>.json`, outside your project, so no project gets a new file. Only the page writes this file.
- The agent reads the comments with the `get_review_comments` tool of the MCP server (see below). Pass the working folder to get only the comments of that session.
- The agent sees a comment only when it calls the tool. A busy session may not call it for a long time, and a session that does not know the tool never calls it. After you leave comments, tell the session once: "check the Hub for Claude comments". Or add one line to the `CLAUDE.md` of the project: `Before you finish a task, call get_review_comments from the hub-for-claude MCP server with your working folder, and act on the open comments.`
- The agent cannot mark a comment as done, because the MCP server is read-only. You resolve comments in the page.
- A comment holds at most 2,000 characters, and a session at most 200 comments. Do not put secrets in a comment: the file is plain text.

#### Tasks: queued runs in parallel

![Task board](docs/tasks.jpg)

Add task (top of the Tasks tab, under Live in the left rail) queues a piece of work. Each task gets its own git worktree on its own branch (`hub/<id>-<words of the prompt>`, made from the current commit of the project) and its own Claude Code session, so tasks do not touch each other or your working folder.

- A task asks for a project, an account, a terminal program and a prompt. The prompt is required. The project must be a git repository.
- At most 3 tasks run at once. The others wait in the queue. A task starts when a slot is free, in the order you added them.
- A task is done when its session worked and is idle again. It fails when the session does not appear within 2 minutes or when git or the terminal program cannot start it. The error shows on the card.
- Changes shows the diff of the task against the commit it started from, so also what the session committed. Cancel takes a queued task out of the queue. Remove forgets a finished task and leaves the branch and the worktree. Remove and delete worktree also deletes the worktree folder, but only when git agrees: a worktree with uncommitted changes stays.
- Hub for claude never merges a branch. Review the branch and merge it yourself.
- Hub for claude stays running while a task is queued or running, also when the idle timeout would stop it. The queue is in `tasks.json` in the state folder, and the worktrees are in `worktrees/` in the data folder.

#### Files tab

The Files tab, next to Code, lists the files that belong to the selected sessions: pasted images, screenshots, files the session created and files it downloaded. It uses the same index and the same preview as the Media view, limited to the selected sessions. The tab label shows the count, for example `Files (3)`. Click a card to open the preview.

![Files tab](docs/session-files.jpg)

#### Terminals: bring forward, send a prompt, start a session

Hub for Claude works with the terminal program you use. Each one is a backend:

| Backend | Find a running session | Bring forward | Send prompt | Start a session |
|---|---|---|---|---|
| tmux | yes | yes | yes | yes (new window) |
| Zellij | yes | yes | yes | yes (new pane in the first session) |
| Herdr | yes | yes | yes | not yet (Herdr has no one-step command for it) |
| Background process | no | no | no | yes (print mode, log file in the state folder under `sessions/`) |
| Custom (`terminals.json`) | if `focus` is set | if `focus` is set | if `send` is set | if `launch` is set |

The Zellij and Herdr backends follow the documentation of those programs and are not tested against a live install yet.

- **Terminal** and **Send prompt** buttons appear in the toolbar above the cards when a backend holds the selected session. Hub for Claude finds the session by walking up its parent processes: to a tmux pane shell, or to the `ZELLIJ_PANE_ID` or `HERDR_PANE_ID` variable that the program sets. A session outside every backend shows no buttons.
- **Send prompt** types the text into the session and presses Enter. Nothing else does this.
- **New session** (top of the Sessions tab) asks for a project (a filter box over a list of projects with their paths; arrow keys move, picking one selects its account), an account (it sets `CLAUDE_CONFIG_DIR`), the terminal program and an optional first prompt. A background session needs a prompt.

![New session](docs/new-session.jpg)
- **Custom backend.** Make `terminals.json` in the config folder (next to `editors.json`):

```json
{"name": "WezTerm",
 "launch": ["wezterm", "cli", "spawn", "--cwd", "{directory}", "--", "sh", "-c", "{command}"],
 "focus": ["wezterm", "cli", "activate-pane", "--pane-id", "{pid}"],
 "send": ["my-sender", "{pid}", "{text}"]}
```

  Each word is a template. `{directory}`, `{command}` (the whole command line, quoted for a shell), `{pid}` (the session process) and `{text}` are filled in. Every key is optional, but one must be set.

### Remotes

![Remotes](docs/remotes.jpg)

The **Remotes** tab (under Live in the left rail) lists Claude Code sessions on other computers with Remote Control on (`claude remote-control`, or `--remote-control`), grouped by machine. Its badge counts the remote sessions that wait for you. The Tasks tab has a badge too, for the tasks that are queued or running. Each session shows its status (Working, Needs you, Idle or Offline), its last status line, its branch and how full its context is. **Open** opens the session on claude.ai.

- Claude Code has no command that lists sessions on other machines, so the hub asks the same claude.ai endpoint that the session list of Claude Code uses (`GET /v1/code/sessions`). It reads the login token from `.credentials.json` of each account, for each request. The token is never stored or logged, and the hub never renews it: when it has expired, the panel says to start Claude Code once. An account without a claude.ai login (for example one that uses an API key) is skipped.
- The endpoint is not documented and can change. When it does, the panel shows a short error and the rest of the hub keeps working.
- claude.ai does not tell the host name of a machine. It gives each machine an id, so a new machine shows as `Unnamed machine <id>`. Use **Name** to give it a name you recognise, such as `Proxmox VM`. **Hide** keeps the machine but hides its sessions, and **Forget** removes the name. The names are in `remotes.json` in the state folder (`~/.local/state/hub-for-claude`).
- Sessions on this machine are left out, and so are archived sessions. The answer is kept for 20 seconds, and **Refresh** asks again.
- This view reads status only. It does not show cost or transcripts of remote sessions, and it cannot send a prompt to them.
- `HUB_FOR_CLAUDE_NO_REMOTES=1` turns the panel off, so the hub never contacts claude.ai or an ssh remote for it.

#### SSH remotes

![SSH remotes](docs/ssh-remotes.jpg)

Remote Control is not needed for a computer that you can reach with ssh. List it in `ssh-remotes.json` in the config folder (`~/.config/hub-for-claude`, or `$XDG_CONFIG_HOME/hub-for-claude`), next to `editors.json`:

```json
[
  { "name": "Proxmox VM", "host": "claude-vm" },
  {
    "name": "Build server",
    "host": "steven@build.example.com",
    "directories": ["~/.claude", "~/.claude-work"],
    "options": ["-p", "2222", "-i", "~/.ssh/build_ed25519"]
  },
  { "name": "Old laptop", "host": "laptop.lan", "enabled": false }
]
```

| Key | Needed | Meaning |
|---|---|---|
| `host` | yes | What you give to `ssh`: `user@server`, an address, or a name from `~/.ssh/config`. It cannot start with `-` or hold a space. |
| `name` | no | The title of the machine on the Remotes tab. The default is the host. A name can be used once. |
| `directories` | no | The Claude Code config folders on that computer. The default is `["~/.claude"]`. Give each account folder when the computer has more than one, for example `~/.claude/accounts/work`. A `~` is the home folder of the remote user. |
| `options` | no | More words for the `ssh` command, one word per item: a port, a key, a jump host (`-J`). Settings in `~/.ssh/config` work too, and are the easier way. |
| `enabled` | no | `false` keeps the machine on the tab but never contacts it. The default is `true`. |

How it works:

- Per remote, the hub runs one command, `ssh -o BatchMode=yes -o ConnectTimeout=8 <options> -- <host> sh -s -- <directories>`, and sends a short shell script on its input. The script lists `<directory>/sessions/*.json`, the files that Claude Code writes for each running session, and checks with `kill -0` which process is still alive. Nothing is installed on the remote computer. It only needs `sh`, `cat` and `basename`, so every Linux and macOS computer has it.
- The listing only reads. To work in a session, see **Interact with a session** below.
- **BatchMode** means that ssh never asks for a password or a passphrase, because the hub runs without a terminal. Use a key without a passphrase, a key in a running agent (`ssh-agent`, or the agent of your password manager), or an ssh config entry that does one of these. Test it first: `ssh -o BatchMode=yes <host> true` must work with no question. The host key must be known too, so connect once by hand.
- Each session shows its name, its folder and its status (Working or Idle). Sessions of ended processes are left out. A session that also has Remote Control on gets an **Open** button for claude.ai. There is no cost, context or transcript for a remote session.
- The answers of all remotes are asked at the same time and kept for 20 seconds. A remote that does not answer within 20 seconds, or that refuses, shows an error line with the first line that ssh printed, and the other machines still show. A mistake in the config file shows as an error line too, for example `ssh-remotes.json entry 2 needs a host`, and the rest of the file is used.
- **Interact with a session.** When a session runs inside a GNU `screen` session on the remote computer, its row gets a **Terminal** button and a prompt box. The hub finds the screen session by walking up the parent processes of the Claude Code process, so it also works when one computer has several screen sessions. A session that does not run in screen (a plain ssh login, tmux, a service) has neither, and can only be looked at.
  - **Terminal** opens a window of your local terminal program (the first of tmux, zellij or herdr that is running, like **New session**) that runs `ssh -t <options> <host> screen -U -x <name>`. The `-x` shares the screen session, so another terminal that is attached stays attached. Press `Ctrl-a d` to leave the session without ending it. This is the one place where ssh may ask a question, because it has a terminal.
  - **Send** types the text of the prompt box into the screen session and presses Enter, over ssh with BatchMode, without a terminal. The text goes to the running Claude Code as if you typed it, so it only works while Claude waits for input. Line breaks become spaces, because a line break would send the prompt early. A prompt is at most 8000 characters.
  - Starting Claude Code inside screen on the remote computer is up to you. For example `screen -U -dRR claude claude --continue`, or a small wrapper script that runs this, such as `claude-attach`.
- To speed this up for a slow link, add `ControlMaster auto`, `ControlPath ~/.ssh/cm-%C` and `ControlPersist 10m` for the host in `~/.ssh/config`. Then ssh keeps one connection open.
- A computer with Remote Control on and an ssh entry shows twice, once for each source. Use **Hide** on the claude.ai one.
- The hub does not edit `ssh-remotes.json`. Change the file and press **Refresh**.
- Troubleshooting: `Permission denied (publickey)` means the key is not offered, so add it to the agent or give `-i` in `options`. `Host key verification failed` means you did not connect by hand yet. A timeout means a wrong host or a blocked port. Run the command above in a terminal to see the full message.

### Edit notes and files

Two ways to edit, for notes and for instruction files:

- **Inline:** `Edit` (or `Shift+E`) turns the page into a plain text editor. `Ctrl+S` saves. A save fails if the file changed on disk after you opened it.
- **In your own editor:** open the arrow on the blue `Edit` button and pick an editor. Press `e` to open the note or file in the editor you used last.

![Open in editor](docs/open-in-editor.jpg)

The list shows what the server finds on your machine:

- **Terminal editor:** your `$VISUAL` or `$EDITOR` (or nvim, vim, vi, nano) in a new terminal window. Hub for Claude looks for `$TERMINAL`, then kitty, alacritty, foot, wezterm, gnome-terminal, konsole, xfce4-terminal and xterm. On macOS it uses Terminal.
- **GUI editors** found on the `PATH`: VS Code (`code`), VSCodium, Cursor, Zed, Sublime Text, gedit and Kate.
- **Default app:** `xdg-open` on Linux, `open` on macOS.
- **Your own:** list more in `~/.config/hub-for-claude/editors.json` (or `$XDG_CONFIG_HOME/hub-for-claude/editors.json`). `{file}` is replaced by the path:

```json
[
  { "name": "Neovide", "command": ["neovide", "{file}"] },
  { "name": "IntelliJ", "command": ["idea", "{file}"] }
]
```

Add `"default": true` to an entry to list it first, so it is the choice until you pick another. For example, to open a file in a new window of your running tmux session (or start alacritty with tmux when none is attached):

```json
[
  {
    "name": "nvim in tmux",
    "default": true,
    "command": ["sh", "-c", "tmux new-window -t main: -c \"$(dirname \"$1\")\" nvim \"$1\"", "hub-for-claude", "{file}"]
  }
]
```

The page remembers your choice. After you save in the other editor, the page updates the note or file by itself, unless you are in the middle of an inline edit.

Safety: the commands come from Hub for Claude and your config file, never from the page. The page sends only an editor id and a path that the server listed itself. Read-only files cannot be opened this way.

### Make a skill from notes

![Make a skill](docs/skill.jpg)

Press `Select` above the note list, click one or more notes, then `Make skill`. Or open a note and press `Make skill`. A dialog asks for a name (lowercase words with hyphens), a description that says when Claude should use the skill, and the account to save it in. It shows the generated `SKILL.md`, which you can edit before saving: one section per note, without the note front matter. The skill is written to `<account>/skills/<name>/SKILL.md`, and an existing skill is never overwritten. The notes themselves do not change.

The dialog also has a ready-made prompt ("let Claude write it") with a Copy button. Paste it into Claude Code and Claude reads the notes, merges overlap, drops one-off details and writes a tighter skill. It asks for your approval before it saves. Use it when the plain join of notes is too rough.

Two things to know:

- A skill is a copy. Editing a note later does not update the skill.
- If your accounts use one shared `skills` folder (for example a symlink), a skill made in one account shows up in all of them. The dialog warns about this, and also when the text matches your work terms (see Health above). Check before you make a skill from work notes in that case.

### Launcher

![Launcher](docs/launcher.jpg)

`Ctrl+K` (or the "Search all" button) opens one fuzzy search over views, actions, notes, projects, instruction files, skills, commands, agents, plugins, MCP servers and hooks. Type several words to narrow, move with the arrow keys, `Enter` opens, `Esc` closes. The search runs in your browser and sends nothing anywhere.

### Media

The Media view is a gallery of the files that were shared with Claude, or that Claude made or downloaded, across all accounts. Files are grouped by day, newest first. Each card shows a thumbnail, the file name, the project, where the file came from, its age and its size.

- **Shared**: files in the upload and paste folders of an account.
- **Pasted**: images pasted into a message. They are read from the transcript when you open them.
- **Screenshots**: images from the Playwright folder or with a screenshot name.
- **Created**: files that Claude wrote with the Write tool, if they still exist. Source code and secret files are left out.
- **Downloaded**: files that Claude fetched with `curl`, `wget` and similar commands, if they still exist.

The chips at the top filter by origin and show a count. A list filters by kind (images, PDFs, text, other). With more than one account, a list filters by account. The search box at the bottom of the sidebar filters by file name and project. A click on a card opens a preview. Esc closes it, and the left and right arrow keys go to the previous and next file. Images fit the window, and a click zooms to full size. The preview has Download, Copy path, Open session (jumps to that session in Sessions) and Open folder. At most the newest 2000 files are listed. The page says how many older files it leaves out.

![Media view](docs/media.jpg)

The preview:

![Media preview](docs/media-preview.jpg)

### Keys

| Key | Action |
|---|---|
| `1` to `9` | Switch view |
| `Ctrl+K` | Launcher |
| `/` | Search |
| `j` / `k` | Move through the list |
| `e` | Open in your editor (the one you used last) |
| `Shift+E` | Edit inline |
| `Ctrl+S` | Save |
| `Esc` | Back |

The theme is light, dark or automatic. The choice is remembered in the browser.

## Command line

```
hub-for-claude serve     # start the web interface
hub-for-claude open      # start it in the background if needed and open the browser
hub-for-claude sync      # link shared notes into every account (needs 2+ accounts); --remote also pulls and pushes
hub-for-claude health    # print problems, exit 1 when there is an error
hub-for-claude mcp       # read-only MCP server over stdio
```

Options per command:

- `serve`: `--port N` (default 8791), `--no-open` (do not open the browser), `--idle-minutes N` (stop after N idle minutes, 0 means never, the default).
- `open`: `--port N` (default 8791), `--tab` (a browser tab instead of an app window).
- `sync`: `--remote` (also pull and push the memory bank; this also works with one account).

Options before the command: `--root DIR` and `--account NAME=DIR` (repeatable). Environment: `HUB_FOR_CLAUDE_ROOT`, `HUB_FOR_CLAUDE_NO_UPDATE_CHECK`, `HUB_FOR_CLAUDE_NO_REMOTES`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_CACHE_HOME`.

## MCP server

`hub-for-claude mcp` runs a read-only [MCP](https://modelcontextprotocol.io) server over stdio, so Claude Code or another MCP client can read what the hub sees. Add it to Claude Code:

```
claude mcp add --scope user hub-for-claude -- hub-for-claude mcp
```

Other clients use the command `hub-for-claude` with the argument `mcp`. Options such as `--root` and `--account` go before `mcp`.

| Tool | Gives |
|---|---|
| `list_projects` | Projects with notes, instruction files or MCP servers, and their git repository |
| `list_notes` | Notes without their text; filter by project, account, type or scope, or search |
| `get_note` | One note |
| `export_project_notes` | All notes of one project with their text, in pages (`offset`, `limit`, `next_offset`) |
| `get_project` | Instruction files and MCP servers of one project |
| `read_file` | An instruction file, skill, command or agent that the hub lists |
| `list_tools` | Installed skills, plugins, MCP servers, connectors, marketplaces, hooks, commands or agents (secrets hidden) |
| `get_usage` | How often and when tools were used |
| `check_health` | Problems in the notes |
| `get_review_comments` | The open review comments you wrote in the Code tab, for all sessions or for one working folder |

No tool changes a note, a file or a setting. Resolving a comment is a click in the page.

### Share project memory with colleagues

Ask your MCP client something like: "Export the memory notes of this project and propose which ones belong in our shared repository." `export_project_notes` is made for this:

- `repository` is the git origin as `host/path`, without credentials. It is the same on every machine, unlike folder paths and slugs, so use it to match projects.
- `sha256` per note lets the other tool skip notes it already has.
- Notes of type `user` (about you) are left out unless you ask for them (`include_user_notes`). `left_out` counts them.
- `work_term_hits` flags notes that match your work terms (see Health).

The hub only hands out the notes. Writing them to a shared repository is up to the other tool. Read the notes before you publish them: nothing removes secrets or personal data from note text.

## App window

`hub-for-claude open` shows the page in a standalone window when a Chromium-based browser is installed (Chromium, Chrome, Brave or Edge, on Linux or macOS). The window uses its own browser profile in `~/.local/share/hub-for-claude/window-profile`, so it does not touch your normal browser. Without such a browser it opens a normal tab. Use `hub-for-claude open --tab` to force a tab. Firefox and Safari have no app-window mode.

![App window](docs/app-window.jpg)

## Launcher entry (optional)

On Linux, `packaging/hub-for-claude.desktop` starts `hub-for-claude open`. Install it for your user:

```
install -Dm644 packaging/hub-for-claude.desktop ~/.local/share/applications/hub-for-claude.desktop
```

Launchers often have a short `PATH`. If it does not start, edit the `Exec=` line to use the absolute path from `command -v hub-for-claude`.

On macOS, make a Shortcuts or Automator action that runs `hub-for-claude open`, or just keep a terminal alias.

## Security

- The MCP server gives the connected client the full text of your notes and instruction files, from every account the hub finds. Connect only clients you trust with that.
- The server binds to `127.0.0.1` only. It refuses requests with another `Host` header, refuses writes that lack the `X-Requested-With` header, and sends a Content Security Policy that blocks inline scripts.
- Raw HTML in a note is not rendered.
- The Sessions view only reads session and transcript files. It shows the start of each agent prompt and result, so a run can show text from your code or tickets on screen.
- Only files and entries that the server listed itself can be read, edited or removed.
- The only network traffic is the update check (see Updates), which asks the GitHub API for the newest release with no data about you, and the Remotes panel, which sends the claude.ai login token of each account to Anthropic to list your Remote Control sessions (see Remotes). Set `HUB_FOR_CLAUDE_NO_UPDATE_CHECK=1` and `HUB_FOR_CLAUDE_NO_REMOTES=1` to turn them off. Fonts and scripts are served from the package.
- Claude reads your notes and instruction files as instructions. Treat write access to them as sensitive.
- Do not put customer data or other personal data in notes that you share with an AI tool.

## Updates

Releases are made by [semantic-release](https://semantic-release.gitbook.io) in GitHub Actions (`.github/workflows/release.yml`, rules in `.releaserc.json`). On each push to `main` it reads the [conventional commits](https://www.conventionalcommits.org) since the last release tag:

| Commit | Release |
|---|---|
| `fix:`, `perf:`, `refactor:`, `revert:` | patch |
| `feat:` | minor |
| `feat!:` or a `BREAKING CHANGE:` footer | major |
| anything else | none |

When there is something to release, it writes the new version to `pyproject.toml`, `uv.lock` and the README, builds the wheel and source archive, commits to `main` and publishes a GitHub release. Do not change the version by hand. With squash merges, the pull request title must follow this form.

The hub shows its version next to the name. When a newer release exists, a bar appears at the bottom of the page with a link to the release notes and an `Update now` button. A click on the button (confirmed with a second click):

1. downloads the wheel of that release from GitHub,
2. checks it against the SHA-256 checksum that GitHub publishes for the asset and refuses on a mismatch or a missing checksum,
3. installs it with the tool that installed the hub (`uv tool install --force`, `pipx install --force` or `pip install --upgrade`),
4. offers a `Restart now` button that starts the server again and reloads the page.

A copy that runs from a source checkout is never updated this way; the bar then tells you to use `git pull`. The checksum protects the download, not the release itself: you trust the GitHub repository of this project. The check runs at most once every six hours and only asks for the newest release. `HUB_FOR_CLAUDE_NO_UPDATE_CHECK=1` turns it off.

## Feedback

![Update bar and feedback menu](docs/update-and-feedback.jpg)

The `Feedback` button in the sidebar opens a new GitHub issue in the browser: an idea, a bug or general feedback, each with a form. The issue form is filled in with the hub version, the Python version and your operating system, nothing else. Nothing is sent until you press `Submit` on GitHub. Do not paste private notes or tokens into an issue.

## Troubleshooting

- **"No accounts found"**: Hub for Claude could not find a `projects` folder. Check `--root` or pass `--account NAME=DIR`.
- **Port in use**: pick another with `--port`.
- **Nothing happens on `sync`**: with one account there is nothing to share. `sync --remote` and Sync now still pull and push the memory bank and write the index of generic notes.
- **A save fails with "changed on disk"**: reload the note and apply your edit again.
- **The GUI stops after you close the window**: `hub-for-claude open` stops its server after 30 idle minutes. An open page keeps the server running. Run `hub-for-claude serve` to keep it running without a page.

## Development

```
uv sync
uv run pytest
uvx ruff check
```

Tests run on Linux and macOS with Python 3.10 to 3.13 in CI.

## License

AGPL-3.0-only. See `LICENSE`.
