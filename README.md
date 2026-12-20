# Sage OS

`SAGE//OS` is an **independent, private, local-AI-first hub, document summarizer, and growing Bookshelf** for students
and white-collar knowledge workers (DECISIONS D51, D52). Run any local model already on your computer (or download one
in a click), drop in PDFs, lecture slides, spreadsheets or financial filings for fast page-cited summaries and Q&A
offline, and save what matters from any document or chat into a personal Bookshelf that never changes without your OK.

## Install

**[Download Sage OS](https://nfihero.github.io/sage-os/)** (or browse
[GitHub Releases](https://github.com/nfihero/sage-os/releases/latest) directly): auto-detects Windows vs Apple Silicon
Mac. No Python, Node or code needed; the app carries everything it runs.

| Computer | Download | Needs |
|---|---|---|
| Windows | `Sage.OS_<version>_x64-setup.exe` | Windows 10 or 11, 64-bit |
| Mac | `Sage.OS_<version>_aarch64.dmg` | Apple Silicon (M1 or newer), macOS 11+ |

**Windows**

1. Run the `.exe`. It installs for your user only (no admin password).
2. Windows may say *Windows protected your PC*, because the installer isn't signed with a paid certificate yet. Click
   **More info → Run anyway**.
3. Open **Sage OS** from the Start menu.

**Mac**

1. Open the `.dmg` and drag **Sage OS** into **Applications**.
2. The first time, macOS may say it can't check the app for malware (it isn't notarized yet). Open
   **System Settings → Privacy & Security**, scroll down, click **Open Anyway** next to Sage OS, and confirm.
   If it says the app is *damaged*, run this once in Terminal, then open it again:
   ```
   xattr -dr com.apple.quarantine "/Applications/Sage OS.app"
   ```

**First run:** Sage OS starts on a clean two-card local AI setup — pick **Fast & Light** (~2.7 GB, runs smoothly on 8 GB
laptops) or **Higher Quality** (larger model if your computer has room) and click **INSTALL & START**. Already have
local models from LM Studio, Ollama, Hugging Face, Jan or GPT4All? Open **MODELS** to run them right away or click
**+ ADD MODEL FOLDER**. While a model downloads, drop your first PDFs, slides or filings into Step 2. Optional cloud
AIs (Gemini, ChatGPT, Claude Code, Ollama) stay tucked inside **⚙ SETTINGS → Cloud AIs**
([how to connect each one](docs/CONNECT.md)). Then:

- **Summarize in one click:** click **SUMMARIZE** (or the inline bar right after dropping a file) for a page-cited
  **Executive Brief**, **Study Guide**, or **Financial / Filing** summary — short docs finish in one pass, long filings
  use map-reduce so nothing gets cut off. Click **SAVE TO BOOKSHELF** (exact undo in History) or **ASK A FOLLOW-UP**.
- **Save any chat to Bookshelf:** click **SAVE TO BOOKSHELF** in any conversation header to distill and file its key
  takeaways into `Chats/` (secret-screened, exact undo).
- **Deep Digest long textbooks:** open any long book in Bookshelf → Sources → **DIGEST INTO NOTES** for chapter-by-chapter
  study notes reviewed in your Inbox.
- **Add your documents:** BOOKSHELF → **+ ADD FILES** or **+ ADD A FOLDER** (or drop files onto it). Your originals
  are never changed.
- **Search by meaning** sets itself up on first start (a small 334 MB model on your processor), and every chat reply
  shows the notes and files it read in a visible **Reading** strip.

**Feedback or something broken?** Click **FEEDBACK / REPORT** in the top bar: read the full privacy-safe report (never
includes your notes, documents, chats or keys), then **COPY REPORT** for webmail or **SAVE IT AND OPEN AN EMAIL**.

**Updates:** when a new version is out, an amber **UPDATE** chip appears in the top bar. Click it to see what's new,
then **Update and restart**. Updates are signed; anything not signed by this project is refused. Your notes and
settings are kept.

**Closing and quitting:** closing the window keeps Sage OS running in the tray (digests and local models carry on). To
stop it, use **Quit Sage OS** in the tray menu. *Start at sign-in* is in the same menu.

**Uninstall:** Windows: Settings → Apps → Sage OS → Uninstall. Mac: drag Sage OS from Applications to the Trash. Your
data stays (see *Where your data lives* below) until you delete that folder yourself.

## What it does

- **AI-Guided Agentic Workflows, Tool-Calling Swarms & Schedules (v0.42.0, D58):** describe any repeatable job in plain
  English inside **AGENTS → + NEW SWARM (✦ DESIGN WITH AI)** and let your local or cloud model design the agents,
  read-only tools (`Bookshelf`, `Files`, SSRF-safe `HTTPS Web`, read-only `Gmail`), and optional `Daily`/`Weekly` local
  schedule — watch every tool call stream live in the Run IDE before approving outputs in your Inbox.
- **Offline Local OCR for Scans & Images (v0.41.0, D57):** drop CamScanner handouts, scanned transcripts, older PDF
  filings, or photos of lecture slides/whiteboards into Bookshelf — Sage OS reads them offline via your computer's
  built-in OCR (Apple Vision on Mac, WinRT OCR on Windows, Tesseract on Linux) so they are immediately searchable,
  citable, and ready for Quick Brief or Agents.
- **Visible Default-Browser Auto-Fill & Google Suite (v0.40.0, D56):** auto-fill approved internship/job applications
  visibly in your default browser (with standalone Chromium fallback) including resume PDF attachment — pausing cleanly
  before Submit for login, verification, and review; connect read-only Google Suite (`Drive` notes/agent skills +
  `Gmail` confirmation/interview watcher) with built-in or uploaded OAuth JSON.
- **Personal Agents & Task Swarms Studio (v0.39.0, D55):** deploy built-in or custom multi-agent swarms (including
  the **2027 Internship Scout & Applier**, **Financial Filing Deep-Dive**, and **Exam Prep**) with live per-agent
  IDE step lanes, filled-out application review cards in your **Inbox**, and an Application Tracker filed into your Bookshelf.
- **Setup & Guide Wizard, Read-Only Google Drive Inbox & Explicit Brief Picker (v0.38.0, D54):** 3-step first-open
  wizard prompting both local and cloud AI setup, read-only Google Drive folder sync with automatic local Quick Brief
  cards in your Inbox, an explicit model picker in Quick Brief (never silently hitting cloud APIs), and clean clickable
  health checks.
- **IDE-style local chat & 1-click start (v0.37.0, D53):** start any on-disk local model and open a chat in one click
  from the Planet Card, the AI picker, or **MODELS**; watch live agent actions on the WebGL planet card and inspect
  live thinking, tool calls, and optional raw `llama-server` logs in the collapsible **TERMINAL** beneath the chat.
- **Independent engine, full local model discovery & Save Chat to Bookshelf (v0.36.0, D52):** visible `llama.cpp`
  build version with 1-click GitHub updates (numeric build order); automatic recursive discovery of GGUF & split-shard
  models across LM Studio, Ollama, Hugging Face cache, Jan, GPT4All, Hermes + persistent **+ ADD MODEL FOLDER**;
  clean chat rail (no external Hermes session pollution + **CLEAN UP** bulk archive); and **SAVE TO BOOKSHELF** (`K9`)
  on any conversation with secret screening and exact undo.
- **Quick Brief summarizer & clean local-first surface (v0.35.0, D51):** fast, page-cited document summaries tuned for
  local 3B–4B micro-models (**Executive Brief**, **Study Guide**, **Financial / Filing**), map-reduce for long filings,
  1-click Save to Bookshelf with byte-exact undo, two-card local model first-run, Wave 1 GitHub Pages download site
  (`https://nfihero.github.io/sage-os/`), and Copy Report in **FEEDBACK / REPORT**.
- **For first-time users (v0.27.0, O0):** add documents from the app (files, a folder, or drag and drop); a quieter
  top bar with a SETTINGS menu; plain words in the AI ACTIVITY screen, search, and the model picker; Claude's sign-in
  command with a COPY button.
- **For first-time users (v0.26.0, O0 part one):** a guide in plain words, one name for your notes (Bookshelf), "AI"
  instead of "agent" on screen, Hermes lights only once it's connected.
- **Feedback & problem reports (v0.25.0, updated v0.35.0):** a report you read in full, copy for webmail, or save and
  attach to an email.
- **Optional cloud AIs & costs (v0.24.0):** step-by-step guides in `⚙ SETTINGS` to connect Gemini, ChatGPT, Claude Code
  or Ollama; keys kept in the OS keychain; tokens, spend and limits shown when a cloud AI is connected.
- **One chat space (v0.23.0):** every AI in one chat with one history: by day, searchable, pinned, archived; switch
  AI mid-chat and the new one carries on.
- **Search by meaning (v0.21.0):** search finds notes and documents by what they mean, not only by their words, using
  a small model on your processor; briefing packs leave out notes that only share words with your question.
- **Review at scale (v0.20.0):** a digested chapter is one inbox card and one decision; tick cards to decide several
  at once; History undoes a whole batch or one note. **AGENTS** (in the inbox) sets each agent's trust (ask first,
  let new notes file themselves, or trusted) and shows a complete log of everything each agent did, at every level.
  The Librarian tidies a folder's notes as one proposal; the Reviewer marks notes it would drop before you read.
