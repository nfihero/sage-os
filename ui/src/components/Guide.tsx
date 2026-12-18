import { useEffect, useLayoutEffect, useState } from "react";
import { get } from "../api";
import type { EngineModel, EngineState, Panels } from "../types";
import { shortModel } from "../util";
import AddDocs from "./AddDocs";
import type { ConnectSection } from "./Connect";
import { GoogleCard } from "./Sources";

/**
 * First-open Setup Wizard & Interactive Guide (D18, D54):
 * 1) Set up Local AI & optional Cloud AIs side-by-side (connected accounts, no Sage OS server).
 * 2) Connect local documents or Google Drive (read-only) for Inbox Quick Brief ingestion.
 * 3) Feature map + live spotlight tour of every panel (including the IDE Terminal).
 */

const SEEN = "sageos.guide.v2";
const SOLID = { background: "var(--color-cyan)", color: "var(--color-void)" };

export function guideSeen(): boolean {
  try { return !!localStorage.getItem(SEEN) && !new URLSearchParams(location.search).has("guide"); } catch { return false; }
}
function markSeen() {
  try { localStorage.setItem(SEEN, "1"); } catch { /* private mode */ }
}

const MAP: [string, string, string][] = [
  ["Planet Card (left)", "Your active AI", "Shows live thinking, tool calls, and 1-click Start & Chat for on-disk local models."],
  ["Chat + IDE Terminal", "Ask & watch it work", "Every answer cites your files. Expand TERMINAL below the chat for live thinking, tool calls, and Engine Logs."],
  ["SUMMARIZE (top bar)", "Quick Briefs", "Drop any PDF, slides, or filing for an Executive Brief, Study Guide, or Financial summary — always picks your chosen model."],
  ["BOOKSHELF (top bar)", "Notes & Sources", "Your private markdown notes, connected folders/Google Drive, Deep Digests, and byte-exact Undo history."],
  ["INBOX (right)", "Approve before filing", "New Google Drive briefs, Deep Digests, and AI-suggested notes wait here until you Approve or Reject."],
  ["SEARCH (top centre)", "Find by meaning", "Press Ctrl/⌘+K anywhere to search notes and documents, or press Enter to ask your AI directly."],
];

type Step = { target: string; title: string; body: string };
const STEPS: Step[] = [
  { target: '[data-tour="agent"]', title: "Your AI & Planet Card",
    body: "Start a local model in one click right here. While answering, the planet pulses and lists every tool action it takes." },
  { target: '[data-testid="agent-terminal"]', title: "IDE Terminal (thinking & work)",
    body: "Expand TERMINAL beneath any chat to inspect live model thinking, each source search or note draft, and optional raw llama-server logs." },
  { target: '[data-tour="brief"]', title: "Summarize any document",
    body: "Drop a PDF, slide deck, or filing for a cited Executive Brief, Study Guide, or Financial summary using the model you choose." },
  { target: '[data-tour="search"]', title: "Search and ask",
    body: "Type to search your notes and documents by meaning. Press Enter to ask your AI; under its reply you'll see what it read." },
  { target: '[data-tour="inbox"]', title: "Inbox: things that need your OK",
    body: "New Google Drive briefs, textbook digests, and AI-drafted notes arrive here so you can approve, edit, or reject before anything is filed." },
  { target: '[data-testid="bookshelf-open"]', title: "Bookshelf: your notes and files",
    body: "Browse saved briefs, connect Google Drive (read-only) or local folders, run Deep Digests, and undo any save byte for byte." },
  { target: '[data-tour="guide"]', title: "Reopen this guide anytime",
    body: "Click ? GUIDE whenever you want to add another AI, connect Google Drive, or replay this tour." },
];

type ConnInfo = {
  engine: { installed: boolean; serving: { id: string; ready: boolean } | null };
  claude: { connected: boolean; cli: boolean; logged_in: boolean | null };
  ollama: { connected: boolean };
  cloud: { id: string; label: string; connected: boolean }[];
};

