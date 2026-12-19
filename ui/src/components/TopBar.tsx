import { useEffect, useRef, useState } from "react";
import type { HubState } from "../useHub";
import type { Guard, Smoke } from "../types";
import { THEMES, osReducedMotion, type Motion, type Theme } from "../theme";
import { useNow } from "../util";
import { SafetyChip } from "./Safety";
import { UsageBars } from "./Usage";
import { CheckUpdatesRow, UpdateChip } from "./Update";

// Hermes' services, named for what they do; the tooltip keeps the technical name and port.
const SERVICES = [
  ["gateway", "Hermes", "Hermes gateway :8642, the local agent"],
  ["router", "Models", "llama.cpp router :18434, serves the local models"],
  ["sidecar", "Guard", "Guardian sidecar :18435, checks the local agent's commands"],
] as const;

type ThemeCtl = { theme: Theme; setTheme: (t: Theme) => void; motion: Motion; setMotion: (m: Motion) => void };

export default function TopBar({ hub, inboxCount, compact, unseen, showUsage, onSafety, theme, onLogo, onBookshelf, onBrief, onSwarms, onGuide, onModels, onConnect, onUsage, onReport }: {
  hub: HubState; inboxCount: number; compact: boolean; unseen: Guard[]; showUsage?: boolean; onSafety: () => void; theme: ThemeCtl; onLogo?: () => void;
  onBookshelf: () => void; onBrief: () => void; onSwarms?: () => void; onGuide: () => void; onModels: () => void; onConnect: () => void; onUsage: () => void; onReport: () => void;
}) {
  const vault = hub.panels.vault;
  const totalFiles = hub.panels.sources?.total_files
    ?? (hub.panels.sources?.sources ?? []).reduce((n, s) => n + (s.files ?? 0), 0);
  const shelfTotal = (vault?.count ?? 0) + totalFiles;
  const now = useNow(1000);
  const h = hub.panels.health;
  const failed = hub.smoke.filter((s) => !s.ok);
  const game = gameSummary(hub.panels.gamemode);
  const d = new Date(now * 1000);
  const hh = String(d.getHours()).padStart(2, "0"), mm = String(d.getMinutes()).padStart(2, "0"), ss = String(d.getSeconds()).padStart(2, "0");
  const claudeUsage = Object.keys(hub.panels.claude_usage ?? {}).length > 0;
  return (
    <header className="relative z-30 flex flex-wrap items-center gap-x-5 gap-y-2 border-b border-cyan/25 bg-void/60 px-4 py-2 backdrop-blur">
      <div className="flex items-center gap-4">
        <button onClick={onLogo} title="Replay boot sequence" className="display flex items-baseline gap-1.5 text-[17px] font-bold tracking-[.2em]">
          <span className="glow-cyan">SAGE</span><span className="glow-orange">//</span><span className="glow-cyan">OS</span>
        </button>
        {!compact && (
          <div className="readout flex items-baseline gap-2 border-l border-cyan/20 pl-4">
            <span className="font-dot glow-cyan text-[26px] leading-none">{hh}<span className="opacity-60">:</span>{mm}<span className="opacity-60">:</span>{ss}</span>
            <span className="text-[11px] tracking-[.18em] text-mute">{d.toLocaleDateString([], { month: "short", day: "2-digit" }).toUpperCase()}</span>
          </div>
        )}
      </div>

      <div className="flex items-center gap-4">
        {SERVICES.map(([k, label, what]) => {
          const s = h?.[k];
          const state = s?.state ?? (s ? (s.up ? "up" : "down") : undefined);
          if (state === "absent") return null;            // not set up on this computer: optional (D22.1)
          const cls = state === "up" ? "up" : state === "down" ? "down" : "idle";
          const tip = `${what}\n` + (!s ? "waiting" : state === "up" ? `up · ${s.ms} ms${s.version ? ` · v${s.version}` : ""}`
            : state === "down" ? `STOPPED · it was running earlier · ${s.error ?? ""}` : "not running (start it in Hermes if you use it)");
          return (
            <span key={k} title={tip} data-service={k} data-state={state ?? ""} className="readout flex items-center gap-1.5 text-[12px] tracking-[.12em]">
              <span className={`light ${cls}`} />
              {!compact && <span className={state === "down" ? "text-red" : state === "up" ? "text-ink/85" : "text-mute"}>{label.toUpperCase()}</span>}
            </span>
          );
        })}
      </div>

      <div className="ml-auto flex flex-wrap items-center gap-2.5">
        {/* Clean core workspace actions: Summarize, Agents, Bookshelf (Files + Notes), Inbox, Settings */}
        <button className="chip" onClick={onBrief} data-testid="brief-open" data-tour="brief"
          title="Drop a document for a fast, cited Executive Brief, Study Guide or Financial summary">
          SUMMARIZE
        </button>
        {onSwarms && (
          <button className="chip" onClick={onSwarms} data-testid="swarms-open"
            title="Deploy personal agents & task swarms (apply to links, scout roles, research)">
            AGENTS
          </button>
        )}
        <button className="chip" onClick={onBookshelf} data-testid="bookshelf-open"
          title={`Bookshelf: ${totalFiles} file${totalFiles === 1 ? "" : "s"} & ${vault?.count ?? 0} note${vault?.count === 1 ? "" : "s"}`}>
          BOOKSHELF <span className="font-dot text-[15px] leading-none">{vault || hub.panels.sources ? shelfTotal : "–"}</span>
        </button>
        <span className={`chip ${inboxCount ? "amber pulse-amber" : "mute"}`} title="Things waiting for your OK">INBOX <span className="font-dot text-[15px] leading-none">{inboxCount}</span></span>
        {failed.length > 0 && <SmokeChip failed={failed} />}
        {unseen.length > 0 && <SafetyChip safety={hub.panels.safety ?? []} unseen={unseen} onClick={onSafety} />}
        {game && game.busy && (
          <button className="chip amber" onClick={onModels} title={`${game.tip}. Click for game mode settings.`} data-testid="gamemode-chip">
            GAME MODE{!compact && <span className="text-ink/70"> · {game.label}</span>}
          </button>
        )}
        {(showUsage || claudeUsage) && (
          <button onClick={onUsage} data-testid="usage-open" title="Usage & costs: tokens, spend, limits and prices for connected AIs"
            className="flex items-center gap-2 hover:opacity-90">
            {!compact && claudeUsage && <UsageBars usage={hub.panels.claude_usage} compact />}<span className="chip mute">$ USAGE</span>
          </button>
        )}
        <UpdateChip />
        <Settings theme={theme} game={game} onModels={onModels} onConnect={onConnect} onUsage={onUsage} onSafety={onSafety} onGuide={onGuide} onReport={onReport} />
        <span className="flex items-center" title={hub.connected ? "hub stream connected" : "reconnecting to hub"}>
          <span className={`light ${hub.connected ? "up" : "down"}`} />
        </span>
      </div>
    </header>
  );
}