- **Long documents:** a textbook, handbook or long report can be digested into notes by the local model, section by
  section, with a coverage map showing every part was read. Every proposal opens in a reviewer where you keep, drop
  or edit each note before it's filed.
- **Any AI, same library:** chat with Claude Code, a model on your own computer (Sage OS runs llama.cpp itself),
  ChatGPT, Gemini or Ollama. Each message carries the notes and documents that match it, shown in a *Reading* strip
  next to it; ✕ on an item corrects the AI and leaves it out from then on.
- **Nothing enters without you:** agents propose notes; nothing is written until you approve it in the inbox
  (screened for secrets, undoable byte for byte). Google Docs, Sheets and Slides can be read through the Drive API
  (read-only). Windows and macOS; local only. Sync between devices and phone access are on the
  [roadmap](docs/ROADMAP.md).

| Read | For |
|---|---|
| [docs/MISSION.md](docs/MISSION.md) | Why it exists, pillars, principles, why "Sage" |
| [docs/STATUS.md](docs/STATUS.md) | What works, what's untested, known issues, next |
| [docs/company/](docs/company/README.md) | The company documents: one-pager, pitch outline, product, technology, market, business model, traction, risks, data room |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Phases and gates; the Bookshelf, architecture, sync and shared-hardware tracks |
| [docs/DEMO.md](docs/DEMO.md) | 5–7 minute demo script: prep checklist, walkthrough, fixes |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log: what was decided, why, costs, when to revisit |
| [CHANGELOG.md](CHANGELOG.md) | Version history: one version and tag per roadmap step that passes its gate |
| [docs/SAGE-OS-HANDOFF.md](docs/SAGE-OS-HANDOFF.md) | Context primer for a fresh session: architecture, agent model, knowledge-backend contract, reversed decisions, open questions |

