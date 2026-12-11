import { useEffect, useMemo, useRef, useState } from "react";
import { get } from "../api";
import type { ChatItem } from "../types";

const TOOL_LABEL: Record<string, string> = {
  search_notes: "search notes",
  read_note: "read note",
  search_sources: "search docs",
  read_source: "read doc",
  propose_note: "draft note",
  list_proposals: "check proposals",
};

export function toolActionLabel(tool: string, input?: Record<string, any>): string {
  const base = TOOL_LABEL[tool] ?? tool;
  if (!input) return base;
  const detail = input.query ?? input.path ?? input.uid ?? input.summary ?? "";
  const short = String(detail).trim().slice(0, 48);
  return short ? `${base}: ${short}` : base;
}

type ActionStep = {
  id: string;
  tool: string;
  summary: string;
  input: any;
  result?: string;
  error?: boolean;
  done: boolean;
};

type TurnLog = {
  index: number;
  prompt: string;
  thoughts: string[];
  actions: ActionStep[];
  ms?: number;
  tokensIn?: number;
  tokensOut?: number;
  active: boolean;
};

function groupTurns(items: ChatItem[], busy: boolean, liveThinking: string): TurnLog[] {
  const turns: TurnLog[] = [];
  let cur: TurnLog | null = null;
  const byCallId = new Map<string, ActionStep>();

  const ensureTurn = () => {
    if (!cur) {
      cur = { index: turns.length + 1, prompt: "", thoughts: [], actions: [], active: false };
      turns.push(cur);
    }
    return cur;
  };

  for (const it of items) {
    const d = it.data ?? {};
    if (it.kind === "user") {
      cur = { index: turns.length + 1, prompt: String(d.text ?? "").trim(), thoughts: [], actions: [], active: false };
      turns.push(cur);
    } else if (it.kind === "thinking") {
      const t = String(d.text ?? "").trim();
      if (t) ensureTurn().thoughts.push(t);
    } else if (it.kind === "tool_use") {
      const t = ensureTurn();
      const step: ActionStep = {
        id: String(d.id ?? it.id),
        tool: String(d.tool ?? "tool"),
        summary: String(d.summary ?? ""),
        input: d.input,
        done: false,
      };
      t.actions.push(step);
      byCallId.set(step.id, step);
    } else if (it.kind === "tool_result") {
      const step = byCallId.get(String(d.id ?? ""));
      if (step) {
        step.result = String(d.text ?? "");
        step.error = !!d.error;
        step.done = true;
      }
    } else if (it.kind === "note" && d.turn_end && cur) {
      cur.ms = typeof d.ms === "number" ? d.ms : undefined;
      cur.tokensIn = typeof d.in === "number" ? d.in : undefined;
      cur.tokensOut = typeof d.out === "number" ? d.out : undefined;
    }
  }

  if ((busy || liveThinking) && turns.length === 0) {
    turns.push({ index: 1, prompt: "", thoughts: [], actions: [], active: true });
  }
  if (turns.length > 0 && busy) {
    turns[turns.length - 1].active = true;
  }
  return turns;
}

/** IDE-style collapsible terminal docked beneath the chat (D53):
 *  - Activity tab: live model thinking stream + each tool action & result, collapsible per turn.
 *  - Engine Logs tab (toggle): raw llama-server stdout/stderr tail from GET /api/engine/logs. */
