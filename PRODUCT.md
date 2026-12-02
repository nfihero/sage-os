# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

(Shown in a Tauri desktop window on Windows, W1; the same React UI later ships as the Mac app (F1) and inside a phone shell (Y6).)

## Users

- **Primary (from 30 Nov 2026, D51): students and white-collar knowledge workers** (finance, accounting, research, analysis) who work heavily with PDFs, lecture slides, spreadsheets, and filings on an ordinary 8–16 GB laptop (no graphics card required, no terminal, no API keys).
- **Also: the owner, daily.** Uses Sage OS on both Mac and gaming PC; reviews digests, summarizes filings and readings, and optionally connects cloud AIs.
- **Wave 1 Testers.** Peers installing from the GitHub Pages download page on Mac or Windows, testing local Quick Brief + cited Bookshelf + Feedback / Report.

## Product Purpose

**Private local AI hub that grows a cited Bookshelf from everything you read and ask.** Run any local model already on your computer (or download one in a click), drop in PDFs, slide decks, spreadsheets, or filings → get fast, page-cited summaries (Quick Brief + chapter-by-chapter Deep Digest) and cited Q&A offline → save what matters from any document or chat into a personal Bookshelf that never changes without your OK and undoes byte for byte.

## Positioning

Independent, local-AI-first, private, and verifiable. Manages its own updatable `llama.cpp` runtime and automatically finds local GGUF/Ollama models already on disk; Quick Brief cites exact page/slide numbers and any brief or chat saves into the growing Bookshelf with one click (secret-screened, exact undo); optional cloud AIs (Gemini, ChatGPT, Claude Code) stay available inside Settings.

## Operating Context

- Open all day in a desktop window; closed to the tray, not quit.
- Core loop: drop a document → run **Quick Brief** (Executive Brief / Study Guide / Financial) or **Deep Digest** → ask follow-up questions with any local or connected AI → save takeaways (**Save to Bookshelf**, K9) so your knowledge base compounds over time.
- Shares the computer with games on gaming PCs; the local model steps aside when a game needs the GPU (G1).

## Capabilities and Constraints

- Library & Summarizer: plain-markdown Bookshelf + source documents; meaning-based local search; **Quick Brief** map-reduce summarizer with 3 styles and page citations (D51); **Deep Digest** chapter-by-chapter textbook notes (K12); **Save Chat to Bookshelf** (`K9`, D52); offline OCR (`S2`) landing in v0.37.0.
- Independent local engine: managed `llama.cpp` with visible build version & 1-click GitHub updates, two-card first-run choice (*Fast & Light* vs *Higher Quality*), automatic recursive discovery across LM Studio / Ollama / Hugging Face / Jan / GPT4All / Hermes + `+ ADD MODEL FOLDER` (D52); optional Cloud AIs (Gemini, ChatGPT, Claude Code, Ollama) tucked inside Settings.
- Inbox & Undo: 1-click Save on Quick Briefs and chats; Inbox review on Deep Digests / agent proposals; secret screening before disk; exact byte-for-byte undo in History.
- Desktop app with tray and signed auto-updates; phone layout works (375 px wide); keyboard shortcuts (Ctrl+K search).
- Clean independent hub surface: external Hermes sessions stay out of the chat rail (`CLEAN UP` bulk archive available), and Systems / unfinished device-sync UI stay hidden until applicable.

## Brand Commitments

- Name: **Sage OS**.
- Keep: the **agent planet card** (WebGL point-cloud planet, its State / Model / Where readouts and dot-matrix usage meters), which the owner likes most; **dot-matrix numerals** (Doto) for clocks and readouts; the **boot screen** at startup.
- **Keep the incumbent phosphor terminal world** (11 Oct 2026). A replacement "SAGE situation display" world was mocked up and rejected by the owner as too basic and for losing the planet card. Changes are refinements that make the rest of the interface match the planet card and the clock; the rolling CRT refresh line is removed.
- Not committed: the SAGE//OS wordmark styling and the Phosphor / Tron / Amber theme switch may be refined.

## Evidence on Hand

Real content only: the owner's library (≈165 notes, ≈570 source files), textbook digests (Kieso *Intermediate Accounting*), inbox cards, chats, GPU readings. No customers, testimonials or metrics exist; none may be invented.

## Product Principles

1. **The library is the point.** Search and asking come first; machinery is one click away.
2. **Nothing enters without you.** Agents propose; the user files; every change can be undone exactly.
3. **Calm for long sessions.** Motion only when it means something (an agent's state, a change); nothing loops for decoration.
4. **Not connected is not broken.** Missing pieces are quiet invitations, never alarms.
5. **Any AI, same library.** No single model is privileged in the interface.

## Accessibility & Inclusion

Long daily sessions: readable text (11 px floor, sans for sentences), visible keyboard focus, honour reduced motion, WCAG AA contrast on the dark theme.
