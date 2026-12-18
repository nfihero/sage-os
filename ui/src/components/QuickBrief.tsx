import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { get, post } from "../api";
import type { AI, BriefJob, BriefStyle, Panels, SourceHit } from "../types";
import { ago, shortModel, useNow } from "../util";
import AddDocs, { type UploadedDoc } from "./AddDocs";
import { Meter, Num } from "./Readout";

const SOLID = { background: "var(--color-cyan)", color: "var(--color-void)" };

export const BRIEF_STYLES: { id: BriefStyle; label: string; short: string; blurb: string }[] = [
  { id: "executive", label: "Executive Brief", short: "Executive", blurb: "Key takeaways, exact numbers & dates, risks and action items" },
  { id: "study", label: "Study Guide", short: "Study Guide", blurb: "Core concepts, definitions, exact formulas and exam takeaways" },
  { id: "financial", label: "Financial / Filing", short: "Financial", blurb: "Metrics, period comparisons, drivers, risks and red flags" },
];

export type BriefOpenTarget = { id?: string; source?: string; path?: string; title?: string; style?: BriefStyle };

/** Inline 1-click Quick Brief bar (used in AddDocs after drop and in Bookshelf → Sources). */
export function QuickBriefAction({ source, path, title, scanned, compact, onStarted }: {
  source: string; path: string; title?: string; scanned?: boolean; compact?: boolean;
  onStarted: (job: BriefJob) => void;
}) {
  const [style, setStyle] = useState<BriefStyle>("executive");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  if (scanned) {
    return (
      <div className="copy border border-amber/40 bg-amber/5 px-2.5 py-1.5 text-[12px] text-amber">
        This PDF looks like a scan (images only, no selectable text). Text-based PDFs summarize today; built-in offline OCR is coming in the next update.
      </div>
    );
  }

  const run = async (pick?: BriefStyle) => {
    const s = pick ?? style;
    setStyle(s); setBusy(true); setErr(null);
    try {
      const job = await post<BriefJob>("/api/briefs", { source, path, style: s });
      onStarted(job);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setBusy(false);
  };

  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-1.5">
        {!compact && <span className="display text-[11px] tracking-[.12em] text-cyan/80">QUICK BRIEF</span>}
        {BRIEF_STYLES.map((st) => (
          <button key={st.id} type="button" onClick={() => setStyle(st.id)} title={st.blurb}
            className={`chip h-6 normal-case tracking-normal ${style === st.id ? "" : "mute"}`}>
            {st.short}
          </button>
        ))}
        <button type="button" className="chip h-6 px-2.5 font-semibold" style={SOLID} disabled={busy} onClick={() => run()}
          title={`Summarize ${title || path} as a ${BRIEF_STYLES.find((x) => x.id === style)?.label}`}>
          {busy ? "STARTING…" : "SUMMARIZE →"}
        </button>
      </div>
      {err && <div className="copy text-[12px] text-amber">{err}</div>}
    </div>
  );
}