export default function AgentTerminal({ items, liveThinking, busy, isLocal }: {
  items: ChatItem[]; liveThinking: string; busy: boolean; isLocal?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [userToggled, setUserToggled] = useState(false);
  const [tab, setTab] = useState<"activity" | "logs">("activity");
  const [openTurns, setOpenTurns] = useState<Record<number, boolean>>({});
  const [openSteps, setOpenSteps] = useState<Record<string, boolean>>({});
  const [logs, setLogs] = useState<{ lines: string[]; running: boolean; model: string | null } | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const turns = useMemo(() => groupTurns(items, busy, liveThinking), [items, busy, liveThinking]);
  const totalActions = useMemo(() => turns.reduce((n, t) => n + t.actions.length, 0), [turns]);
  const totalThoughts = useMemo(() => turns.reduce((n, t) => n + t.thoughts.length, 0), [turns]);
  const latest = turns[turns.length - 1];
  const runningStep = latest?.actions.find((a) => !a.done);

  // Auto-open the terminal when live thinking or a tool action starts, unless the user manually collapsed it.
  useEffect(() => {
    if (!userToggled && (liveThinking.length > 0 || runningStep)) {
      setOpen(true);
    }
  }, [liveThinking.length > 0, !!runningStep, userToggled]);

  // Auto-scroll activity terminal to bottom while streaming.
  useEffect(() => {
    if (open && tab === "activity" && bodyRef.current) {
      bodyRef.current.scrollTop = bodyRef.current.scrollHeight;
    }
  }, [open, tab, liveThinking, totalActions, totalThoughts]);

  // Poll raw engine logs only when the Engine Logs tab is open.
  const loadLogs = () => {
    get<{ lines: string[]; running: boolean; model: string | null }>("/api/engine/logs?lines=150")
      .then(setLogs)
      .catch(() => setLogs({ lines: [], running: false, model: null }));
  };
  useEffect(() => {
    if (!open || tab !== "logs") return;
    loadLogs();
    const id = setInterval(loadLogs, 2500);
    return () => clearInterval(id);
  }, [open, tab]);

  const toggleOpen = () => {
    setUserToggled(true);
    setOpen((v) => !v);
  };

  const statusText = runningStep
    ? `RUNNING ${toolActionLabel(runningStep.tool, runningStep.input)}`
    : busy && liveThinking
      ? "THINKING…"
      : busy
        ? "WORKING…"
        : totalActions > 0 || totalThoughts > 0
          ? `${totalActions} action${totalActions === 1 ? "" : "s"}${totalThoughts ? ` · ${totalThoughts} thought${totalThoughts === 1 ? "" : "s"}` : ""}`
          : "ready";

  return (
    <div className="flex flex-none flex-col border-t border-cyan/30 bg-[#010a05]" data-testid="agent-terminal">
      {/* IDE terminal header bar */}
      <div className="flex flex-wrap items-center gap-2 px-2.5 py-1 text-[11px]">
        <button onClick={toggleOpen} className="display flex items-center gap-1.5 tracking-[.16em] text-cyan hover:text-ink"
          aria-expanded={open} aria-label="Toggle agent terminal">
          <span>{open ? "▾" : "▸"}</span>
          <span>TERMINAL</span>
        </button>
        <span className={`min-w-0 flex-1 truncate font-mono text-[11px] ${busy ? "text-cyan" : "text-mute"}`}>
          {busy && <span className="mr-1.5 inline-block h-1.5 w-1.5 rounded-full bg-cyan align-middle pulse-amber" />}
          {statusText}
        </span>
        {open && (
          <div className="flex items-center gap-1">
            <button className={`chip h-5 text-[10px] ${tab === "activity" ? "" : "mute"}`} onClick={() => setTab("activity")}>
              THINKING &amp; WORK
            </button>
            {isLocal !== false && (
              <button className={`chip h-5 text-[10px] ${tab === "logs" ? "" : "mute"}`} onClick={() => setTab("logs")}>
                ENGINE LOGS
              </button>
            )}
          </div>
        )}
        <button className="text-[11px] text-mute hover:text-cyan" onClick={toggleOpen} title={open ? "Collapse terminal" : "Expand terminal"}>
          {open ? "▼" : "▲"}
        </button>
      </div>

      {/* Terminal body */}
      {open && (
        <div ref={bodyRef} className="max-h-[210px] min-h-[110px] overflow-auto border-t border-cyan/15 px-3 py-2 font-mono text-[11.5px] leading-relaxed">
          {tab === "activity" ? (
            turns.length === 0 || (totalActions === 0 && totalThoughts === 0 && !liveThinking && !busy) ? (
              <div className="text-mute">
                $ waiting for next turn — model thinking, source searches, and note drafts stream here.
              </div>
            ) : (
              <div className="flex flex-col gap-2">
                {turns.map((turn, idx) => {
                  const isLast = idx === turns.length - 1;
                  const hasWork = turn.thoughts.length > 0 || turn.actions.length > 0 || (isLast && (!!liveThinking || busy));
                  if (!hasWork) return null;
                  const expanded = openTurns[turn.index] ?? isLast;
                  return (
                    <div key={turn.index} className="border-l border-cyan/25 pl-2.5">
                      <button
                        className="flex w-full items-baseline gap-2 text-left text-[11px] text-ink/85 hover:text-cyan"
                        onClick={() => setOpenTurns((m) => ({ ...m, [turn.index]: !expanded }))}
                      >
                        <span className="text-cyan">{expanded ? "▾" : "▸"}</span>
                        <span className="text-cyan/90">turn {turn.index}</span>
                        {turn.prompt && <span className="min-w-0 flex-1 truncate text-mute">"{turn.prompt.slice(0, 64)}"</span>}
                        <span className="flex-none text-mute">
                          {turn.actions.length > 0 ? `${turn.actions.length} act` : ""}
                          {turn.ms ? `${turn.actions.length ? " · " : ""}${(turn.ms / 1000).toFixed(1)}s` : ""}
                          {turn.tokensOut ? ` · ${turn.tokensOut} tok` : ""}
                        </span>
                      </button>

                      {expanded && (
                        <div className="mt-1.5 flex flex-col gap-1.5">
                          {turn.thoughts.map((th, ti) => (
                            <pre key={ti} className="m-0 max-h-36 overflow-auto whitespace-pre-wrap border border-cyan/10 bg-cyan/[.03] px-2 py-1.5 text-[11px] text-cyan/75">
                              {th}
                            </pre>
                          ))}
                          {isLast && liveThinking && (
                            <pre className="m-0 max-h-36 overflow-auto whitespace-pre-wrap border border-cyan/25 bg-cyan/[.05] px-2 py-1.5 text-[11px] text-cyan/90">
                              {liveThinking}
                              <span className="caret" />
                            </pre>
                          )}
                          {turn.actions.map((step) => {
                            const sOpen = !!openSteps[step.id];
                            return (
                              <div key={step.id} className="text-[11px]">
                                <button
                                  className="flex w-full items-baseline gap-2 text-left hover:text-cyan"
                                  onClick={() => setOpenSteps((m) => ({ ...m, [step.id]: !sOpen }))}
                                >
                                  <span className={step.error ? "text-red" : step.done ? "text-cyan" : "text-amber"}>
                                    {step.error ? "✕" : step.done ? "✓" : "◌"}
                                  </span>
                                  <span className="text-ink/90">{toolActionLabel(step.tool, step.input)}</span>
                                  {!step.done && <span className="text-amber">running…</span>}
                                  {step.done && !sOpen && step.result && (
                                    <span className="min-w-0 flex-1 truncate text-mute">
                                      — {step.result.split("\n")[0].slice(0, 72)}
                                    </span>
                                  )}
                                </button>
                                {sOpen && (
                                  <div className="mt-1 ml-4 flex flex-col gap-1 border-l border-cyan/20 pl-2 text-[10.5px]">
                                    <div className="text-mute">args:</div>
                                    <pre className="m-0 max-h-28 overflow-auto whitespace-pre-wrap text-ink/70">
                                      {JSON.stringify(step.input, null, 2)}
                                    </pre>
                                    {step.result !== undefined && (
                                      <>
                                        <div className={step.error ? "text-red" : "text-mute"}>result:</div>
                                        <pre className="m-0 max-h-40 overflow-auto whitespace-pre-wrap text-ink/75">
                                          {step.result}
                                        </pre>
                                      </>
                                    )}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )
          ) : (
            <div className="flex flex-col gap-1.5">
              <div className="flex items-center gap-2 text-[10.5px] text-mute">
                <span>llama-server · {logs?.running ? `running (${logs.model ?? "model"})` : "stopped"}</span>
                <button className="chip mute ml-auto h-5 text-[10px]" onClick={loadLogs}>REFRESH</button>
              </div>
              {!logs || logs.lines.length === 0 ? (
                <div className="text-mute">No engine log lines yet. Start a local model to see llama-server output.</div>
              ) : (
                <pre className="m-0 whitespace-pre-wrap text-[10.5px] text-ink/75">{logs.lines.join("\n")}</pre>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