## Run from source (developers)

**From a terminal:**

```
start.cmd
```

Opens http://127.0.0.1:8787 when ready (first run creates `hub\.venv` and builds `ui\dist`). The window
stays open while it runs. UI hot reload: keep the hub running, then `npm run dev` in `ui\` →
http://127.0.0.1:5173. A developer build of the desktop app (`npx tauri build` in `desktop\`, needs Rust and the MSVC
build tools) runs this checkout's hub instead of a bundled one.

**Releasing (maintainers):** bump the version in `hub/sage_os_hub/__init__.py`, `hub/pyproject.toml`,
`ui/package.json`, `ui/package-lock.json`, `desktop/package.json`, `desktop/package-lock.json`,
`desktop/src-tauri/Cargo.toml` and `desktop/src-tauri/tauri.conf.json`; add the version's section to CHANGELOG.md;
commit; tag `vX.Y.Z`; push the tag. GitHub Actions builds Windows and Mac, signs the updates (secrets
`TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`) and publishes the release that installed copies
update from (D38).

**Where your data lives** (D25): app data in `%APPDATA%\Sage OS` (Windows) or `~/Library/Application Support/Sage OS`
(Mac): databases, indexes, source copies, models, sign-ins, per computer. Your notes and files are in its
`Library` folder (`Notes/`, `Files/`); point the Library at a OneDrive / iCloud / Dropbox / Syncthing folder in
Bookshelf → **STORAGE** to have them on every device. An install from before 0.15 keeps `sage-os\data` until you
stop it and run `hub\.venv\Scripts\python -m sage_os_hub move-data`. Each install has its own device ID and name
(STORAGE → *This device*). The first start of 0.16 moved every record to new IDs once (Y1, D28), after backing up
the databases to `backups\pre-ulid-<time>` in app data.

**Needs:** Python 3.12+ and Node 20+. Everything else is optional: the Claude desktop app (for
`claude.exe`), a local model (install the engine and a model from **MODELS**, or point `[engine]` in
`config.local.toml` at an existing `llama-server` and GGUF folder), ChatGPT / Gemini keys in environment
variables (`[[models]]` in `config.toml`), Hermes Agent at `%LOCALAPPDATA%\hermes`.

**Google Docs, Sheets and Slides** (optional): create an OAuth client of type *Desktop app* in Google
Cloud (Drive API enabled, consent screen in testing mode with yourself as a test user), save its JSON as
`data/google-oauth-client.json`, then **Connect Google Drive** in Bookshelf → Sources and press Check for changes.

**On a Mac** (D21; for development, the PC stays home base): `./start.sh`. Copy
`config.local.example.toml` to `config.local.toml` (untracked) and set this machine's paths: it overrides
`config.toml`. Without Hermes or an NVIDIA GPU those panels show as down or empty; Claude works if the
`claude` CLI is installed and signed in (`claude auth login`).

**One-time Claude login** (the Agent SDK's CLI needs its own sign-in; `/login` inside a chat won't work). In the app,
CONNECT → Claude Code shows this command with a COPY button. Open a terminal (Mac: Command-Space, type *Terminal*,
Return; Windows: the Windows key, type *Terminal*, Enter) and run:

```
claude auth login
```

If the terminal says `claude` isn't found, use the full path. On a Mac it's usually `~/.local/bin/claude`. On Windows
with the Claude desktop app (PowerShell):

```
& "$env:LOCALAPPDATA\Packages\Claude_pzs8sxrjxfjjc\LocalCache\Roaming\Claude\claude-code\<newest>\claude.exe" auth login
```

Override the path Sage OS uses with `SAGE_OS_CLAUDE_CLI`.

## What's on screen

| Area | Source | Notes |
|---|---|---|
| Home (W2) | everything below, arranged library-first | left, the agent's planet with State / Model / Where and GPU meters, agents to switch to or connect; centre, **search** over notes and files (Ctrl K; Enter asks the local model) above the chat; right, inbox, digest progress, recent notes; bottom, a one-line systems strip. **Systems** (top) holds the board, GPU lane and Hermes |
| Claude Code pane | Claude Agent SDK, your subscription | session tabs, folder + model per session; tool requests → inbox; usage meter; shows a "Connect an agent" card until Claude Code is signed in |
| Chat pane | the **Chat** connector: any OpenAI-compatible endpoint (local engine, ChatGPT, Gemini, Ollama) | pick where and which model; the AI uses your notes and documents through Bookshelf tools; **Hermes** tab when Hermes is installed |
| Reading strip | briefing packs (K8, D20) | under each message: what was attached (◆ notes, ▤ documents) and what the AI opened itself (·read); ✕ = wrong or not relevant; 📖 toggles packs per chat |
| Review | an inbox card's **REVIEW** (K13, D24) | each proposed note rendered; keep / drop; edit title, body, tags with a live preview; approve only what you kept |
| Digests | `data/digest.db` (K12, D23) | Bookshelf → Sources → *Digest into notes* on a long document; Bookshelf → **DIGESTS**: a coverage map with one square per section, concepts covered, pause / resume / cancel; one inbox card per chapter |
| Models | `data/engine` | this computer's memory and GPU, the local engine (install, start, stop), a model catalog rated *fits / tight / too big*, models already on disk, connected cloud AIs |
| Inbox | Claude permissions, Hermes approvals, kanban `needs_input`, Bookshelf proposals, trust suggestions | allow once / session / deny + note; reply + unblock; a chapter is one card (approve all / reject all / review every part); tick cards to decide them together (one batch); held (secret-looking) proposals: reject / save anyway; *Filed for you*; **AI ACTIVITY**: trust levels, roles, Librarian, Reviewer, every AI's activity log |
| Board | `kanban.db` (read-only) | click a task for runs, comments, history |
| GPU lane | Windows GPU counters (any vendor), router `/models`, `psutil` | the Sage OS engine and any router model, VRAM/RAM, guardian sidecar |
| Top bar | health checks, guard logs | service lights (Hermes, Models, Guard; only once Hermes is connected), safety chip (red only on new blocks), $ USAGE, **REPORT A PROBLEM**, **? GUIDE** (how to start + tour), Library, theme, Motion |
| Bookshelf | `data/vault` (plain markdown), `data/sources/` (read-only copies) | search notes as you type (ranked, highlighted), read by folder, links by uid, format problems named, 🔒 sensitive notes kept out of search; History with exact undo; **Sources**: search and read your Drive copy, Sync now, see what was left out and why; **Build notes**: propose starter notes, ask an agent to draft concept notes; Open folder |

New here? **? GUIDE** explains why Sage OS exists and tours the screen (it opens by itself on a first visit;
`?guide` in the URL forces it). Click the `SAGE//OS` logo to replay the boot sequence.

