import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { get, post } from "../api";
import type { ClaudePanel, EngineModel, EngineState, Panels, SearchResult, SemanticPanel, SourceHit } from "../types";
import { useOrbState } from "../useOrbState";
import type { Answering } from "./ChatSpace";
import { isMac, shortModel, useNow } from "../util";
import Orb from "./LazyOrb";
import { Snippet } from "./Bookshelf";
import { Ago, Meter, Num, Row } from "./Readout";
import { UsageBars } from "./Usage";

/** W2 (D35): the library-first home. Left, the AI answering you (planet, model, where it runs, usage) and a
 *  "Switch or connect an AI" button that opens the chat's AI picker (D42); centre, search over your Bookshelf and the
 *  conversation; right, what waits for you.
 *  The board, GPU lane and safety feed live under Systems. */

export type AgentKey = "local" | "claude";

const GB = 1024;
const SOLID = { background: "var(--color-cyan)", color: "var(--color-void)" };

const CAP_TOOLS: [string, string[]][] = [
  ["search notes", ["search_notes", "read_note"]],
  ["read sources", ["search_sources", "read_source"]],
  ["propose notes", ["propose_note", "list_proposals"]],
];

/** Left: the AI answering you, as a planet with live agent actions, its facts, and one-click local start. */
export function AgentPanel({ agent, answering, panels, lowPower, onModels, onSwitch, onConnect, onStartLocal }: {
  agent: AgentKey; answering: Answering; panels: Panels; lowPower?: boolean; onModels: () => void;
  onSwitch: () => void; onConnect: () => void; onStartLocal?: (modelId: string) => Promise<void> | void;
}) {
  const engine = panels.engine?.serving;
  const chats = panels.chat?.sessions ?? [];
  const g = panels.gpu?.gpu;
  const claude: ClaudePanel | undefined = panels.claude;
  const latest = [...(claude?.sessions ?? [])].sort((a, b) => b.updated - a.updated)[0];
  const game = panels.gamemode;
  const aside = game?.state === "aside" || game?.state === "micro";
  const waiting = answering === null && !engine;                       // a fresh install: no AI yet (D39)
  const cloud = !!answering && answering.agent !== "claude" && !answering.local;

  const [quickModel, setQuickModel] = useState<EngineModel | null>(null);
  const [startingQuick, setStartingQuick] = useState(false);

  // When no local model is running, find one on-disk model so the planet card offers 1-click Start & Chat (D53).
  useEffect(() => {
    if (engine || cloud || agent === "claude") { setQuickModel(null); return; }
    let alive = true;
    get<EngineState>("/api/engine").then((s) => {
      if (!alive || !s.binary || s.disabled) { setQuickModel(null); return; }
      const installed = [...(s.local ?? []), ...(s.catalog ?? []).filter((m) => m.installed && !(m as any).micro)]
        .filter((m) => m.fit !== "too big");
      setQuickModel(installed[0] ?? null);
    }).catch(() => {});
    return () => { alive = false; };
  }, [!!engine, cloud, agent, panels.engine?.binary]);

  const panePrefix = answering?.pane ?? (agent === "claude" ? "claude:" : "chat:");
  const claudeWaiting = agent === "claude" && !!claude?.sessions.some((s) => s.status === "waiting");
  const baseBusy = agent === "claude"
    ? !!claude?.sessions.some((s) => s.status === "running")
    : chats.some((s) => s.status === "running") || (!!engine && !engine.ready);
  const orb = useOrbState(waiting ? null : panePrefix, { busy: baseBusy, waiting: claudeWaiting });

  const state = waiting ? "idle" : (engine && !engine.ready && !cloud && agent === "local") ? "thinking" : orb.state;
  const label = waiting ? "NO MODEL YET" : agent === "claude"
    ? (state === "waiting" ? "WAITING ON YOU" : orb.activeTool ? orb.activeTool.name.toUpperCase() : state === "streaming" ? "WORKING" : orb.thinking ? "THINKING" : "IDLE")
    : cloud ? (orb.activeTool ? "USING TOOL" : orb.thinking ? "THINKING" : state === "streaming" ? "ANSWERING" : "IDLE")
    : (aside ? "PAUSED FOR A GAME" : !engine ? "NOT LOADED" : !engine.ready ? "LOADING" : orb.activeTool ? "USING TOOL" : orb.thinking ? "THINKING" : state === "streaming" ? "ANSWERING" : "IDLE");
  const title = waiting ? "Waiting" : agent === "claude" ? "Claude Code" : cloud ? answering!.label.split(" · ")[0] : "Local model";

  const runQuick = async () => {
    if (!quickModel || !onStartLocal) return;
    setStartingQuick(true);
    try { await onStartLocal(quickModel.id); } finally { setStartingQuick(false); }
  };

  return (
    <div className="flex min-h-0 flex-col gap-3" data-tour="agent">
      <section className={`panel min-h-0 ${agent === "claude" ? "claude" : ""}`} style={{ flex: "none" }}>
        <div className="panel-head">
          <span className={`tab ${waiting ? "!bg-mute" : ""}`}>{title}</span>
          {(orb.activeTool || orb.thinking || state === "streaming") && (
            <span className="ml-auto font-mono text-[10.5px] uppercase tracking-[.14em] text-cyan">
              {orb.activeTool ? "action" : orb.thinking ? "thinking" : "live"}
            </span>
          )}
        </div>
        <div className="panel-body flex flex-col items-center gap-3 [--orb:min(200px,22vh)]">
          <div className={waiting ? "opacity-40" : ""}>{/* only the planet dims while there's no AI; the button stays bright */}
            <Orb id={agent === "claude" ? "claude" : "local"} state={state} pulse={orb.pulse} tool={orb.tool}
              tone={agent === "claude" ? "claude" : "accent"} size="var(--orb)" lowPower={lowPower || waiting} />
          </div>

          {/* Live agent action pill right beneath the planet (D53) */}
          {!waiting && (orb.activeTool || orb.thinking) && (
            <div className="flex w-full items-center gap-2 border border-cyan/45 bg-cyan/10 px-2.5 py-1 font-mono text-[11px] text-cyan" data-testid="orb-live-action">
              <span className="h-1.5 w-1.5 flex-none rounded-full bg-cyan pulse-amber" />
              <span className="min-w-0 flex-1 truncate">
                {orb.activeTool ? orb.activeTool.label : "thinking…"}
              </span>
            </div>
          )}

          <div className="readout w-full text-[12px]">
            <Row k="State" v={label} hot={!["IDLE", "NOT LOADED", "NO MODEL YET"].includes(label)} />
            {waiting ? null : agent === "claude" ? <>
              <Row k="Model" v={latest?.model ?? "default"} />
              <Row k="Folder" v={latest ? latest.cwd.split(/[\\/]/).slice(-2).join("/") : "none yet"} />
              <Row k="Turns" v={String(latest?.turns ?? 0)} />
            </> : cloud ? <>
              <Row k="Model" v={shortModel(answering!.model ?? "")} />
              <Row k="Where" v="cloud" />
            </> : <>
              <Row k="Model" v={engine ? shortModel(engine.id) : game?.previous ? shortModel(game.previous) : "none loaded"} />
              <Row k="Where" v={isMac() ? "this Mac" : g ? "this PC, on the graphics card" : "this PC"} />
              <Row k="Chats" v={String(chats.length)} />
            </>}
          </div>

          {!waiting && !cloud && agent === "local" && (
            <div className="flex w-full flex-wrap gap-1">
              {CAP_TOOLS.map(([cap, tools]) => {
                const hot = !!orb.activeTool && tools.includes(orb.activeTool.name);
                return (
                  <span key={cap} className={`chip ${hot ? "border-cyan bg-cyan/15 text-cyan shadow-[0_0_10px_rgba(61,255,139,.25)]" : "mute"}`}>
                    {hot && "▸ "}{cap}
                  </span>
                );
              })}
            </div>
          )}

          {/* Recent agent actions ticker (D53) */}
          {!waiting && orb.recentActions.length > 0 && (
            <div className="flex w-full flex-col gap-1 border-t border-cyan/15 pt-2 font-mono text-[11px]" data-testid="orb-actions">
              <div className="kicker"><span>Agent actions</span><span>{orb.recentActions.length}</span></div>
              {orb.recentActions.slice(0, 3).map((a) => (
                <div key={a.id} className="flex items-center gap-1.5 truncate">
                  <span className={a.error ? "text-red" : a.done ? "text-cyan" : "text-amber"}>
                    {a.error ? "✕" : a.done ? "✓" : "◌"}
                  </span>
                  <span className={`min-w-0 flex-1 truncate ${a.done ? "text-ink/75" : "text-cyan"}`} title={a.label}>{a.label}</span>
                </div>
              ))}
            </div>
          )}

          {!waiting && <div className="w-full border-t border-cyan/15 pt-2">
            {agent === "claude" ? <>
              <div className="kicker"><span>Subscription</span><span>usage</span></div>
              <UsageBars usage={panels.claude_usage} />
            </> : cloud ? <p className="copy text-[12px] text-mute">Answers come from {answering!.label.split(" · ")[0]}; your reading pack goes with each message.</p>
            : g ? <>
              <div className="kicker"><span className="truncate" title={g.name}>{g.name.replace(/^NVIDIA GeForce |^AMD Radeon\(TM\) /, "")}</span><span>usage</span></div>
              <Meter label="memory" value={(g.vram_used_mb / GB).toFixed(1)} of={`${(g.vram_total_mb / GB).toFixed(1)} GB`} pct={(g.vram_used_mb / g.vram_total_mb) * 100} />
              <Meter label="busy" value={String(Math.round(g.util_pct ?? 0))} unit="%" pct={g.util_pct ?? 0} />
            </> : <p className="text-mute">No graphics card reading yet; models run on the processor.</p>}
          </div>}
          {waiting && <p className="copy m-0 text-center text-[12px] text-mute">The planet lights up when an AI is ready to talk.</p>}
          {!waiting && !cloud && agent === "local" && !engine && !aside && (
            quickModel && onStartLocal ? (
              <div className="flex w-full flex-col gap-1">
                <button className="chip h-8 w-full justify-center font-semibold" style={SOLID} disabled={startingQuick} onClick={runQuick}
                  title={`Start ${quickModel.label} and open a chat in one click`}>
                  {startingQuick ? "STARTING…" : `START ${shortModel(quickModel.label).slice(0, 18).toUpperCase()} & CHAT`}
                </button>
                <button className="text-[11px] text-mute hover:text-cyan" onClick={onModels}>all local models →</button>
              </div>
            ) : (
              <button className="chip w-full justify-center" onClick={onModels}>START A MODEL (MODELS)</button>
            )
          )}
          <div className="flex w-full flex-col gap-1.5" data-testid="switch-ai">
            <button className="chip h-8 w-full justify-center" onClick={waiting ? onConnect : onSwitch}
              title="Pick which AI answers: a model on this computer, ChatGPT, Gemini, Claude…">{waiting ? "CONNECT AN AI" : "SWITCH OR CONNECT AN AI"}</button>
            {!waiting && <button className="text-[11px] text-mute hover:text-cyan" onClick={onConnect}>connect another AI →</button>}
          </div>
        </div>
      </section>
    </div>
  );
}

