import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { get } from "../api";
import { SAFE_MD } from "./ChatView";

/** Updates (F1, D38, D55): inside the desktop app, check whether a newer signed release is out (at start,
 *  hourly, or on demand from ⚙ SETTINGS → Check for updates); offer it with its changelog; install and
 *  restart on the user's click. */
export type UpdateInfo = { version: string; current: string; notes: string | null; date: string | null };
type Invoke = <T>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
const getInvoke = (): Invoke | undefined => (window as any).__TAURI__?.core?.invoke;
const HOUR = 3600_000;

type StoreState = {
  info: UpdateInfo | null;
  dialogOpen: boolean;
  checking: boolean;
  checkedAt: number | null;
  error: string | null;
  currentVersion: string | null;
};

let store: StoreState = {
  info: null,
  dialogOpen: false,
  checking: false,
  checkedAt: null,
  error: null,
  currentVersion: null,
};
const subs = new Set<() => void>();
const notify = () => subs.forEach((fn) => fn());
const setStore = (patch: Partial<StoreState>) => { store = { ...store, ...patch }; notify(); };

export function useUpdater(): StoreState {
  const [, bump] = useState(0);
  useEffect(() => {
    const fn = () => bump((n) => n + 1);
    subs.add(fn);
    if (!store.currentVersion) {
      get<{ version?: string }>("/api/ping").then((r) => {
        if (r?.version && !store.currentVersion) setStore({ currentVersion: r.version });
      }).catch(() => {});
    }
    return () => { subs.delete(fn); };
  }, []);
  return store;
}

export async function checkForUpdates(openIfFound = true): Promise<void> {
  const invoke = getInvoke();
  if (!invoke) {
    // Plain browser (not packaged desktop app): open latest GitHub Releases page in a new tab
    window.open("https://github.com/nfihero/sage-os/releases/latest", "_blank", "noopener,noreferrer");
    return;
  }
  if (store.checking) return;
  setStore({ checking: true, error: null });
  try {
    const found = await invoke<UpdateInfo | null>("update_check");
    setStore({
      info: found,
      checking: false,
      checkedAt: Date.now(),
      error: null,
      dialogOpen: found && openIfFound ? true : store.dialogOpen,
    });
  } catch (e) {
    setStore({
      checking: false,
      checkedAt: Date.now(),
      error: String((e as Error)?.message ?? e).slice(0, 120) || "Couldn't reach GitHub releases.",
    });
  }
}

export function openUpdateDialog() {
  if (store.info) setStore({ dialogOpen: true });
}

export function UpdateChip() {
  const s = useUpdater();
  useEffect(() => {
    if (!getInvoke()) return;
    const first = setTimeout(() => { checkForUpdates(false); }, 20_000);   // after start-up settles
    const every = setInterval(() => { checkForUpdates(false); }, HOUR);
    return () => { clearTimeout(first); clearInterval(every); };
  }, []);

  return (
    <>
      {s.info && (
        <button className="chip amber pulse-amber" onClick={() => setStore({ dialogOpen: true })}
          title={`Sage OS ${s.info.version} is out (you have ${s.info.current})`}>
          UPDATE <span className="font-dot text-[15px] leading-none">{s.info.version}</span>
        </button>
      )}
      {s.dialogOpen && s.info && <UpdateDialog info={s.info} onClose={() => setStore({ dialogOpen: false })} />}
    </>
  );
}

/** Manual "Check for updates" menu item inside ⚙ SETTINGS. */
export function CheckUpdatesRow({ onCloseMenu, className }: { onCloseMenu: () => void; className: string }) {
  const s = useUpdater();
  const inDesktop = !!getInvoke();
  const ver = s.info?.current ?? s.currentVersion;

  const click = async () => {
    if (s.info) {
      onCloseMenu();
      openUpdateDialog();
      return;
    }
    if (!inDesktop) {
      onCloseMenu();
      await checkForUpdates(true);
      return;
    }
    await checkForUpdates(true);
    if (store.info) onCloseMenu();
  };

  let sub = ver ? `Sage OS v${ver}` : "Check GitHub for a newer release";
  let right: string | null = null;
  let tone = "text-cyan";
  if (s.checking) {
    sub = "Checking for a newer release…";
    right = "…";
    tone = "text-mute";
  } else if (s.info) {
    sub = `v${s.info.version} is ready to install`;
    right = "update";
    tone = "text-amber";
  } else if (s.error) {
    sub = `Couldn't check: ${s.error}`;
    right = "retry";
    tone = "text-amber";
  } else if (s.checkedAt) {
    sub = ver ? `You're up to date (v${ver})` : "You're up to date";
    right = "✓ ok";
  } else if (!inDesktop) {
    sub = ver ? `v${ver} · open releases page` : "Open GitHub releases";
    right = "↗";
    tone = "text-mute";
  }

  return (
    <button role="menuitem" className={className} disabled={s.checking} onClick={click} data-testid="settings-check-updates">
      <span className="copy flex-1">
        Check for updates
        <span className={`block text-[11px] ${s.error ? "text-amber" : "text-mute"}`}>{sub}</span>
      </span>
      {right && <span className={`text-[11px] uppercase ${tone}`}>{right}</span>}
    </button>
  );
}

function UpdateDialog({ info, onClose }: { info: UpdateInfo; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const install = async () => {
    const invoke = getInvoke();
    if (!invoke) return;
    setBusy(true); setErr(null);
    try { await invoke("update_install"); }            // the app restarts into the new version
    catch (e) { setErr(String(e)); setBusy(false); }
  };
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-void/70 p-4 backdrop-blur-sm" onClick={busy ? undefined : onClose}>
      <div className="panel flex max-h-[80vh] w-full max-w-[640px] flex-col" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Update Sage OS">
        <div className="panel-head">
          <span className="tab">UPDATE</span>
          <span className="normal-case tracking-normal text-ink/85">Sage OS {info.version} <span className="text-mute">(you have {info.current})</span></span>
          {!busy && <button onClick={onClose} className="ml-auto text-mute hover:text-cyan" aria-label="close">✕</button>}
        </div>
        <div className="panel-body">
          <p className="copy mb-3 text-[12.5px] text-ink/80">Your notes, settings and chats stay as they are: they live outside the app. Sage OS
            stops its hub, installs the update (checked against the owner's signature) and opens again.</p>
          {info.notes
            ? <div className="md reading text-[13.5px] leading-[1.6]"><Markdown remarkPlugins={[remarkGfm]} components={SAFE_MD}>{info.notes}</Markdown></div>
            : <p className="text-mute">No release notes.</p>}
        </div>
        <div className="flex items-center gap-2 border-t border-cyan/20 px-3 py-2">
          {err && <span className="min-w-0 flex-1 truncate text-[12px] text-red" title={err}>{err}</span>}
          <span className="ml-auto flex gap-2">
            {!busy && <button className="chip mute h-8 px-3" onClick={onClose}>LATER</button>}
            <button className="chip amber h-8 px-3" disabled={busy} onClick={install}>{busy ? "DOWNLOADING…" : "UPDATE AND RESTART"}</button>
          </span>
        </div>
      </div>
    </div>,
    document.body,
  );
}