## Layout

```
hub/sage_os_hub/   FastAPI app, WebSocket stream, SQLite store (data/hub.db)
  adapters/        kanban · system (gpu + health) · safety · sessions (read-only pollers)
  connectors/      agents and model servers behind one interface (DECISIONS D4)
    base.py        AgentConnector interface + errors
    claude.py      Claude Code sessions + permission callback → inbox
    hermes.py      each Hermes profile as an agent; hermes_api.py (gateway client, runtime pin),
                   hermes_chat.py (chat relay + approvals → inbox)
    models.py      ModelProvider: any OpenAI-compatible endpoint
  inbox.py         the approvals inbox
  knowledge/       Bookshelf: vault reader + contract checks (D9), FTS5 search index (D10),
                   proposals + single journaled writer with undo (D11), secret screening (D12),
                   agent tools + MCP endpoint (D16), source library (D15), notes from sources (D17)
ui/src/            React + Vite + Tailwind; themes in index.css; orbs in components/Orb.tsx
docs/              mission, status, roadmap, handoff
config.toml        ports, Hermes paths, poll intervals, agents + model servers, Claude workspaces, profile labels
```

## Safety properties

- Binds `127.0.0.1` only; rejects foreign `Host` headers and WebSocket origins. Remote access will go
  through Tailscale Serve (Phase 3), never a public port, and only for host names listed exactly in
  `[hub] remote_hosts` (no wildcards: anyone can publish a page on `*.ts.net`).