/** Main Quick Brief modal: drop or pick a doc, choose a style, read live cited output, 1-click Save to Bookshelf. */
export default function QuickBriefModal({ panels, initial, onClose, onOpenNote, onAskDoc, onModels, onDeepDigest }: {
  panels: Panels; initial?: BriefOpenTarget | null; onClose: () => void;
  onOpenNote: (ref: string) => void; onAskDoc: (q: string) => void; onModels: () => void;
  onDeepDigest?: (doc: { source: string; path: string }) => void;
}) {
  const now = useNow(15000);
  const liveJobs = panels.briefs?.jobs ?? [];
  const [fetched, setFetched] = useState<BriefJob[] | null>(null);
  const jobs = liveJobs.length ? liveJobs : (fetched ?? []);

  const [selectedId, setSelectedId] = useState<string | null>(initial?.id ?? null);
  const [creating, setCreating] = useState<boolean>(!initial?.id);
  const [doc, setDoc] = useState<{ source: string; path: string; title: string; pages?: number | null; scanned?: boolean } | null>(
    initial?.source && initial?.path
      ? { source: initial.source, path: initial.path, title: initial.title ?? initial.path.split("/").pop() ?? initial.path }
      : null,
  );
  const [style, setStyle] = useState<BriefStyle>(initial?.style ?? "executive");
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<SourceHit[]>([]);
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [undone, setUndone] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    if (!liveJobs.length) get<{ jobs: BriefJob[] }>("/api/briefs").then((r) => setFetched(r.jobs)).catch(() => {});
    return () => window.removeEventListener("keydown", esc);
  }, []);

  // Poll the active brief while running in case WebSocket snapshot is catching up.
  const active = useMemo(() => jobs.find((j) => j.id === selectedId) ?? null, [jobs, selectedId]);
  const [detail, setDetail] = useState<BriefJob | null>(null);
  useEffect(() => {
    if (!selectedId) { setDetail(null); return; }
    let alive = true;
    const load = () => get<BriefJob>(`/api/briefs/${selectedId}`).then((b) => alive && setDetail(b)).catch(() => {});
    load();
    const t = active?.status === "running" ? setInterval(load, 1500) : null;
    return () => { alive = false; if (t) clearInterval(t); };
  }, [selectedId, active?.status, active?.chunks_done, active?.stage, active?.saved_uid]);

  const shown = (detail && detail.id === selectedId ? detail : active) ?? null;

  // Search existing documents in Bookshelf when picking one to summarize
  useEffect(() => {
    if (!creating) return;
    let alive = true;
    const term = q.trim();
    const t = setTimeout(() => {
      if (!term) { setHits([]); return; }
      get<{ results: SourceHit[] }>(`/api/sources/search?q=${encodeURIComponent(term)}`)
        .then((r) => alive && setHits(r.results.slice(0, 8))).catch(() => alive && setHits([]));
    }, 150);
    return () => { alive = false; clearTimeout(t); };
  }, [q, creating]);

  const engine = panels.engine?.serving;
  const [ais, setAis] = useState<AI[]>([]);
  const [pickedKey, setPickedKey] = useState<string>("");

  useEffect(() => {
    let alive = true;
    get<{ ais: AI[] }>("/api/ais").then((r) => {
      if (!alive) return;
      const list = (r.ais ?? []).filter((a) => a.agent === "chat" && a.provider && a.model);
      setAis(list);
      setPickedKey((cur) => {
        if (cur && list.some((a) => `${a.provider}|${a.model}` === cur)) return cur;
        // Default strictly to local models (running first, then on-disk). Never silently pick a cloud API (D54).
        const runningLocal = list.find((a) => a.provider === "engine" && a.loaded);
        const anyLocal = list.find((a) => a.kind === "local");
        const pick = runningLocal ?? anyLocal ?? null;
        return pick ? `${pick.provider}|${pick.model}` : "";
      });
    }).catch(() => {});
    return () => { alive = false; };
  }, [engine?.id, engine?.ready]);

  const pickedAi = useMemo(
    () => ais.find((a) => `${a.provider}|${a.model}` === pickedKey) ?? null,
    [ais, pickedKey],
  );

  const startBrief = async (targetDoc: { source: string; path: string }, pickStyle: BriefStyle) => {
    if (!pickedAi) {
      setErr("No model is chosen for this brief. Start a local model or explicitly pick one above.");
      return;
    }
    setBusy(true); setErr(null);
    try {
      const job = await post<BriefJob>("/api/briefs", {
        source: targetDoc.source, path: targetDoc.path, style: pickStyle,
        provider: pickedAi.provider, model: pickedAi.model,
      });
      setDetail(job);
      setSelectedId(job.id);
      setCreating(false);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setBusy(false);
  };

  const cancelBrief = async (bid: string) => {
    setErr(null);
    try { setDetail(await post<BriefJob>(`/api/briefs/${bid}/cancel`)); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };

  const saveBrief = async (bid: string) => {
    setSaving(true); setErr(null);
    try {
      const r = await post<{ uid: string; batch_id: string; path: string; brief: BriefJob }>(`/api/briefs/${bid}/save`, {});
      setDetail(r.brief);
      setUndone((u) => ({ ...u, [bid]: false }));
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSaving(false);
  };

  const undoSave = async (bid: string, batchId: string) => {
    setErr(null);
    try {
      await post(`/api/vault/batches/${encodeURIComponent(batchId)}/undo`);
      setUndone((u) => ({ ...u, [bid]: true }));
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
  };

  const copyMd = async (md: string) => {
    try { await navigator.clipboard.writeText(md); setCopied(true); setTimeout(() => setCopied(false), 1800); } catch { /* ignore */ }
  };

  const onUploaded = (docs: UploadedDoc[]) => {
    const first = docs[0];
    if (first) setDoc({ source: first.source, path: first.path, title: first.title, pages: first.pages, scanned: first.scanned });
  };

  return createPortal(
    <div className="fixed inset-0 z-40 flex justify-center bg-void/65 p-2 backdrop-blur-sm sm:p-6" onClick={onClose}>
      <div className="panel flex h-full max-h-[860px] w-full max-w-[1160px] min-w-0 flex-col" onClick={(e) => e.stopPropagation()} data-testid="quick-brief-modal">
        <div className="panel-head">
          <span className="tab">QUICK BRIEF</span>
          <span className="min-w-0 flex-1 truncate normal-case tracking-normal text-mute">fast, cited document summaries on this computer</span>
          <button onClick={onClose} className="text-mute hover:text-cyan" aria-label="close">✕</button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          {/* Left rail: new brief + recent briefs */}
          <aside className="flex flex-none flex-col border-b border-cyan/20 md:w-[270px] md:border-b-0 md:border-r">
            <div className="border-b border-cyan/15 p-2.5">
              <button className="chip h-8 w-full justify-center font-semibold" style={SOLID}
                onClick={() => { setCreating(true); setSelectedId(null); setErr(null); }}>+ SUMMARIZE A DOC</button>
            </div>
            <div className="min-h-0 flex-1 overflow-auto px-1.5 py-2 max-md:max-h-36">
              {jobs.length === 0 ? (
                <p className="copy px-2 py-2 text-[12px] text-mute">Your summaries show up here so you can reopen or save them any time.</p>
              ) : jobs.map((j) => (
                <button key={j.id} onClick={() => { setSelectedId(j.id); setCreating(false); setErr(null); }}
                  className={`grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-2 border-l-2 px-2 py-1.5 text-left ${!creating && selectedId === j.id ? "border-cyan bg-cyan/10" : "border-transparent hover:bg-cyan/5"}`}>
                  <span className={`h-2 w-2 rounded-full ${j.status === "running" ? "bg-amber pulse-amber" : j.status === "done" ? "bg-cyan" : "bg-red/80"}`} />
                  <span className="copy truncate text-[12.5px] text-ink">{j.title}</span>
                  <span className="text-[10.5px] text-mute">{ago(j.updated, now)}</span>
                  <span />
                  <span className="col-span-2 truncate text-[10.5px] text-mute">
                    {j.style_label}{j.saved_uid && !undone[j.id] ? " · saved" : ""}
                  </span>
                </button>
              ))}
            </div>
          </aside>

          {/* Right pane: either New Brief setup or Active Brief view */}
          <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-auto px-5 py-4">
            {err && <div className="copy mb-3 border border-amber/50 bg-amber/5 px-3 py-2 text-[12.5px] text-amber">{err}</div>}

            {creating || !shown ? (
              <div className="flex max-w-[740px] flex-col gap-5">
                <div>
                  <h2 className="display m-0 text-[20px] normal-case tracking-[.05em] text-ink">1 · Pick or drop a document</h2>
                  <p className="copy mt-1 text-[13px] text-mute">PDF, Word, PowerPoint slides, Excel, or text. Long documents are read section by section so nothing gets cut off.</p>
                </div>

                {doc ? (
                  <div className="flex flex-wrap items-center gap-3 border border-cyan/40 bg-cyan/5 px-3.5 py-2.5">
                    <div className="min-w-0 flex-1">
                      <div className="copy truncate text-[14px] text-ink">{doc.title}</div>
                      <div className="font-mono text-[11px] text-mute">{doc.source}/{doc.path}{doc.pages ? ` · ${doc.pages} page${doc.pages === 1 ? "" : "s"}` : ""}</div>
                    </div>
                    <button className="chip mute" onClick={() => setDoc(null)}>CHANGE FILE</button>
                  </div>
                ) : (
                  <div className="flex flex-col gap-3">
                    <AddDocs onUploaded={onUploaded} hideQuickBrief />
                    <div className="flex flex-col gap-1.5">
                      <span className="copy text-[12px] text-mute">Or pick a document already in your Bookshelf:</span>
                      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Type a file name or topic to find it…"
                        className="copy border border-cyan/30 bg-void/80 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                      {hits.length > 0 && (
                        <div className="flex flex-col border border-cyan/20">
                          {hits.map((h) => (
                            <button key={h.source + h.path} onClick={() => { setDoc({ source: h.source, path: h.path, title: h.title }); setQ(""); setHits([]); }}
                              className="flex items-baseline gap-2 border-b border-cyan/10 px-3 py-1.5 text-left hover:bg-cyan/10">
                              <span className="copy min-w-0 flex-1 truncate text-[13px] text-ink">{h.title}</span>
                              <span className="font-mono text-[11px] text-mute">{h.source}/{h.path}</span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {doc?.scanned && (
                  <div className="copy border border-amber/50 bg-amber/5 px-3.5 py-2.5 text-[13px] text-amber">
                    This PDF looks like a scan (images only, with no selectable text). Text-based PDFs summarize today; built-in offline OCR arrives in the next update.
                  </div>
                )}

                <div className="flex flex-col gap-2">
                  <h2 className="display m-0 text-[16px] normal-case tracking-[.05em] text-ink">2 · Choose a brief style</h2>
                  <div className="grid gap-2.5 sm:grid-cols-3">
                    {BRIEF_STYLES.map((st) => (
                      <button key={st.id} type="button" onClick={() => setStyle(st.id)}
                        className={`flex flex-col gap-1 border p-3 text-left transition ${style === st.id ? "border-cyan bg-cyan/10" : "border-cyan/25 hover:border-cyan/60"}`}>
                        <span className="display text-[13px] tracking-[.08em] text-ink">{st.label}</span>
                        <span className="copy text-[12px] leading-snug text-mute">{st.blurb}</span>
                      </button>
                    ))}
                  </div>
                </div>

                <div className="flex flex-col gap-2">
                  <h2 className="display m-0 text-[16px] normal-case tracking-[.05em] text-ink">3 · Model for this brief</h2>
                  {ais.length > 0 ? (
                    <div className="flex flex-wrap items-center gap-2">
                      <select value={pickedKey} onChange={(e) => { setPickedKey(e.target.value); setErr(null); }}
                        aria-label="Model for this brief" data-testid="brief-model-select"
                        className="copy min-w-[260px] flex-1 border border-cyan/35 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan">
                        {!pickedKey && <option value="">— No local model chosen (pick a model) —</option>}
                        {ais.filter((a) => a.kind === "local").length > 0 && (
                          <optgroup label="On this computer (free · private)">
                            {ais.filter((a) => a.kind === "local").map((a) => (
                              <option key={`${a.provider}|${a.model}`} value={`${a.provider}|${a.model}`}>
                                {a.name ?? shortModel(a.model ?? "")} {a.loaded ? "(running)" : "(on disk · starts automatically)"}
                              </option>
                            ))}
                          </optgroup>
                        )}
                        {ais.filter((a) => a.kind === "cloud").length > 0 && (
                          <optgroup label="Cloud AIs (uses your API key / credits)">
                            {ais.filter((a) => a.kind === "cloud").map((a) => (
                              <option key={`${a.provider}|${a.model}`} value={`${a.provider}|${a.model}`}>
                                {a.label} (cloud)
                              </option>
                            ))}
                          </optgroup>
                        )}
                      </select>
                      <button className="chip mute h-8" onClick={onModels}>MODELS</button>
                    </div>
                  ) : (
                    <div className="copy flex flex-wrap items-center gap-2 border border-amber/45 bg-amber/5 px-3 py-2 text-[12.5px] text-amber">
                      <span className="min-w-0 flex-1">No model is ready yet. Download or start a local model first so your document stays private on this computer.</span>
                      <button className="chip h-7" onClick={onModels}>OPEN MODELS →</button>
                    </div>
                  )}
                  {ais.length > 0 && !pickedAi && (
                    <div className="copy border border-amber/45 bg-amber/5 px-3 py-1.5 text-[12px] text-amber">
                      No local model is chosen for this brief. Pick a cloud model above if you want to use API credits, or open <b>MODELS</b> to start a local model.
                    </div>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-3 border-t border-cyan/15 pt-3">
                  <button className="chip h-9 px-5 font-semibold" style={SOLID} disabled={!doc || !!doc.scanned || !pickedAi || busy}
                    onClick={() => doc && startBrief(doc, style)}>
                    {busy ? "STARTING…" : `CREATE ${BRIEF_STYLES.find((s) => s.id === style)?.label.toUpperCase()} →`}
                  </button>
                  {pickedAi?.kind === "cloud" && (
                    <span className="copy text-[11.5px] text-amber">Runs on {pickedAi.where} (cloud API)</span>
                  )}
                  {doc && !doc.scanned && onDeepDigest && (
                    <button className="copy ml-auto text-[12px] text-mute hover:text-cyan"
                      onClick={() => { onClose(); onDeepDigest({ source: doc.source, path: doc.path }); }}>
                      Long textbook? Open chapter-by-chapter Deep Digest →
                    </button>
                  )}
                </div>
              </div>
            ) : (
              <div className="flex min-h-0 flex-1 flex-col gap-3">
                <div className="flex flex-wrap items-baseline gap-2 border-b border-cyan/20 pb-3">
                  <h2 className="display m-0 text-[20px] normal-case tracking-[.04em] text-ink">{shown.title}</h2>
                  <span className="chip">{shown.style_label}</span>
                  {shown.pages && <span className="text-[11.5px] text-mute">{shown.pages} pages</span>}
                  <span className="text-[11.5px] text-mute">· {shortModel(shown.model)}</span>
                  <div className="ml-auto flex flex-wrap gap-1">
                    {BRIEF_STYLES.filter((s) => s.id !== shown.style).map((s) => (
                      <button key={s.id} className="chip mute h-6 normal-case tracking-normal" disabled={busy || shown.status === "running"}
                        onClick={() => startBrief({ source: shown.source, path: shown.path }, s.id)}
                        title={`Re-summarize as a ${s.label}`}>
                        try {s.short}
                      </button>
                    ))}
                  </div>
                </div>

                {shown.status === "running" && (
                  <div className="flex flex-col gap-3 border border-cyan/35 bg-cyan/5 p-4" role="status">
                    <div className="flex items-center gap-3">
                      <span className="h-2.5 w-2.5 rounded-full bg-cyan pulse-amber" />
                      <span className="copy text-[14px] text-ink">
                        {shown.stage === "synthesizing"
                          ? "Combining section notes into one cited brief…"
                          : shown.chunks_total > 1
                            ? <>Reading section <Num className="text-[15px]">{Math.min(shown.chunks_done + 1, shown.chunks_total)}</Num> of <Num className="text-[15px]">{shown.chunks_total}</Num>…</>
                            : "Reading and summarizing on this computer…"}
                      </span>
                      <button className="chip mute ml-auto" onClick={() => cancelBrief(shown.id)}>CANCEL</button>
                    </div>
                    {shown.chunks_total > 1 && (
                      <Meter label={shown.stage === "synthesizing" ? "synthesizing" : "sections read"}
                        value={String(shown.chunks_done)} of={String(shown.chunks_total)}
                        pct={shown.stage === "synthesizing" ? 92 : (shown.chunks_done / shown.chunks_total) * 85} />
                    )}
                    <p className="copy m-0 text-[12px] text-mute">Private and local — nothing leaves this computer.</p>
                  </div>
                )}

                {shown.status === "failed" && (
                  <div className="flex flex-col gap-2 border border-amber/50 bg-amber/5 p-4">
                    <p className="copy m-0 text-[13.5px] text-amber">{shown.error || "Summarizing stopped unexpectedly."}</p>
                    <div className="flex gap-2">
                      <button className="chip" onClick={() => startBrief({ source: shown.source, path: shown.path }, shown.style)}>TRY AGAIN</button>
                      {!engine?.ready && <button className="chip mute" onClick={onModels}>OPEN MODELS</button>}
                    </div>
                  </div>
                )}

                {shown.status === "cancelled" && (
                  <div className="flex items-center gap-3 border border-cyan/20 p-4">
                    <span className="copy text-[13px] text-mute">Brief cancelled.</span>
                    <button className="chip" onClick={() => startBrief({ source: shown.source, path: shown.path }, shown.style)}>RUN AGAIN</button>
                  </div>
                )}

                {shown.status === "done" && shown.markdown && (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      {shown.saved_uid && !undone[shown.id] ? (
                        <>
                          <span className="chip">✓ SAVED TO BOOKSHELF</span>
                          <button className="chip mute" onClick={() => { onClose(); onOpenNote(shown.saved_uid!); }}>OPEN NOTE</button>
                          {shown.saved_batch && (
                            <button className="chip mute" onClick={() => undoSave(shown.id, shown.saved_batch!)}>UNDO</button>
                          )}
                        </>
                      ) : (
                        <button className="chip h-8 px-4 font-semibold" style={SOLID} disabled={saving} onClick={() => saveBrief(shown.id)}>
                          {saving ? "SAVING…" : "SAVE TO BOOKSHELF"}
                        </button>
                      )}
                      <button className="chip h-8" onClick={() => {
                        onClose();
                        onAskDoc(`Using "${shown.title}", let's go deeper on the main takeaways and figures.`);
                      }}>ASK A FOLLOW-UP →</button>
                      <button className="chip mute h-8" onClick={() => copyMd(shown.markdown!)}>
                        {copied ? "COPIED ✓" : "COPY"}
                      </button>
                    </div>

                    <article className="prose-sage copy min-h-0 flex-1 overflow-auto border border-cyan/20 bg-void/50 p-4 text-[14px] leading-relaxed text-ink/90">
                      <Markdown remarkPlugins={[remarkGfm]} components={{ img: () => null }}>
                        {shown.markdown}
                      </Markdown>
                    </article>

                    <div className="flex flex-wrap items-center gap-3 text-[11.5px] text-mute">
                      <span>Source: <span className="font-mono">{shown.source}/{shown.path}</span></span>
                      {onDeepDigest && (
                        <button className="ml-auto hover:text-cyan" onClick={() => { onClose(); onDeepDigest({ source: shown.source, path: shown.path }); }}>
                          Need chapter-by-chapter study notes? Deep Digest →
                        </button>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>,
    document.body,
  );
}
