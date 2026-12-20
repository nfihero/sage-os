import { useEffect, useMemo, useState } from "react";
import { get, post } from "../api";
import type { BriefJob, BuildResult, GoogleStatus, SourceCollection, SourceDoc, SourceFile, SourceHit, SourceInfo, SourcesPanel } from "../types";
import { ago, useNow } from "../util";
import AddDocs from "./AddDocs";
import { DigestStart } from "./Digests";
import { QuickBriefAction } from "./QuickBrief";

/** The source library (D15, D56): drop files or connect Google Drive read-only — every uploaded file is listed immediately, searchable & citable. */
export default function Sources({ panel, doc, onBrief }: {
  panel?: SourcesPanel; doc?: { source: string; path: string } | null; onBrief?: (job: BriefJob) => void;
}) {
  const [fetched, setFetched] = useState<SourcesPanel | null>(null);
  const data = panel ?? fetched;
  const [q, setQ] = useState("");
  const [files, setFiles] = useState<SourceFile[]>([]);
  const [hits, setHits] = useState<{ ms: number; results: SourceHit[] } | null>(null);
  // `doc`: a document to show on arrival, e.g. the one a note cites
  const [open, setOpen] = useState<SourceHit | null>(() => doc
    ? { source: doc.source, path: doc.path, title: doc.path.split("/").pop() ?? doc.path, snippet: "", score: 0 } : null);

  const loadFiles = () => get<{ files: SourceFile[] }>("/api/sources/files").then((r) => setFiles(r.files ?? [])).catch(() => {});

  useEffect(() => {
    if (!panel) get<SourcesPanel>("/api/sources").then(setFetched).catch(() => {});
    loadFiles();
  }, []);
  useEffect(() => { loadFiles(); }, [data?.total_files, data?.sources]);
  useEffect(() => {
    if (!q.trim()) { setHits(null); return; }
    let alive = true;
    const t = setTimeout(() => {
      get<{ ms: number; results: SourceHit[] }>(`/api/sources/search?q=${encodeURIComponent(q)}`).then((r) => alive && setHits(r)).catch(() => {});
    }, 150);
    return () => { alive = false; clearTimeout(t); };
  }, [q, data]);

  const sources = data?.sources ?? [];
  return (
    <div className="flex min-h-0 flex-1 flex-col md:flex-row">
      <aside className={`flex min-h-0 flex-col border-cyan/20 md:w-[390px] md:shrink-0 md:border-r ${open ? "hidden md:flex" : "flex flex-1 md:flex-none"}`}>
        <div className="border-b border-cyan/20 p-2">
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search inside your files…" aria-label="Search sources"
            className="w-full border border-cyan/35 bg-void/80 px-2 py-1 text-[12.5px] text-ink outline-none placeholder:text-mute focus:border-cyan" />
        </div>
        <div className="panel-body text-[12.5px]">
          {!q.trim() && (
            <div className="mb-3">
              <AddDocs
                compact={files.length > 0}
                onBrief={onBrief}
                onUploaded={(added) => {
                  loadFiles();
                  setTimeout(loadFiles, 1200);
                  if (added.length) {
                    const last = added[added.length - 1];
                    setOpen({ source: last.source, path: last.path, title: last.title, snippet: "", score: 0 });
                  }
                }}
              />
            </div>
          )}
          {!q.trim() && data?.ocr && (
            <div className="mb-2 flex items-center justify-between text-[10.5px] font-mono text-mute" data-testid="ocr-status">
              <span>OFFLINE OCR (SCANS &amp; IMAGES)</span>
              <span className={data.ocr.available ? "text-cyan" : "text-amber"}>
                {data.ocr.available ? (data.ocr.engine ?? "ready") : "unavailable"}
              </span>
            </div>
          )}
          {!q.trim() && files.length > 0 && (
            <div className="mb-3">
              <div className="display mb-1.5 text-[10.5px] tracking-[.16em] text-cyan/85">YOUR FILES ({files.length})</div>
              <div className="flex flex-col gap-0.5">
                {files.slice(0, 60).map((f) => {
                  const active = open?.source === f.source && open?.path === f.path;
                  const kb = f.size >= 1024 * 1024 ? `${(f.size / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(f.size / 1024))} KB`;
                  return (
                    <button key={`${f.source}:${f.path}`}
                      onClick={() => setOpen({ source: f.source, path: f.path, title: f.title, snippet: "", score: 0 })}
                      className={`flex items-baseline gap-2 border-l-2 py-1 pl-2 pr-1 text-left ${active ? "border-cyan bg-cyan/10 text-ink" : "border-transparent text-ink/85 hover:border-cyan/40 hover:bg-cyan/5"}`}>
                      <span className="copy min-w-0 flex-1 truncate text-[12.5px]">{f.title}</span>
                      <span className="shrink-0 font-mono text-[10.5px] text-mute">{f.source === "library" ? kb : `${f.source} · ${kb}`}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
          {!q.trim() && data?.google && <GoogleCard g={data.google} onSynced={() => { loadFiles(); setTimeout(loadFiles, 2500); }} />}
          {!q.trim() && sources.length > 0 && (
            <details className="mt-2 border-t border-cyan/15 pt-2" open={files.length === 0}>
              <summary className="display mb-1.5 cursor-pointer text-[10.5px] tracking-[.16em] text-mute hover:text-cyan">
                SYNCED FOLDERS ({sources.length})
              </summary>
              {sources.map((s) => <SourceCard key={s.name} s={s} />)}
            </details>
          )}
          {q.trim() && hits && (
            <div className="flex flex-col gap-1.5">
              <div className="text-[11px] text-mute">{hits.results.length === 0 ? "Nothing in your files matches." : `${hits.results.length} match${hits.results.length === 1 ? "" : "es"}`} · {hits.ms} ms</div>
              {hits.results.map((h) => (
                <button key={h.source + h.path} onClick={() => setOpen(h)}
                  className={`border-l-2 py-1 pl-2 text-left ${open?.path === h.path ? "border-cyan bg-cyan/10" : "border-transparent hover:border-cyan/40"}`}>
                  <div className="truncate text-ink">{h.title}</div>
                  <div className="truncate font-mono text-[11px] text-mute">{h.path}</div>
                  <div className="line-clamp-2 text-[11.5px] text-ink/65"><Snippet text={h.snippet} /></div>
                </button>
              ))}
            </div>
          )}
        </div>
      </aside>
      <section className={`min-h-0 min-w-0 flex-1 flex-col ${open ? "flex" : "hidden md:flex"}`}>
        {open ? <DocView hit={open} onBack={() => setOpen(null)} onBrief={onBrief} />
          : <div className="m-auto max-w-md p-6 text-center text-[12.5px] text-mute">Drop files on the left or click any file in your Bookshelf to read, summarize, or attach it to an Agent. Your originals are never changed.</div>}
      </section>
    </div>
  );
}

/** Google Suite read-only connector + folder picker (D22.5, D54, D56): Drive + Gmail read-only, built-in or uploaded OAuth client. */
export function GoogleCard({ g, onSynced }: { g: GoogleStatus; onSynced?: () => void }) {
  const [err, setErr] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [loadingFolders, setLoadingFolders] = useState(false);
  const [savingFolders, setSavingFolders] = useState(false);
  const [folders, setFolders] = useState<{ id: string; name: string; path: string }[]>([]);
  const [chosen, setChosen] = useState<Set<string>>(() => new Set());
  const [savedNote, setSavedNote] = useState<string | null>(null);
  const [includeGmail, setIncludeGmail] = useState(true);
  const [showJsonSetup, setShowJsonSetup] = useState(false);
  const [jsonText, setJsonText] = useState("");
  const [savingClient, setSavingClient] = useState(false);
  const [syncingGmail, setSyncingGmail] = useState(false);

  const connect = async (withGmail = includeGmail) => {
    setErr(null); setSavedNote(null);
    const tab = window.open("about:blank", "_blank");     // opened in the click, so it isn't blocked
    if (tab) tab.opener = null;                            // the sign-in page can't reach back into Sage OS
    try {
      const { url } = await post<{ url: string }>("/api/google/connect", { include_gmail: withGmail });
      if (!url.startsWith("https://accounts.google.com/")) throw new Error("unexpected sign-in address");
      if (tab) tab.location.href = url; else window.location.href = url;
    } catch (e) { tab?.close(); setErr(String((e as Error).message ?? e)); }
  };
  const disconnect = async () => {
    setErr(null); setPicking(false); setSavedNote(null);
    try { await post("/api/google/disconnect"); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const saveClientJson = async (raw: string) => {
    setSavingClient(true); setErr(null); setSavedNote(null);
    try {
      await post("/api/google/client", { json_text: raw });
      setJsonText(""); setShowJsonSetup(false);
      setSavedNote("Google OAuth client saved locally. Press SIGN IN WITH GOOGLE to connect.");
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSavingClient(false);
  };
  const uploadClientFile = async (file: File | null) => {
    if (!file) return;
    const text = await file.text();
    await saveClientJson(text);
  };
  const openPicker = async () => {
    setErr(null); setSavedNote(null); setPicking(true); setLoadingFolders(true);
    try {
      const r = await get<{ folders: { id: string; name: string; path: string }[]; selected: string[] }>("/api/google/folders");
      setFolders(r.folders);
      setChosen(new Set(r.selected.map((s) => (s.startsWith("My Drive/") ? s : `My Drive/${s}`))));
    } catch (e) {
      setErr(String((e as Error).message ?? e));
      setPicking(false);
    }
    setLoadingFolders(false);
  };
  const toggleFolder = (path: string) => setChosen((prev) => {
    const next = new Set(prev);
    if (next.has(path)) next.delete(path); else next.add(path);
    return next;
  });
  const saveFolders = async () => {
    const list = [...chosen];
    if (!list.length) { setErr("Pick at least one folder to sync."); return; }
    setSavingFolders(true); setErr(null);
    try {
      await post("/api/google/folders", { folders: list });
      setPicking(false);
      setSavedNote(`Syncing ${list.length} folder${list.length === 1 ? "" : "s"} read-only (notes, docs & agent skills). New files appear as Quick Briefs in your Inbox.`);
      onSynced?.();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSavingFolders(false);
  };
  const syncGmail = async () => {
    setSyncingGmail(true); setErr(null); setSavedNote(null);
    try {
      const r = await post<{ checked: number; new_matches: any[] }>("/api/google/gmail/sync");
      setSavedNote(r.new_matches.length > 0
        ? `Found ${r.new_matches.length} new application email${r.new_matches.length === 1 ? "" : "s"} — flagged in your Inbox & Tracker.`
        : r.checked === 0
          ? "No active applications to match in Gmail yet."
          : `Checked Gmail across ${r.checked} compan${r.checked === 1 ? "y" : "ies"} — no new confirmations yet.`);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSyncingGmail(false);
  };

  return (
    <div className="mb-3 border border-cyan/25 bg-cyan/[.02] p-2.5 text-[11.5px]" data-testid="google-drive-card">
      <div className="flex items-center gap-2">
        <span className="display text-[12px] text-cyan">Google Suite (read-only)</span>
        <span className={`light ${g.connected ? "up" : "idle"}`} />
        <span className="min-w-0 flex-1 truncate text-mute">
          {g.connected
            ? `${g.gmail_connected ? "Drive + Gmail" : "Drive only"}${g.account ? ` · ${g.account}` : ""}`
            : g.configured
              ? (g.client_source === "builtin" ? "built-in OAuth ready" : "ready to sign in")
              : "OAuth setup needed"}
        </span>
      </div>
      <p className="copy mt-1 text-ink/75">
        {g.connected
          ? "Sync Drive folders (notes, transcripts, agent skills) read-only and watch Gmail for internship confirmations & interviews. Sage OS never writes to Drive or sends mail."
          : g.configured
            ? "Sign in with Google to read chosen Drive folders (Docs, Sheets, Slides, PDFs, Skills) and optionally flag job application confirmations in Gmail — strictly read-only."
            : "Connect Google Suite (Drive + Gmail read-only) by uploading a Google Desktop OAuth JSON below (one-time setup if this build has no built-in client)."}
      </p>

      {!g.connected && g.configured && (
        <label className="mt-1.5 flex cursor-pointer items-center gap-2 text-[11.5px] text-ink/85">
          <input type="checkbox" checked={includeGmail} onChange={(e) => setIncludeGmail(e.target.checked)} className="accent-cyan" />
          <span className="copy">Include Gmail read-only (flag application confirmations &amp; interviews)</span>
        </label>
      )}

      <div className="mt-2 flex flex-wrap gap-1.5">
        {!g.connected && g.configured && <button className="chip" onClick={() => connect(includeGmail)}>SIGN IN WITH GOOGLE</button>}
        {!g.connected && !g.configured && (
          <button className="chip" onClick={() => setShowJsonSetup((v) => !v)}>
            {showJsonSetup ? "HIDE OAUTH SETUP" : "ADD GOOGLE OAUTH JSON"}
          </button>
        )}
        {g.connected && <button className="chip" onClick={openPicker} disabled={loadingFolders}>{loadingFolders ? "LOADING…" : "CHOOSE DRIVE FOLDERS"}</button>}
        {g.connected && g.gmail_connected && (
          <button className="chip mute" onClick={syncGmail} disabled={syncingGmail}>{syncingGmail ? "CHECKING GMAIL…" : "CHECK GMAIL"}</button>
        )}
        {g.connected && !g.gmail_connected && (
          <button className="chip mute" onClick={() => connect(true)}>ENABLE GMAIL WATCHER</button>
        )}
        {g.connected && <button className="chip mute" onClick={disconnect} title="Revoke Sage OS's access and forget the token">DISCONNECT</button>}
      </div>

      {!g.connected && showJsonSetup && (
        <div className="mt-2 flex flex-col gap-2 border-t border-cyan/20 pt-2">
          <div className="copy text-[11.5px] text-ink/75">
            In Google Cloud Console → APIs &amp; Services → Credentials → Create OAuth Client ID (<b>Desktop app</b>) with Drive API &amp; Gmail API enabled, then upload or paste the JSON:
          </div>
          <label className="chip mute w-fit cursor-pointer">
            UPLOAD client_secret_*.json
            <input type="file" accept=".json,application/json" className="hidden"
              onChange={(e) => uploadClientFile(e.target.files?.[0] ?? null)} />
          </label>
          <textarea value={jsonText} onChange={(e) => setJsonText(e.target.value)} rows={3}
            placeholder='{"installed":{"client_id":"...apps.googleusercontent.com","client_secret":"..."}}'
            className="font-mono border border-cyan/25 bg-void/90 p-1.5 text-[11px] text-ink outline-none focus:border-cyan" />
          <div className="flex gap-1.5">
            <button className="chip" disabled={savingClient || jsonText.trim().length < 20} onClick={() => saveClientJson(jsonText)}>
              {savingClient ? "SAVING…" : "SAVE OAUTH CLIENT"}
            </button>
            <button className="chip mute" onClick={() => setShowJsonSetup(false)}>CANCEL</button>
          </div>
        </div>
      )}

      {picking && (
        <div className="mt-2 border-t border-cyan/20 pt-2">
          <div className="mb-1.5 text-[11px] text-mute">Select folders from My Drive (notes, coursework, resume, Skills/):</div>
          {loadingFolders ? <div className="text-mute">loading folders<span className="dots" /></div> : folders.length === 0 ? (
            <div className="text-mute">No folders found at the top level of My Drive.</div>
          ) : (
            <div className="flex max-h-40 flex-col gap-1 overflow-auto pr-1">
              {folders.map((f) => (
                <label key={f.id} className="flex cursor-pointer items-center gap-2 py-0.5 hover:text-cyan">
                  <input type="checkbox" checked={chosen.has(f.path)} onChange={() => toggleFolder(f.path)} className="accent-cyan" />
                  <span className="copy truncate text-[12px] text-ink">{f.name}</span>
                </label>
              ))}
            </div>
          )}
          <div className="mt-2 flex gap-1.5">
            <button className="chip" disabled={savingFolders || chosen.size === 0} onClick={saveFolders}>
              {savingFolders ? "SAVING…" : `SYNC ${chosen.size} FOLDER${chosen.size === 1 ? "" : "S"}`}
            </button>
            <button className="chip mute" onClick={() => setPicking(false)}>CANCEL</button>
          </div>
        </div>
      )}
      {savedNote && <div className="copy mt-1.5 text-cyan">{savedNote}</div>}
      {err && <div className="mt-1.5 text-red">{err}</div>}
    </div>
  );
}

function SourceCard({ s }: { s: SourceInfo }) {
  const now = useNow(10000);
  const [err, setErr] = useState<string | null>(null);
  const [showSkipped, setShowSkipped] = useState(false);
  const byReason = useMemo(() => {
    const m = new Map<string, string[]>();
    for (const x of s.skipped) m.set(x.reason, [...(m.get(x.reason) ?? []), x.path]);
    return [...m.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [s.skipped]);
  const run = async (what: "sync" | "open") => {
    setErr(null);
    try { await post(`/api/sources/${encodeURIComponent(s.name)}/${what}`); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const st = s.last_stats;
  return (
    <div className="mb-3 border border-cyan/20 p-2">
      <div className="flex items-baseline gap-2">
        <span className="display text-[12px] text-cyan">{s.name === "library" ? "Files you added" : s.name}</span>
        <span className="min-w-0 flex-1 truncate font-mono text-[11px] text-mute" title={`${s.path} → ${s.copy}`}>{s.path} → copy</span>
      </div>
      <div className="mt-1 text-[11.5px] text-ink/80">
        {s.indexed} of {s.files} files readable · {s.last_sync ? `checked ${ago(s.last_sync, now)} ago` : "not read yet"}
        {st && <span className="text-mute"> · last run {st.copied} new/changed, {st.removed} removed{st.private_content ? `, ${st.private_content} private by content` : ""}</span>}
      </div>
      {s.syncing && <div className="mt-1 text-[11.5px] glow-cyan">syncing{s.progress ? ` ${s.progress.done}/${s.progress.total}` : ""}<span className="dots" /></div>}
      <div className="mt-1.5 flex flex-wrap gap-1.5">
        <button className="chip" disabled={s.syncing} onClick={() => run("sync")} title="Read new and changed files again (your originals are never changed)">CHECK FOR CHANGES</button>
        <button className="chip mute" onClick={() => run("open")} title="Show these files on this computer">SHOW FILES</button>
        {s.skipped.length > 0 && <button className="chip mute" onClick={() => setShowSkipped(!showSkipped)}>{s.skipped.length} left out {showSkipped ? "▾" : "▸"}</button>}
      </div>
      {err && <div className="mt-1 text-[11.5px] text-red">{err}</div>}
      {showSkipped && (
        <div className="mt-1.5 max-h-72 overflow-auto text-[11px]">
          {byReason.map(([reason, paths]) => (
            <details key={reason} className="mb-1" open={/private|contains/.test(reason)}>
              <summary className={`cursor-pointer ${/private|contains/.test(reason) ? "text-amber" : "text-mute"}`}>{reason} ({paths.length})</summary>
              <ul className="ml-3 font-mono text-[11px] text-ink/70">{paths.map((p) => <li key={p} className="truncate" title={p}>{p}</li>)}</ul>
            </details>
          ))}
        </div>
      )}
      {s.include.length > 0 && <div className="mt-1.5 text-[11px] text-mute" title={s.include.join("\n")}>{s.include.length} folders selected in config.toml</div>}
      {s.files > 0 && <BuildNotes name={s.name} synced={s.last_sync} />}
    </div>
  );
}

/** K6: start the vault from this source. Starter notes are proposals; agents draft concept notes on request. */
function BuildNotes({ name, synced }: { name: string; synced: number | null }) {
  const [cols, setCols] = useState<SourceCollection[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const load = () => get<SourceCollection[]>(`/api/sources/${encodeURIComponent(name)}/collections`).then(setCols).catch(() => {});
  useEffect(() => { load(); }, [name, synced]);
  const build = async () => {
    setBusy(true); setMsg(null);
    try {
      const r = await post<BuildResult>(`/api/sources/${encodeURIComponent(name)}/build`);
      const parts = [r.proposed ? `${r.notes} notes suggested in ${r.proposed} Inbox card${r.proposed === 1 ? "" : "s"}` : "No new notes to suggest"];
      if (r.already) parts.push(`${r.already} already built or waiting`);
      if (r.left_out.length) parts.push(`${r.left_out.length} left out (${r.left_out.map((x) => x.reason).slice(0, 2).join("; ")})`);
      if (r.not_sent.length) parts.push(`${r.not_sent.length} wait for earlier cards to be decided`);
      setMsg({ tone: "ok", text: parts.join(" · ") + (r.proposed ? ". Approve the ones you want in the Inbox." : ".") });
    } catch (e) { setMsg({ tone: "err", text: String((e as Error).message ?? e) }); }
    setBusy(false); load();
  };
  const draft = async (c: SourceCollection) => {
    setMsg(null);
    try {
      const r = await post<{ agent: string; title: string }>(`/api/sources/${encodeURIComponent(name)}/draft`, { folder: c.dir });
      setMsg({ tone: "ok", text: `${r.agent} is writing notes from ${r.title} in the chat "Notes from ${r.title}". Each one arrives in the Inbox for your OK.` });
    } catch (e) { setMsg({ tone: "err", text: String((e as Error).message ?? e) }); }
  };
  const fresh = cols?.filter((c) => c.status === "new").length ?? 0;
  return (
    <div className="mt-2 border-t border-cyan/15 pt-2">
      <div className="display mb-1 text-[11px] text-cyan/80">Make notes from these</div>
      <p className="copy text-[12px] text-ink/75">Sage suggests a note for each folder listing what's in it (and turns any text notes you have into notes). Or press <b>AI WRITES NOTES</b> next to a folder, and your AI reads it and suggests notes that point back to the documents. Every note waits in your Inbox for your OK.</p>
      <button className="chip mt-1.5" disabled={busy || fresh === 0} onClick={build}
        title={fresh === 0 ? "Every folder already has its notes, or they're waiting in your Inbox" : "Suggest notes for every folder that has none yet"}>
        {busy ? "SUGGESTING…" : `SUGGEST NOTES${fresh ? ` (${fresh})` : ""}`}
      </button>
      {msg && <div className={`mt-1 text-[11.5px] ${msg.tone === "err" ? "text-red" : "text-ink/80"}`}>{msg.text}</div>}
      {cols && cols.length > 0 && (
        <div className="mt-2 flex flex-col gap-1">
          {cols.map((c) => (
            <div key={c.dir} className="flex items-baseline gap-1.5 text-[11.5px]">
              <span className="min-w-0 flex-1 truncate text-ink/85" title={`${c.dir || "(source root)"} → ${c.folder}`}>{c.title}</span>
              <span className="shrink-0 text-[11px] text-mute">{c.docs} docs{c.markdown ? ` · ${c.markdown} md` : ""}</span>
              <span className={`chip shrink-0 ${c.status === "built" ? "" : c.status === "pending" ? "amber" : "mute"}`}>{c.status === "built" ? "in Bookshelf" : c.status === "pending" ? "in Inbox" : "new"}</span>
              <button className="chip shrink-0" disabled={c.docs === 0} onClick={() => draft(c)}
                title="Your AI reads these documents and suggests notes that point back to them">AI WRITES NOTES</button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function DocView({ hit, onBack, onBrief }: { hit: SourceHit; onBack: () => void; onBrief?: (job: BriefJob) => void }) {
  const [pages, setPages] = useState<SourceDoc[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = (offset: number) =>
    get<SourceDoc>(`/api/sources/read?source=${encodeURIComponent(hit.source)}&path=${encodeURIComponent(hit.path)}&offset=${offset}`)
      .then((d) => setPages((p) => (offset === 0 ? [d] : [...p, d]))).catch((e) => setErr(String(e.message ?? e)));
  useEffect(() => { setPages([]); setErr(null); load(0); }, [hit.source, hit.path]);
  const last = pages[pages.length - 1];
  return (
    <>
      <div className="flex flex-wrap items-center gap-1.5 border-b border-cyan/20 px-3 py-2 text-[11px]">
        <span className="md:hidden"><button className="chip" onClick={onBack}>← sources</button></span>
        <h2 className="display mr-2 min-w-0 truncate text-[14px] text-ink" title={hit.path}>{hit.title}</h2>
        <span className="chip mute">{hit.source}</span>
        {last && <span className="text-mute">{last.chars.toLocaleString()} characters of text</span>}
        <span className="ml-auto truncate font-mono text-mute" title={hit.path}>{hit.path}</span>
      </div>
      <div className="panel-body">
        {err && <div className="text-red">{err}</div>}
        {pages[0]?.note && <div className="mb-2 text-[12px] text-amber">{pages[0].note}</div>}
        {onBrief && last && last.chars > 0 && (
          <div className="mb-2.5 border border-cyan/25 bg-cyan/5 p-2.5">
            <QuickBriefAction source={hit.source} path={hit.path} title={hit.title} onStarted={onBrief} />
          </div>
        )}
        {last && last.chars > 4000 && <div className="mb-2"><DigestStart key={hit.path} source={hit.source} path={hit.path} /></div>}
        <pre className="whitespace-pre-wrap font-mono text-[12px] leading-relaxed text-ink/85">{pages.map((p) => p.text).join("")}</pre>
        {last?.more && <button className="chip mt-2" onClick={() => load(last.offset + last.text.length)}>LOAD MORE</button>}
      </div>
    </>
  );
}

function Snippet({ text }: { text: string }) {
  return <>{text.split("\x02").map((part, i) => {
    if (i === 0) return <span key={i}>{part}</span>;
    const [hit, rest = ""] = part.split("\x03");
    return <span key={i}><mark className="bg-cyan/25 text-ink">{hit}</mark>{rest}</span>;
  })}</>;
}