/** Centre, top: search the library (notes and source files) as you type; or ask the local model. */
export function LibrarySearch({ panels, onOpenNote, onOpenSource, onAsk }: {
  panels: Panels; onOpenNote: (ref: string) => void; onOpenSource: (doc: { source: string; path: string }) => void;
  onAsk: (q: string) => void;
}) {
  const [q, setQ] = useState("");
  const [notes, setNotes] = useState<SearchResult | null>(null);
  const [files, setFiles] = useState<SourceHit[] | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const box = useRef<HTMLInputElement>(null);
  const query = q.trim();

  useEffect(() => {      // Ctrl+K anywhere puts you in the search box
    const key = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); box.current?.focus(); } };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  useEffect(() => {
    if (!query) { setNotes(null); setFiles(null); setErr(null); return; }
    let alive = true;
    const t = setTimeout(() => {
      get<SearchResult>(`/api/vault/search?q=${encodeURIComponent(query)}`).then((r) => { if (alive) { setNotes(r); setErr(null); } }).catch((e) => alive && setErr(String(e.message ?? e)));
      get<{ results: SourceHit[] }>(`/api/sources/search?q=${encodeURIComponent(query)}`).then((r) => alive && setFiles(r.results)).catch(() => alive && setFiles([]));
    }, 160);
    return () => { alive = false; clearTimeout(t); };
  }, [query]);

  const count = panels.vault?.count ?? 0;
  const fileCount = (panels.sources?.sources ?? []).reduce((n, s) => n + (s.files ?? 0), 0);
  const close = () => setQ("");
  const loading = !!query && notes === null && !err;

  return (
    <div className="relative flex-none" data-tour="search">
      <section className="panel" style={{ flex: "none" }}>
      <div className="panel-head">
        <span className="tab">Search</span>
        <span className="ml-auto flex items-baseline gap-3 normal-case tracking-normal text-mute">
          <span><Num className="text-[16px]">{count}</Num> notes</span>
          {fileCount > 0 && <span><Num className="text-[16px]">{fileCount}</Num> files</span>}
        </span>
      </div>
      <label className="flex items-center gap-3 px-3.5 py-2.5 focus-within:bg-cyan/5">
        <span aria-hidden className="glow-cyan font-dot text-[16px]">&gt;</span>
        <input ref={box} value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search your notes and files, or ask a question"
          onKeyDown={(e) => {
            if (e.key === "Escape") { e.stopPropagation(); close(); }
            if (e.key === "Enter" && query) { onAsk(query); close(); }
          }}
          placeholder="Search your notes and files, or ask a question"
          className="copy min-w-0 flex-1 bg-transparent text-[15px] text-ink outline-none placeholder:text-mute" />
        <span className="chip mute hidden sm:inline-flex">CTRL K</span>
      </label>
      <div className="flex flex-wrap items-center gap-x-3 border-t border-dashed border-cyan/10 px-3.5 py-1 text-[11px] uppercase tracking-[.16em] text-mute">
        <span>Type to search your notes · press Enter to ask your AI</span>
        <SearchMode s={panels.semantic} />
      </div>
      </section>
      {query && (
        <div className="panel inset-x-0 top-[calc(100%+4px)] max-h-[60vh] overflow-auto" role="listbox" aria-label="Search results"
          style={{ flex: "none", position: "absolute", zIndex: 20 }}>{/* .panel sets position: relative, unlayered */}
          <div className="panel-body flex flex-col gap-1">
            <button className="card text-left" onClick={() => { onAsk(query); close(); }}>
              <span className="text-cyan">Ask about it:</span> <span className="copy text-ink">"{query}"</span>
            </button>
            {err && <div className="text-red">{err}</div>}
            {loading && <div className="text-mute">searching<span className="dots" /></div>}
            {notes && notes.results.length === 0 && (files?.length ?? 0) === 0 && <div className="py-2 text-mute">Nothing in your notes or documents matches. Press Enter to ask your AI anyway.</div>}
            {notes && notes.results.slice(0, 8).map((h) => (
              <button key={h.ref} className="card text-left" onClick={() => { onOpenNote(h.ref); close(); }}>
                <div className="flex items-baseline gap-2"><span className="copy min-w-0 flex-1 truncate text-[13.5px] text-ink">{h.title}</span>
                  {h.match === "meaning" && <span className="text-[11px] text-cyan/80" title="Found by meaning: it doesn't use your words">≈ meaning</span>}
                  <span className="text-[11px] text-mute">note · {h.folder}</span></div>
                {h.snippet && <div className="copy mt-0.5 line-clamp-2 text-[12px] text-ink/70"><Snippet text={h.snippet} /></div>}
              </button>
            ))}
            {files && files.slice(0, 5).map((h) => (
              <button key={h.source + h.path} className="card text-left" onClick={() => { onOpenSource({ source: h.source, path: h.path }); close(); }}>
                <div className="flex items-baseline gap-2"><span className="copy min-w-0 flex-1 truncate text-[13.5px] text-ink">{h.title}</span>
                  {h.match === "meaning" && <span className="text-[11px] text-cyan/80" title="Found by meaning: it doesn't use your words">≈ meaning</span>}
                  <span className="text-[11px] text-mute">file · {h.source}</span></div>
                {h.match === "meaning" && h.snippet && <div className="copy mt-0.5 line-clamp-2 text-[12px] text-ink/70">{h.snippet}</div>}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/** How search works right now (K14): words only, words + meaning, indexing, or an offer to turn meaning on. */
function SearchMode({ s }: { s?: SemanticPanel }) {
  const [err, setErr] = useState<string | null>(null);
  if (!s) return null;
  const dl = s.download && (s.download.state === "running" || s.download.state === "queued") ? s.download : null;
  const turnOn = async () => {
    setErr(null);
    try { await post("/api/semantic/download"); } catch (e) { setErr(String((e as Error).message)); }
  };
  let body: ReactNode;
  if (dl) body = <>getting smart search ready <Num className="text-[13px]">{dl.total ? Math.round((dl.done / dl.total) * 100) : 0}</Num>%</>;
  else if (!s.installed) body = <>{s.download?.state === "failed" && <span className="mr-2 text-amber" title={s.download.error ?? ""}>download failed: {s.download.error}</span>}
    <button className="chip h-6 normal-case tracking-normal" onClick={turnOn}
    title={`Downloads EmbeddingGemma 300M (${Math.round(s.size / 1e6)} MB) once; it runs on the processor, not the graphics card`}>
    turn on smart search · {Math.round(s.size / 1e6)} MB</button></>;
  else if (s.state === "indexing") body = <span title="Smart search finds notes by what they mean, not only their words; it works on what's ready so far">
    {s.what === "documents" ? <>smart search · reading documents, <Num className="text-[13px]">{s.documents_left ?? 0}</Num> to go</>
      : <>reading notes <Num className="text-[13px]">{s.done ?? 0}</Num>/{s.total ?? "?"}</>}</span>;
  else if (s.state === "paused") body = <span title={s.reason ?? ""}>simple search · paused for a game</span>;
  else if (s.state === "error") body = <span className="text-amber" title={s.reason ?? ""}>simple search · smart search stopped</span>;
  else if (s.state === "ready" || s.notes > 0) body = <span className="text-cyan/80" title={`${s.notes} notes and ${s.documents} documents searchable by meaning`}>smart search on</span>;
  else body = <span>simple search</span>;
  return <span className="ml-auto normal-case tracking-normal">{body}{err && <span className="ml-2 text-red">{err}</span>}</span>;
}

/** Right: the digest in progress and the latest notes. (The inbox sits above them.) */
export function DigestStrip({ panels }: { panels: Panels }) {
  const jobs = (panels.digests?.jobs ?? []).filter((j) => j.status === "running" || j.status === "paused");
  if (!jobs.length) return null;
  return (
    <section className="panel" style={{ flex: "none" }}>
      <div className="panel-head"><span className="tab">Digesting</span></div>
      <div className="panel-body flex flex-col gap-2">
        {jobs.map((j) => {
          const pct = j.chapters_total ? (j.chapters_done / j.chapters_total) * 100 : 0;
          const drafted = (j.counts.drafted ?? 0) + (j.counts.empty ?? 0);      // failed sections aren't drafted
          const failed = j.counts.failed ?? 0;
          return (
            <div key={j.id}>
              <Row k="Book" v={j.title.replace(/_/g, " ").split(" -- ")[0]} />
              <Row k="Sections" v={`${drafted} / ${j.sections_total} drafted${failed ? `, ${failed} failed` : ""}`} hot={failed > 0} />
              <div className="mt-2"><Meter label={j.status === "paused" ? "chapters out · paused" : "chapters out for review"} value={String(j.chapters_done)} of={String(j.chapters_total)} pct={pct} /></div>
            </div>
          );
        })}
      </div>
    </section>
  );
}

/** "Books/Intermediate_Accounting__18th_Edition_…/Chapter 7 Valuation of Inventories" -> "Books · Chapter 7 Valuation of Inventories" */
function shelf(folder: string): string {
  const parts = folder.split("/").filter(Boolean);
  if (parts.length <= 1) return folder;
  return `${parts[0]} · ${parts[parts.length - 1].replace(/_+/g, " ").trim()}`;
}

export function RecentNotes({ panels, onOpenNote, onLibrary }: { panels: Panels; onOpenNote: (ref: string) => void; onLibrary: () => void }) {
  const now = useNow(60000);
  const notes = useMemo(() => [...(panels.vault?.notes ?? [])].filter((n) => !n.archived)
    .sort((a, b) => (Date.parse(b.updated ?? b.created ?? "") || 0) - (Date.parse(a.updated ?? a.created ?? "") || 0)).slice(0, 6), [panels.vault?.notes]);
  return (
    <section className="panel min-h-0">
      <div className="panel-head"><span className="tab">Recent notes</span><button className="chip mute ml-auto normal-case tracking-normal" onClick={onLibrary}>bookshelf</button></div>
      <div className="panel-body">
        {notes.length === 0 && <p className="text-mute">No notes yet. Add your documents in the Bookshelf; notes made from them show up here once you approve them.</p>}
        {notes.map((n) => {
          const when = Date.parse(n.updated ?? n.created ?? "");
          return (
            <button key={n.ref} onClick={() => onOpenNote(n.ref)} className="grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-3 border-b border-dashed border-cyan/10 px-0.5 py-1.5 text-left hover:bg-cyan/5">
              <span className="copy truncate text-[13.5px] text-ink">{n.title}</span>
              <span className="row-span-2 self-center">{when ? <Ago ts={when / 1000} now={now} /> : null}</span>
              <span className="truncate text-[11px] uppercase tracking-[.12em] text-mute" title={n.folder}>{shelf(n.folder)}{n.origin === "agent" ? " · written by an AI" : ""}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

/** Bottom: the machine in one line, in plain words (O0); the full dashboard is under Systems. Things that are fine and
 *  don't matter to a newcomer (game mode watching, Hermes not set up) stay out of it. */
export function SystemsStrip({ panels, onSystems }: { panels: Panels; onSystems: () => void }) {
  const g = panels.gpu?.gpu;
  const e = panels.engine?.serving;
  const game = panels.gamemode;
  const hermes = panels.health?.gateway.state;
  const item = (k: string, v: React.ReactNode) => (
    <span className="flex items-baseline gap-2"><span className="text-[11px] uppercase tracking-[.16em] text-mute">{k}</span><span className="font-mono text-[12px] text-ink/90">{v}</span></span>
  );
  return (
    <section className="panel flex-wrap items-center gap-x-6 gap-y-1 px-3.5 py-1.5 text-[12px]" style={{ flex: "none", flexDirection: "row" }} data-tour="systems-strip">
      {g && (
        <span className="flex items-center gap-2">
          <span className="text-[11px] uppercase tracking-[.16em] text-mute" title={/apple/i.test(g.name) ? "Memory, shared by the processor, graphics and local models" : "Memory on the graphics card, which local models use"}>{/apple/i.test(g.name) ? "Memory" : "Graphics memory"}</span>
          <span className="vram-bar w-20"><span className={`vram-fill ${g.vram_used_mb / g.vram_total_mb > .92 ? "hot" : ""}`} style={{ width: `${(g.vram_used_mb / g.vram_total_mb) * 100}%` }} /></span>
          <span className="text-[12px] text-mute"><Num className="text-[15px]">{(g.vram_used_mb / GB).toFixed(1)}</Num> / {(g.vram_total_mb / GB).toFixed(1)} GB</span>
        </span>
      )}
      {item("Model on this computer", e ? <><span className={`light ${e.ready ? "up" : "idle"} mr-1`} />{shortModel(e.id)}{e.ready ? "" : " · loading"}</> : <span className="text-mute">none running</span>)}
      {game && (game.state === "aside" || game.state === "micro") && item("Game mode", <span className="text-amber">paused for a game</span>)}
      {hermes && hermes !== "absent" && item("Hermes", hermes === "up" ? "running" : <span className={hermes === "down" ? "text-red" : "text-mute"}>{hermes === "down" ? "stopped" : "not running"}</span>)}
      <button className="chip mute ml-auto" onClick={onSystems} title="Tasks, the graphics card and the safety log">DETAILS</button>
    </section>
  );
}

/** Enter in the search box (or Quick Brief follow-up): start a chat with the running local model, or fall back to
 *  the first ready connected AI if no local model is loaded. -> the new chat's (thread's) id */
export async function askLocal(panels: Panels, text: string): Promise<{ id?: string; error?: string }> {
  const e = panels.engine?.serving;
  let body: { agent: string; provider?: string | null; model?: string | null } | null =
    e?.ready ? { agent: "chat", provider: "engine", model: e.id } : null;
  if (!body) {
    try {
      const { ais } = await get<{ ais: { agent: string; provider?: string | null; model?: string | null; ready?: boolean }[] }>("/api/ais");
      const pick = ais.find((a) => a.ready !== false && a.agent === "chat") ?? ais.find((a) => a.ready !== false);
      if (pick) body = { agent: pick.agent, provider: pick.provider ?? null, model: pick.model ?? null };
    } catch { /* fall through */ }
  }
  if (!body) return { error: "Start a local model first in MODELS (or connect an AI in ⚙ SETTINGS)." };
  try {
    const th = await post<{ id: string }>("/api/threads", body);
    await post(`/api/threads/${th.id}/send`, { text });
    return { id: th.id };
  } catch (err) {
    return { error: String((err as Error).message ?? err) };
  }
}