type Game = { busy: boolean; label: string; tip: string } | null;
function gameSummary(g: HubState["panels"]["gamemode"]): Game {         // game mode (G1)
  if (!g) return null;
  const aside = g.state === "aside" || g.state === "micro";
  const label = aside ? (g.state === "micro" ? "SMALL MODEL" : "STEPPED ASIDE") : g.state === "asking" ? "ASKING" : g.mode === "never" ? "OFF" : "WATCHING";
  const tip = aside ? `Local model unloaded while ${g.program?.name ?? "a program"} uses the graphics card` : g.mode === "never" ? "Game mode is off" : "Watching for games on the graphics card";
  return { busy: aside || g.state === "asking", label, tip };
}

/** Everything a newcomer doesn't need on the first day, one click away (O0, D51). */
function Settings({ theme, game, onModels, onConnect, onUsage, onSafety, onGuide, onReport }: {
  theme: ThemeCtl; game: Game; onModels: () => void; onConnect: () => void; onUsage: () => void; onSafety: () => void; onGuide: () => void; onReport: () => void;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", away); window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", away); window.removeEventListener("keydown", esc); };
  }, [open]);
  const reduced = theme.motion === "reduced" || (theme.motion === "auto" && osReducedMotion());
  const row = "flex w-full items-center gap-3 px-3 py-2 text-left text-[12.5px] text-ink hover:bg-cyan/10";
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button className="chip mute" onClick={() => setOpen(!open)} aria-haspopup="menu" aria-expanded={open} data-testid="settings-open">⚙ SETTINGS</button>
      {open && (
        <div role="menu" className="border border-cyan/40 bg-void/95 py-1 shadow-[0_8px_30px_rgba(0,0,0,.6)] backdrop-blur"
          style={{ position: "absolute", right: 0, top: "calc(100% + 6px)", width: 280, zIndex: 60 }}>
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onModels(); }}>
            <span className="copy flex-1">Local models <span className="block text-[11px] text-mute">switch, install or stop models on this computer</span></span>
          </button>
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onConnect(); }} data-testid="settings-cloud">
            <span className="copy flex-1">Cloud AIs (optional) <span className="block text-[11px] text-mute">connect Gemini, ChatGPT, Claude or Ollama</span></span>
          </button>
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onUsage(); }}>
            <span className="copy flex-1">Usage &amp; costs <span className="block text-[11px] text-mute">tokens, spend and price list</span></span>
          </button>
          <div className="my-1 border-t border-cyan/15" />
          <label className={row}>
            <span className="copy flex-1">Look</span>
            <select value={theme.theme} onChange={(e) => theme.setTheme(e.target.value as Theme)}
              className="border border-cyan/35 bg-void px-1 py-0.5 text-[11px] uppercase text-cyan">
              {THEMES.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          <button role="menuitem" className={row} onClick={() => theme.setMotion(theme.motion === "auto" ? "full" : theme.motion === "full" ? "reduced" : "auto")}
            title="Click to switch between auto (follows your computer), full and reduced">
            <span className="copy flex-1">Animations</span>
            <span className={`text-[11px] uppercase ${reduced ? "text-mute" : "text-cyan"}`}>{theme.motion === "auto" ? (osReducedMotion() ? "auto · off" : "auto") : theme.motion}</span>
          </button>
          {game && (
            <button role="menuitem" className={row} onClick={() => { setOpen(false); onModels(); }} title={game.tip}>
              <span className="copy flex-1">Game mode <span className="block text-[11px] text-mute">steps aside when a game needs the graphics card</span></span>
              <span className="text-[11px] uppercase text-cyan">{game.label.toLowerCase()}</span>
            </button>
          )}
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onSafety(); }}>
            <span className="copy flex-1">Safety log <span className="block text-[11px] text-mute">what was checked or blocked</span></span>
          </button>
          <div className="my-1 border-t border-cyan/15" />
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onGuide(); }} data-tour="guide">
            <span className="copy flex-1">Setup wizard &amp; tour <span className="block text-[11px] text-mute">walkthrough of features and accounts</span></span>
          </button>
          <button role="menuitem" className={row} onClick={() => { setOpen(false); onReport(); }} data-testid="report-open">
            <span className="copy flex-1">Feedback / Report a bug <span className="block text-[11px] text-mute">privacy-safe diagnostic report</span></span>
          </button>
          <CheckUpdatesRow className={row} onCloseMenu={() => setOpen(false)} />
        </div>
      )}
    </div>
  );
}