export default function Guide({ open, panels, onClose, onBookshelf, onModels, onConnect, onStartLocal }: {
  open: "why" | "tour" | null; panels: Panels; onClose: () => void; onBookshelf: () => void;
  onModels?: () => void; onConnect?: (s?: ConnectSection) => void; onStartLocal?: (modelId: string) => Promise<void> | void;
}) {
  const [mode, setMode] = useState<"why" | "tour" | null>(open);
  const [tab, setTab] = useState<0 | 1 | 2>(0);
  const [eng, setEng] = useState<EngineState | null>(null);
  const [conn, setConn] = useState<ConnInfo | null>(null);
  const [starting, setStarting] = useState(false);

  useEffect(() => { setMode(open); if (open === "why") setTab(0); }, [open]);
  useEffect(() => {
    if (!mode) return;
    get<EngineState>("/api/engine").then(setEng).catch(() => {});
    get<ConnInfo>("/api/connections").then(setConn).catch(() => {});
    const esc = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [mode, panels.engine?.serving?.id]);

  const close = () => { markSeen(); onClose(); };

  if (!mode) return null;
  if (mode === "tour") return <Tour onDone={close} />;

  const notes = panels.vault?.count ?? 0;
  const docs = (panels.sources?.sources ?? []).reduce((n, s) => n + s.files, 0);
  const waiting = (panels.inbox ?? []).length;
  const localModels: EngineModel[] = [
    ...(eng?.local ?? []),
    ...(eng?.catalog ?? []).filter((m) => m.installed && !(m as any).micro),
  ].filter((m) => m.fit !== "too big");
  const firstLocal = localModels[0] ?? null;
  const serving = panels.engine?.serving ?? eng?.serving;
  const cloudConnected = (conn?.cloud ?? []).filter((c) => c.connected);
  const hasAnyAi = !!serving || localModels.length > 0 || cloudConnected.length > 0 || !!conn?.claude?.logged_in || !!conn?.ollama?.connected;

  const startQuick = async () => {
    if (!firstLocal || !onStartLocal) return;
    setStarting(true);
    try {
      await onStartLocal(firstLocal.id);
      close();
    } finally {
      setStarting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex justify-center overflow-auto bg-void/75 p-3 backdrop-blur-sm sm:p-6" onClick={close}>
      <div className="panel guide my-auto h-auto w-full max-w-[960px] flex-none" onClick={(e) => e.stopPropagation()}
        role="dialog" aria-modal="true" aria-labelledby="guide-title" data-testid="guide">
        <div className="panel-head">
          <span className="tab">SETUP &amp; GUIDE</span>
          <span className="min-w-0 flex-1 truncate normal-case tracking-normal text-mute">
            local &amp; cloud AI setup · read-only Drive · workspace tour
          </span>
          <button onClick={close} className="ml-auto text-mute hover:text-cyan" aria-label="close guide">✕</button>
        </div>

        {/* Step selector */}
        <div className="flex flex-wrap gap-1.5 border-b border-cyan/20 px-5 py-2.5">
          {[
            [0, "1 · AI Setup (Local & Cloud)", hasAnyAi ? "✓" : ""],
            [1, "2 · Documents & Google Drive", docs > 0 || panels.sources?.google?.connected ? "✓" : ""],
            [2, "3 · How to Use Sage OS", ""],
          ].map(([idx, label, check]) => (
            <button key={String(idx)} onClick={() => setTab(idx as 0 | 1 | 2)}
              className={`chip h-7 px-3 ${tab === idx ? "" : "mute"}`}
              style={tab === idx ? SOLID : undefined}>
              {label}{check ? ` ${check}` : ""}
            </button>
          ))}
        </div>

        <div className="flex flex-col gap-5 p-5 sm:p-6">
          {tab === 0 && (
            <>
              <div>
                <h1 id="guide-title" className="display glow-cyan m-0 text-[clamp(22px,3vw,32px)] leading-tight tracking-[.05em]">
                  Choose how Sage OS thinks
                </h1>
                <p className="copy mt-1.5 text-[13.5px] text-ink/85">
                  No Sage OS account needed — everything stays on this computer. Set up a private local model, connect cloud accounts you already use, or both.
                </p>
              </div>

              <div className="grid gap-4 md:grid-cols-2">
                {/* Local AI Card */}
                <div className="flex flex-col gap-3 border border-cyan/45 bg-cyan/[.04] p-4">
                  <div className="flex items-center gap-2">
                    <span className={`light ${serving?.ready || localModels.length > 0 ? "up" : "idle"}`} />
                    <span className="display text-[14px] tracking-[.1em] text-cyan">LOCAL AI · FREE &amp; PRIVATE</span>
                  </div>
                  <p className="copy m-0 text-[13px] leading-snug text-ink/80">
                    Runs directly on this computer with <code>llama.cpp</code>. Nothing leaves your machine — works offline on laptops (Qwen 3.5 4B is ~2.7 GB).
                  </p>
                  <div className="copy text-[12px] text-mute">
                    {serving ? <>Running: <b className="text-cyan">{shortModel(serving.id)}</b></>
                      : localModels.length > 0 ? <>Found <b className="text-ink">{localModels.length}</b> local model{localModels.length === 1 ? "" : "s"} on disk ({shortModel(firstLocal!.label)}).</>
                      : "No local model downloaded yet."}
                  </div>
                  <div className="mt-auto flex flex-wrap gap-2 pt-1">
                    {!serving && firstLocal && onStartLocal && (
                      <button className="chip h-8 px-3 font-semibold" style={SOLID} disabled={starting} onClick={startQuick}>
                        {starting ? "STARTING…" : `START ${shortModel(firstLocal.label).slice(0, 16).toUpperCase()} & CHAT`}
                      </button>
                    )}
                    {onModels && (
                      <button className="chip h-8 px-3" style={!firstLocal && !serving ? SOLID : undefined}
                        onClick={() => { markSeen(); onClose(); onModels(); }}>
                        {localModels.length > 0 ? "ALL LOCAL MODELS →" : "DOWNLOAD LOCAL MODEL →"}
                      </button>
                    )}
                  </div>
                </div>

                {/* Cloud AI Card */}
                <div className="flex flex-col gap-3 border border-cyan/25 bg-void/40 p-4">
                  <div className="flex items-center gap-2">
                    <span className={`light ${cloudConnected.length > 0 || conn?.claude?.logged_in ? "up" : "idle"}`} />
                    <span className="display text-[14px] tracking-[.1em] text-ink">CLOUD AIs · OPTIONAL SIGN-IN</span>
                  </div>
                  <p className="copy m-0 text-[13px] leading-snug text-ink/75">
                    Connect Gemini (free tier), ChatGPT, or your Claude plan for heavier reasoning. Keys stay in your OS keychain and are only used when you explicitly pick them.
                  </p>
                  <div className="grid grid-cols-2 gap-1.5">
                    {([
                      ["gemini", "Gemini", conn?.cloud.some((c) => c.id === "gemini" && c.connected)],
                      ["openai", "ChatGPT", conn?.cloud.some((c) => c.id === "openai" && c.connected)],
                      ["claude", "Claude Code", !!conn?.claude?.logged_in],
                      ["ollama", "Ollama", !!conn?.ollama?.connected],
                    ] as [ConnectSection, string, boolean][]).map(([sec, name, ok]) => (
                      <button key={sec} className={`chip h-8 justify-between px-2.5 ${ok ? "" : "mute"}`}
                        onClick={() => { markSeen(); onClose(); onConnect?.(sec); }}>
                        <span>{name}</span>
                        <span className="text-[10.5px]">{ok ? "✓ connected" : "connect →"}</span>
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </>
          )}

          {tab === 1 && (
            <>
              <div>
                <h1 id="guide-title" className="display glow-cyan m-0 text-[clamp(22px,3vw,30px)] leading-tight tracking-[.05em]">
                  Connect your documents (read-only)
                </h1>
                <p className="copy mt-1.5 text-[13.5px] text-ink/85">
                  Drop PDFs, lecture slides, or filings directly into Sage OS, or sign in with Google Drive (read-only) so new files automatically land in your Inbox as local Quick Briefs.
                </p>
              </div>
              <div className="grid gap-4 md:grid-cols-2">
                <div className="flex flex-col gap-2">
                  <div className="display text-[12px] tracking-[.14em] text-cyan">LOCAL FILES &amp; FOLDERS</div>
                  <AddDocs />
                </div>
                <div className="flex flex-col gap-2">
                  <div className="display text-[12px] tracking-[.14em] text-cyan">GOOGLE DRIVE (READ-ONLY)</div>
                  {panels.sources?.google ? (
                    <GoogleCard g={panels.sources.google} />
                  ) : (
                    <p className="copy text-[12.5px] text-mute">Open Bookshelf → Sources to manage Google Drive.</p>
                  )}
                </div>
              </div>
            </>
          )}

          {tab === 2 && (
            <>
              <div>
                <h1 id="guide-title" className="display glow-cyan m-0 text-[clamp(22px,3vw,30px)] leading-tight tracking-[.05em]">
                  How to traverse Sage OS
                </h1>
                <p className="copy mt-1.5 text-[13.5px] text-ink/85">
                  Every area of the workspace has one job. Nothing is ever saved to your Bookshelf without your approval, and every save can be undone byte for byte.
                </p>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {MAP.map(([where, role, desc]) => (
                  <div key={where} className="border-l-2 border-cyan/40 bg-cyan/[.02] px-3 py-2">
                    <div className="flex items-baseline gap-2">
                      <span className="display text-[12.5px] tracking-[.08em] text-cyan">{where}</span>
                      <span className="copy text-[11.5px] text-mute">· {role}</span>
                    </div>
                    <p className="copy mb-0 mt-1 text-[12.5px] leading-snug text-ink/80">{desc}</p>
                  </div>
                ))}
              </div>
            </>
          )}

          <section className="flex flex-wrap items-center gap-3 border-t border-cyan/20 pt-4">
            <div className="readout flex flex-wrap gap-x-5 gap-y-1 text-[12px] text-ink/85" data-testid="guide-now">
              <span><span className="font-dot text-[16px] text-cyan">{notes}</span> notes</span>
              <span><span className="font-dot text-[16px] text-cyan">{docs}</span> documents</span>
              <span><span className="font-dot text-[16px] text-amber">{waiting}</span> waiting in Inbox</span>
            </div>
            <div className="ml-auto flex flex-wrap gap-2">
              {tab > 0 && <button className="chip mute h-8 px-3" onClick={() => setTab((tab - 1) as 0 | 1 | 2)}>← BACK</button>}
              {tab < 2 ? (
                <button className="chip h-8 px-4 font-semibold" style={SOLID} onClick={() => setTab((tab + 1) as 0 | 1 | 2)}>
                  NEXT STEP →
                </button>
              ) : (
                <>
                  <button className="chip mute h-8 px-3" onClick={() => { markSeen(); onClose(); onBookshelf(); }}>OPEN BOOKSHELF</button>
                  <button className="chip amber h-8 px-4 font-semibold" onClick={() => setMode("tour")} data-testid="guide-tour" autoFocus>
                    TAKE INTERACTIVE TOUR →
                  </button>
                </>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

/** Spotlights one panel at a time with a short explanation next to it. */
function Tour({ onDone }: { onDone: () => void }) {
  const [i, setI] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);
  const step = STEPS[i];
  const last = i === STEPS.length - 1;

  useLayoutEffect(() => {
    const measure = () => {
      const el = document.querySelector(step.target);
      const r = el?.getBoundingClientRect();
      setRect(r && r.width > 0 && r.height > 0 ? r : null);    // hidden on this layout (phone tabs): centre the card
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(document.body);
    const el = document.querySelector(step.target);
    if (el) ro.observe(el);
    const settle = setTimeout(measure, 600);
    window.addEventListener("resize", measure);
    return () => { ro.disconnect(); clearTimeout(settle); window.removeEventListener("resize", measure); };
  }, [i]);
  useEffect(() => {
    const keys = (e: KeyboardEvent) => {
      if (e.key === "Enter" && (e.target as HTMLElement)?.closest?.("button")) return;
      if (e.key === "ArrowRight" || e.key === "Enter") { e.preventDefault(); last ? onDone() : setI(i + 1); }
      if (e.key === "ArrowLeft" && i > 0) setI(i - 1);
    };
    window.addEventListener("keydown", keys);
    return () => window.removeEventListener("keydown", keys);
  }, [i]);

  const W = Math.min(340, window.innerWidth - 24), pad = 14;
  let style: React.CSSProperties = { left: (window.innerWidth - W) / 2, top: Math.max(12, window.innerHeight / 2 - 120), width: W };
  if (rect) {
    const vw = window.innerWidth, vh = window.innerHeight;
    const top = Math.min(Math.max(12, rect.top), vh - 260);
    if (rect.right + pad + W < vw) style = { left: rect.right + pad, top, width: W };
    else if (rect.left - pad - W > 0) style = { left: rect.left - pad - W, top, width: W };
    else if (rect.bottom + 220 < vh) style = { left: Math.min(Math.max(12, rect.left), vw - W - 12), top: rect.bottom + pad, width: W };
    else style = { left: Math.min(Math.max(12, rect.left), vw - W - 12), top: Math.max(12, rect.top - 230), width: W };
  }

  return (
    <div className="fixed inset-0 z-50" onClick={onDone} data-testid="tour">
      {rect ? (
        <div className="tour-spot" style={{ left: rect.left - 6, top: rect.top - 6, width: rect.width + 12, height: rect.height + 12 }} />
      ) : <div className="absolute inset-0 bg-void/75" />}
      <div key={i} className="panel tour-card absolute h-auto flex-none" style={style} onClick={(e) => e.stopPropagation()}
        role="dialog" aria-live="polite" aria-label={step.title}>
        <div className="flex flex-col gap-2 p-4">
          <div className="readout text-[11px] text-mute">STEP {i + 1} OF {STEPS.length}</div>
          <div className="display glow-cyan text-[15px]">{step.title}</div>
          <p className="text-[12.5px] leading-relaxed text-ink/90">{step.body}</p>
          <div className="mt-1 flex items-center gap-2">
            <button className="text-[11px] text-mute hover:text-cyan" onClick={onDone}>skip tour</button>
            <span className="ml-auto flex gap-2">
              {i > 0 && <button className="chip mute" onClick={() => setI(i - 1)}>← BACK</button>}
              <button className="chip amber" onClick={() => (last ? onDone() : setI(i + 1))} autoFocus data-testid="tour-next">
                {last ? "DONE" : "NEXT →"}
              </button>
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