- Security headers on every response: a strict Content-Security-Policy (same-origin scripts and
  connections, no remote images, no framing), `X-Frame-Options: DENY`, `nosniff`, no referrer. No
  `/docs` or `/openapi.json`.
- Agent output is untrusted: chat markdown never auto-loads images; note text handed to agents is
  marked as data, not instructions; one agent can have at most 25 Bookshelf proposals waiting.
- Write routes require `X-Sage-OS: 1` plus a local Host and Origin; `hub/tests/test_app.py` checks every
  write route.
- Bookshelf screens agent proposals for secrets before storing anything; only you can *Save anyway*
  (DECISIONS D12).
- The hub never widens what an agent may do: Claude keeps its permission system, Hermes keeps the
  guardian and write guard, guard blocks can't be overridden from the UI.
- Reads Hermes' databases with SQLite `mode=ro` and imports no Hermes code; a startup smoke test
  (`/api/smoke`) names any Hermes surface an update broke.

## Tests

```
hub\.venv\Scripts\python -m pytest hub
cd ui && npm run build
```

## Working on this repo with Claude Code

`.claude/settings.json` runs a **git guardrails** hook (`.claude/hooks/git_guardrails.py`) before
every shell command and file edit in Claude Code sessions opened in this folder. It blocks
`git push`, `reset --hard`, `clean -f`, `branch -D` and discarding all local edits, and it blocks
edits to the guardrails themselves. Push yourself when you want a push.

To remove the guardrails, ask Claude: it runs `git_guardrails.py remove`, which prints exactly what
removal changes and changes nothing. You confirm by running the same command yourself in a terminal
and typing `REMOVE`:

```
hub\.venv\Scripts\python .claude\hooks\git_guardrails.py remove
```

Sessions started in another folder (e.g. a workspace one level up) don't load this project's
settings, so the hook doesn't apply to them (DECISIONS D13).