/** Clickable health warning popover (D54): never a dead badge that only works on hover. */
function SmokeChip({ failed }: { failed: Smoke[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    window.addEventListener("mousedown", away); window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", away); window.removeEventListener("keydown", esc); };
  }, [open]);
  return (
    <div ref={ref} style={{ position: "relative" }}>
      <button className="chip red" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="smoke-chip"
        title="Click to see what needs attention">
        ⚠ {failed.length} {failed.length === 1 ? "check" : "checks"}
      </button>
      {open && (
        <div role="dialog" aria-label="Health check warnings"
          className="border border-red/50 bg-void/95 p-3 shadow-[0_8px_30px_rgba(0,0,0,.7)] backdrop-blur"
          style={{ position: "absolute", right: 0, top: "calc(100% + 6px)", width: 320, zIndex: 60 }}>
          <div className="mb-2 flex items-center gap-2">
            <span className="display text-[11.5px] tracking-[.16em] text-red">NEEDS ATTENTION</span>
            <button className="ml-auto text-mute hover:text-cyan" onClick={() => setOpen(false)} aria-label="close">✕</button>
          </div>
          <div className="flex flex-col gap-2">
            {failed.map((f, i) => (
              <div key={i} className="border-l-2 border-red/50 pl-2 text-[12px]">
                <div className="copy text-ink">{f.check} <span className="text-[11px] text-mute">({f.adapter})</span></div>
                <div className="copy text-[11.5px] text-mute">{f.detail}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
