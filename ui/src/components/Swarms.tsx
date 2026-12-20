import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { get, post } from "../api";
import type { AI, JobApplication, Panels, SourceFile, SwarmDef, SwarmRun, SwarmsPanel } from "../types";
import { ago, shortModel, useNow } from "../util";
import AddDocs from "./AddDocs";
import { Num } from "./Readout";

const SOLID = { background: "var(--color-cyan)", color: "var(--color-void)" };

const STATUS_LABEL: Record<string, string> = {
  pending_approval: "WAITING IN INBOX",
  approved: "APPROVED · READY TO SUBMIT",
  submitted: "SUBMITTED",
  confirmed: "CONFIRMED",
  rejected: "REJECTED",
};

const STATUS_TONE: Record<string, string> = {
  pending_approval: "amber",
  approved: "",
  submitted: "",
  confirmed: "",
  rejected: "red",
};

type InspectedJob = {
  company: string; role: string; location: string; url: string;
  questions: { label: string; required: boolean; type: string }[];
  resolved: boolean;
};

/** Personal Agents & Task Swarms Studio (D55, D56): apply directly to a single job URL or run structured
 *  multi-agent swarms with live IDE step lanes, inline document attach, and an Application Tracker. */
export default function SwarmsModal({ panels, onClose, onModels, onOpenNote }: {
  panels: Panels; onClose: () => void; onModels: () => void; onOpenNote?: (ref: string) => void;
}) {
  const now = useNow(15000);
  const [fetched, setFetched] = useState<SwarmsPanel | null>(null);
  const data = panels.swarms ?? fetched;
  const swarms = data?.swarms ?? [];
  const runs = data?.runs ?? [];
  const applications = data?.applications ?? [];

  const [view, setView] = useState<"swarm" | "run" | "tracker" | "profile" | "create">("swarm");
  const [selectedSwarmId, setSelectedSwarmId] = useState<string>("tpl_internship_2027");
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [ais, setAis] = useState<AI[]>([]);
  const [pickedKey, setPickedKey] = useState<string>("");

  // Run input state (defaults to single-link mode for zero clutter!)
  const [applyMode, setApplyMode] = useState<"single" | "scout">("single");
  const [jobUrl, setJobUrl] = useState("");
  const [inspectingJob, setInspectingJob] = useState(false);
  const [inspectedJob, setInspectedJob] = useState<InspectedJob | null>(null);
  const [sourceFiles, setSourceFiles] = useState<SourceFile[]>([]);
  const [selectedDocKeys, setSelectedDocKeys] = useState<string[]>([]);
  const [docsInit, setDocsInit] = useState(false);

  const [goal, setGoal] = useState("Find 2027 summer finance & analyst internships I qualify for at Fortune 500 & top tech companies.");
  const [keywords, setKeywords] = useState("2027, summer, intern, finance, analyst, corporate, investment");
  const [boardsText, setBoardsText] = useState(
    "workday:blackrock:wd1:BlackRock_Professional, workday:mastercard:wd1:CorporateCareers, workday:capitalone:wd12:Capital_One, greenhouse:stripe, greenhouse:coinbase, greenhouse:robinhood, lever:palantir, ashby:ramp"
  );
  const [manualJobs, setManualJobs] = useState("");
  const [maxApps, setMaxApps] = useState(3);
  const [selectedSkills, setSelectedSkills] = useState<string[]>([]);
  const [running, setRunning] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Profile & Browser Auto-fill state
  const [profile, setProfile] = useState<Record<string, string>>({});
  const [profileDirty, setProfileDirty] = useState(false);
  const [savingProfile, setSavingProfile] = useState(false);
  const [fillingId, setFillingId] = useState<string | null>(null);
  const [installingBrowser, setInstallingBrowser] = useState(false);
  const [syncingGmail, setSyncingGmail] = useState(false);

  // Create custom swarm + AI-Guided Workflow Designer state (D58)
  const [createMode, setCreateMode] = useState<"ai" | "manual">("ai");
  const [designPrompt, setDesignPrompt] = useState("");
  const [designing, setDesigning] = useState(false);
  const [designSummary, setDesignSummary] = useState<string | null>(null);
  const [designQuestions, setDesignQuestions] = useState<string[]>([]);
  const [designReply, setDesignReply] = useState("");
  const [designConvo, setDesignConvo] = useState<{ role: string; content: string }[]>([]);
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newFolder, setNewFolder] = useState("Workflows");
  const [newTools, setNewTools] = useState<string[]>(["bookshelf", "files"]);
  const [newSchedule, setNewSchedule] = useState<"manual" | "daily" | "weekly">("manual");
  const [newHour, setNewHour] = useState<number>(8);
  const [newDefaultGoal, setNewDefaultGoal] = useState("");
  const [newAgents, setNewAgents] = useState([
    { name: "Researcher", role: "Searches your Bookshelf and documents", prompt: "Use your tools to search the user's Bookshelf notes and uploaded files, then extract the key facts with citations." },
    { name: "Synthesizer", role: "Writes the final structured brief", prompt: "Combine the findings into a crisp, cited markdown note ready for the Inbox." },
  ]);
  const [creatingSwarm, setCreatingSwarm] = useState(false);
  const [savingSched, setSavingSched] = useState(false);

  // Tracker state
  const [appFilter, setAppFilter] = useState<string>("all");
  const [openAppId, setOpenAppId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [openThink, setOpenThink] = useState<Record<string, boolean>>({});

  const skills = data?.skills ?? [];
  const gmail = data?.gmail;
  const gmailMatches = data?.gmail_matches ?? [];
  const browser = data?.browser;

  const refresh = () => get<SwarmsPanel>("/api/swarms").then(setFetched).catch(() => {});
  const loadSourceFiles = () => get<{ files: SourceFile[] }>("/api/sources/files").then((r) => {
    const list = r.files ?? [];
    setSourceFiles(list);
    if (!docsInit && list.length > 0) {
      const auto = list
        .filter((f) => /resume|transcript|recommend|reference|letter|\bcv\b/i.test(f.title))
        .slice(0, 6)
        .map((f) => `${f.source}:${f.path}`);
      if (auto.length) setSelectedDocKeys(auto);
      setDocsInit(true);
    }
  }).catch(() => {});

  useEffect(() => {
    refresh();
    loadSourceFiles();
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, []);

  useEffect(() => {
    if (data?.profile && !profileDirty) setProfile(data.profile);
  }, [data?.profile, profileDirty]);

  useEffect(() => {
    let alive = true;
    get<{ ais: AI[] }>("/api/ais").then((r) => {
      if (!alive) return;
      const list = (r.ais ?? []).filter((a) => a.agent === "chat" && a.provider && a.model);
      setAis(list);
      setPickedKey((cur) => {
        if (cur && list.some((a) => `${a.provider}|${a.model}` === cur)) return cur;
        const runningLocal = list.find((a) => a.provider === "engine" && a.loaded);
        const anyLocal = list.find((a) => a.kind === "local");
        const pick = runningLocal ?? anyLocal ?? null;
        return pick ? `${pick.provider}|${pick.model}` : "";
      });
    }).catch(() => {});
    return () => { alive = false; };
  }, [panels.engine?.serving?.id, panels.engine?.serving?.ready]);

  const activeSwarm: SwarmDef | null = useMemo(
    () => swarms.find((s) => s.id === selectedSwarmId) ?? swarms[0] ?? null,
    [swarms, selectedSwarmId],
  );
  const activeRun: SwarmRun | null = useMemo(
    () => runs.find((r) => r.id === selectedRunId) ?? null,
    [runs, selectedRunId],
  );
  const pickedAi = useMemo(
    () => ais.find((a) => `${a.provider}|${a.model}` === pickedKey) ?? null,
    [ais, pickedKey],
  );

  // Poll active run while running
  useEffect(() => {
    if (!activeRun || activeRun.status !== "running") return;
    const t = setInterval(refresh, 1500);
    return () => clearInterval(t);
  }, [activeRun?.id, activeRun?.status]);

  const toggleSkill = (sid: string) => setSelectedSkills((prev) =>
    prev.includes(sid) ? prev.filter((x) => x !== sid) : [...prev, sid]
  );
  const toggleDoc = (key: string) => setSelectedDocKeys((prev) =>
    prev.includes(key) ? prev.filter((x) => x !== key) : [...prev, key]
  );

  const inspectLink = async () => {
    const u = jobUrl.trim();
    if (!u) return;
    setInspectingJob(true); setErr(null); setInspectedJob(null);
    try {
      const info = await post<InspectedJob>("/api/swarms/inspect-job", { url: u });
      setInspectedJob(info);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setInspectingJob(false);
  };

  const startRun = async () => {
    if (!activeSwarm) return;
    if (!pickedAi) {
      setErr("Pick a local or cloud model below before launching.");
      return;
    }
    if (activeSwarm.template === "internship_scout" && applyMode === "single" && !jobUrl.trim()) {
      setErr("Paste a job application link first (e.g. https://stripe.com/careers/apply/...), or switch to Scout Multiple Boards.");
      return;
    }
    setRunning(true); setErr(null); setNotice(null);
    try {
      const doc_refs = selectedDocKeys.map((k) => {
        const i = k.indexOf(":");
        return { source: k.slice(0, i), path: k.slice(i + 1) };
      });
      const input = activeSwarm.template === "internship_scout"
        ? (applyMode === "single"
            ? { job_url: jobUrl.trim(), doc_refs, skill_ids: selectedSkills }
            : { goal, keywords, boards: boardsText, manual_jobs: manualJobs, max_apps: maxApps, doc_refs, skill_ids: selectedSkills })
        : { goal, skill_ids: selectedSkills };
      const r = await post<SwarmRun>(`/api/swarms/${encodeURIComponent(activeSwarm.id)}/run`, {
        provider: pickedAi.provider, model: pickedAi.model, input,
      });
      await refresh();
      setSelectedRunId(r.id);
      setView("run");
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setRunning(false);
  };

  const cancelRun = async (rid: string) => {
    setErr(null);
    try { await post(`/api/swarms/runs/${encodeURIComponent(rid)}/cancel`); await refresh(); }
    catch (e) { setErr(String((e as Error).message ?? e)); }
  };

  const toggleNewTool = (t: string) => setNewTools((prev) =>
    prev.includes(t) ? (prev.length > 1 ? prev.filter((x) => x !== t) : prev) : [...prev, t]
  );

  const runDesign = async (isFollowUp = false) => {
    const promptText = designPrompt.trim();
    if (!promptText) { setErr("Describe what you want your personal agent or workflow to do."); return; }
    if (!pickedAi) { setErr("Pick a local or cloud model before designing with AI."); return; }
    setDesigning(true); setErr(null); setNotice(null);
    const nextConvo = isFollowUp && designReply.trim()
      ? [...designConvo, { role: "assistant", content: designQuestions.join("\n") }, { role: "user", content: designReply.trim() }]
      : [];
    try {
      const r = await post<{
        mode: "questions" | "plan";
        questions?: string[];
        draft_note?: string;
        summary?: string;
        swarm?: {
          name: string; description: string; folder: string; tools: string[];
          schedule: "manual" | "daily" | "weekly"; default_goal: string;
          agents: { name: string; role: string; prompt: string }[];
        };
      }>("/api/swarms/design", {
        goal: promptText,
        conversation: nextConvo,
        provider: pickedAi.provider,
        model: pickedAi.model,
      });
      if (r.mode === "questions" && r.questions?.length) {
        setDesignQuestions(r.questions);
        setDesignSummary(r.draft_note ?? "Answer briefly so your model can tailor this workflow.");
        setDesignConvo(nextConvo);
        setDesignReply("");
      } else if (r.swarm) {
        setDesignQuestions([]);
        setDesignConvo([]);
        setDesignReply("");
        setDesignSummary(r.summary ?? "Workflow generated — review tools, schedule & agents below, then click SAVE & DEPLOY.");
        setNewName(r.swarm.name || "");
        setNewDesc(r.swarm.description || "");
        setNewFolder(r.swarm.folder || "Workflows");
        setNewTools(r.swarm.tools?.length ? r.swarm.tools : ["bookshelf", "files"]);
        setNewSchedule(r.swarm.schedule || "manual");
        setNewDefaultGoal(r.swarm.default_goal || promptText);
        if (r.swarm.agents?.length) setNewAgents(r.swarm.agents);
      }
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setDesigning(false);
  };

  const saveNewSwarm = async (andRun = false) => {
    setCreatingSwarm(true); setErr(null); setNotice(null);
    try {
      const cfg: Record<string, any> = {
        folder: newFolder.trim() || "Workflows",
        tools: newTools.length ? newTools : ["bookshelf", "files"],
        schedule: newSchedule,
        schedule_hour: newHour,
        default_goal: newDefaultGoal.trim() || newDesc.trim() || designPrompt.trim(),
      };
      if (newSchedule !== "manual" && pickedAi) {
        cfg.schedule_provider = pickedAi.provider;
        cfg.schedule_model = pickedAi.model;
      }
      const created = await post<SwarmDef>("/api/swarms", {
        name: newName, description: newDesc, template: "custom", agents: newAgents, config: cfg,
      });
      await refresh();
      const runGoal = cfg.default_goal || newName;
      setNewName(""); setNewDesc(""); setDesignPrompt(""); setDesignSummary(null); setDesignQuestions([]);
      setSelectedSwarmId(created.id);
      setGoal(runGoal);
      if (andRun && pickedAi) {
        const r = await post<SwarmRun>(`/api/swarms/${encodeURIComponent(created.id)}/run`, {
          provider: pickedAi.provider, model: pickedAi.model, input: { goal: runGoal, skill_ids: selectedSkills },
        });
        await refresh();
        setSelectedRunId(r.id);
        setView("run");
      } else {
        setView("swarm");
      }
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setCreatingSwarm(false);
  };

  const saveSchedule = async (sw: SwarmDef, schedule: "manual" | "daily" | "weekly", hour = 8) => {
    setSavingSched(true); setErr(null); setNotice(null);
    try {
      await post(`/api/swarms/${encodeURIComponent(sw.id)}/schedule`, {
        schedule,
        hour,
        default_goal: goal.trim() || sw.config?.default_goal || sw.description,
        provider: pickedAi?.provider ?? sw.config?.schedule_provider ?? null,
        model: pickedAi?.model ?? sw.config?.schedule_model ?? null,
      });
      await refresh();
      setNotice(schedule === "manual" ? `Schedule disabled for ${sw.name}.` : `${sw.name} scheduled ${schedule} at ${String(hour).padStart(2, "0")}:00 (local time).`);
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSavingSched(false);
  };

  const deleteSwarm = async (sid: string) => {
    setErr(null);
    try {
      await post(`/api/swarms/${encodeURIComponent(sid)}/delete`);
      await refresh();
      setSelectedSwarmId("tpl_internship_2027");
    } catch (e) { setErr(String((e as Error).message ?? e)); }
  };

  const setAppStatus = async (aid: string, status: JobApplication["status"]) => {
    setErr(null);
    try { await post(`/api/swarms/applications/${encodeURIComponent(aid)}/status`, { status }); await refresh(); }
    catch (e) { setErr(String((e as Error).message ?? e)); }
  };

  const autofillApp = async (app: JobApplication) => {
    setFillingId(app.id); setErr(null); setNotice(null);
    try {
      const r = await post<{ message: string; browser: string; filled: string[]; resume_attached: boolean }>(
        `/api/swarms/applications/${encodeURIComponent(app.id)}/autofill`,
      );
      setNotice(r.message);
      await refresh();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setFillingId(null);
  };

  const saveProfile = async () => {
    setSavingProfile(true); setErr(null); setNotice(null);
    try {
      const saved = await post<Record<string, string>>("/api/swarms/profile", { profile });
      setProfile(saved); setProfileDirty(false);
      setNotice("Candidate profile saved locally. Future applications and browser auto-fill will use these verified details.");
      await refresh();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSavingProfile(false);
  };

  const installFallbackBrowser = async () => {
    setInstallingBrowser(true); setErr(null); setNotice(null);
    try {
      const r = await post<{ version?: string; already?: boolean }>("/api/browser/install-fallback");
      setNotice(r.already ? "Standalone Chromium fallback is already installed." : `Standalone Chromium ${r.version ?? ""} installed as auto-fill fallback.`);
      await refresh();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setInstallingBrowser(false);
  };

  const syncGmailNow = async () => {
    setSyncingGmail(true); setErr(null); setNotice(null);
    try {
      const r = await post<{ checked: number; new_matches: any[] }>("/api/google/gmail/sync");
      setNotice(r.new_matches.length > 0
        ? `Found ${r.new_matches.length} new confirmation/interview email${r.new_matches.length === 1 ? "" : "s"} in Gmail — flagged in your Inbox & Tracker.`
        : r.checked === 0
          ? "No active applications to match in Gmail yet."
          : `Checked Gmail across ${r.checked} compan${r.checked === 1 ? "y" : "ies"} — no new confirmation emails yet.`);
      await refresh();
    } catch (e) {
      setErr(String((e as Error).message ?? e));
    }
    setSyncingGmail(false);
  };

  const copyFields = async (app: JobApplication) => {
    const lines = [
      `${app.company} — ${app.role}`,
      ...Object.entries(app.fields || {}).map(([k, v]) => `${k}: ${v}`),
      "",
      app.cover_letter || "",
    ].join("\n");
    try {
      await navigator.clipboard.writeText(lines);
      setCopiedId(app.id);
      setTimeout(() => setCopiedId(null), 1800);
    } catch { /* ignore */ }
  };

  const filteredApps = useMemo(
    () => (appFilter === "all" ? applications : applications.filter((a) => a.status === appFilter)),
    [applications, appFilter],
  );

  return createPortal(
    <div className="fixed inset-0 z-40 flex justify-center bg-void/65 p-2 backdrop-blur-sm sm:p-5" onClick={onClose}>
      <div className="panel flex h-full max-h-[880px] w-full max-w-[1220px] min-w-0 flex-col" onClick={(e) => e.stopPropagation()} data-testid="swarms-modal">
        <div className="panel-head">
          <span className="tab">AGENTS &amp; SWARMS</span>
          <span className="min-w-0 flex-1 truncate normal-case tracking-normal text-mute">
            deploy personal agents &amp; multi-agent task swarms · approval-gated in your Inbox
          </span>
          <button onClick={onClose} className="text-mute hover:text-cyan" aria-label="close">✕</button>
        </div>

        <div className="flex min-h-0 flex-1 flex-col md:flex-row">
          {/* Left rail */}
          <aside className="flex flex-none flex-col border-b border-cyan/20 md:w-[295px] md:border-b-0 md:border-r">
            <div className="flex flex-wrap gap-1.5 border-b border-cyan/15 p-2.5">
              <button className="chip h-8 flex-1 justify-center font-semibold" style={SOLID}
                onClick={() => { setView("create"); setErr(null); setNotice(null); }}>+ NEW SWARM</button>
              <button className={`chip h-8 px-2.5 ${view === "tracker" ? "" : "mute"}`}
                onClick={() => { setView("tracker"); setErr(null); setNotice(null); }}>
                TRACKER <Num className="ml-1 text-[13px]">{applications.length}</Num>
              </button>
              <button className={`chip h-7 w-full justify-center ${view === "profile" ? "" : "mute"}`}
                onClick={() => { setView("profile"); setErr(null); setNotice(null); }}>
                CANDIDATE PROFILE &amp; BROWSER
              </button>
            </div>

            <div className="min-h-0 flex-1 overflow-auto px-2 py-2 max-md:max-h-44">
              <div className="display mx-1 mb-1 text-[10.5px] tracking-[.18em] text-mute">YOUR SWARMS</div>
              {swarms.map((sw) => (
                <button key={sw.id} onClick={() => { setSelectedSwarmId(sw.id); setView("swarm"); setErr(null); setNotice(null); }}
                  className={`mb-1 block w-full border-l-2 px-2 py-1.5 text-left ${view === "swarm" && activeSwarm?.id === sw.id ? "border-cyan bg-cyan/10" : "border-transparent hover:bg-cyan/5"}`}>
                  <div className="copy truncate text-[13px] text-ink">{sw.name}</div>
                  <div className="text-[10.5px] text-mute">{sw.agents.length} agent{sw.agents.length === 1 ? "" : "s"}{sw.builtin ? " · starter" : " · custom"}</div>
                </button>
              ))}

              {runs.length > 0 && (
                <>
                  <div className="display mx-1 mb-1 mt-3 text-[10.5px] tracking-[.18em] text-mute">RECENT RUNS</div>
                  {runs.slice(0, 10).map((r) => (
                    <button key={r.id} onClick={() => { setSelectedRunId(r.id); setView("run"); setErr(null); setNotice(null); }}
                      className={`mb-1 grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-2 border-l-2 px-2 py-1.5 text-left ${view === "run" && selectedRunId === r.id ? "border-cyan bg-cyan/10" : "border-transparent hover:bg-cyan/5"}`}>
                      <span className={`h-2 w-2 rounded-full ${r.status === "running" ? "bg-amber pulse-amber" : r.status === "done" ? "bg-cyan" : "bg-red/80"}`} />
                      <span className="copy truncate text-[12px] text-ink">{r.swarm_name}</span>
                      <span className="text-[10.5px] text-mute">{ago(r.updated, now)}</span>
                    </button>
                  ))}
                </>
              )}
            </div>
          </aside>

          {/* Main right workspace */}
          <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-auto px-5 py-4">
            {err && <div className="copy mb-3 border border-amber/50 bg-amber/5 px-3 py-2 text-[12.5px] text-amber">{err}</div>}
            {notice && <div className="copy mb-3 border border-cyan/45 bg-cyan/5 px-3 py-2 text-[12.5px] text-cyan">{notice}</div>}

            {view === "swarm" && activeSwarm && (
              <div className="flex max-w-[820px] flex-col gap-4">
                <div className="flex flex-wrap items-start gap-2">
                  <div className="min-w-0 flex-1">
                    <h2 className="display m-0 text-[20px] normal-case tracking-[.04em] text-ink">{activeSwarm.name}</h2>
                    <p className="copy mt-1 text-[13px] text-ink/80">{activeSwarm.description}</p>
                  </div>
                  {!activeSwarm.builtin && (
                    <button className="chip red h-7" onClick={() => deleteSwarm(activeSwarm.id)}>DELETE</button>
                  )}
                </div>

                {/* Specialist pipeline */}
                <div>
                  <div className="display mb-1.5 text-[11px] tracking-[.16em] text-cyan/85">AGENT PIPELINE (RUNS STEP-BY-STEP · SAFE ON LAPTOPS)</div>
                  <div className="grid gap-2 sm:grid-cols-3">
                    {activeSwarm.agents.map((a, idx) => (
                      <div key={a.id} className="border border-cyan/25 bg-cyan/[.03] p-2.5">
                        <div className="display text-[12px] tracking-[.1em] text-cyan">{idx + 1} · {a.name}</div>
                        <p className="copy mb-0 mt-1 text-[12px] leading-snug text-ink/75">{a.role || a.prompt.slice(0, 100)}</p>
                      </div>
                    ))}
                  </div>
                </div>

                {/* Task configuration */}
                <div className="flex flex-col gap-3 border border-cyan/20 bg-void/40 p-3.5">
                  {activeSwarm.template === "internship_scout" ? (
                    <>
                      <div className="flex flex-wrap gap-1.5 border-b border-cyan/15 pb-2.5">
                        <button type="button" className={`chip h-7 ${applyMode === "single" ? "" : "mute"}`}
                          style={applyMode === "single" ? SOLID : undefined}
                          onClick={() => { setApplyMode("single"); setErr(null); }}>
                          APPLY TO ONE LINK
                        </button>
                        <button type="button" className={`chip h-7 ${applyMode === "scout" ? "" : "mute"}`}
                          style={applyMode === "scout" ? SOLID : undefined}
                          onClick={() => { setApplyMode("scout"); setErr(null); }}>
                          SCOUT MULTIPLE BOARDS
                        </button>
                      </div>

                      {applyMode === "single" ? (
                        <div className="flex flex-col gap-2">
                          <span className="display text-[11px] tracking-[.14em] text-cyan/85">1 · PASTE JOB APPLICATION LINK</span>
                          <div className="flex flex-wrap gap-2">
                            <input
                              value={jobUrl}
                              onChange={(e) => { setJobUrl(e.target.value); setInspectedJob(null); }}
                              placeholder="https://stripe.com/careers/apply/data-analyst-intern/8194291"
                              className="font-mono min-w-[260px] flex-1 border border-cyan/35 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none placeholder:text-mute/60 focus:border-cyan"
                            />
                            <button type="button" className="chip h-8 px-3" disabled={inspectingJob || !jobUrl.trim()} onClick={inspectLink}>
                              {inspectingJob ? "CHECKING…" : "INSPECT LINK"}
                            </button>
                          </div>
                          {inspectedJob && (
                            <div className="border border-cyan/35 bg-cyan/[.05] px-3 py-2 text-[12px]">
                              <div className="display text-[13px] text-ink">
                                {inspectedJob.company} — {inspectedJob.role}
                                {inspectedJob.location ? <span className="text-mute"> · {inspectedJob.location}</span> : null}
                              </div>
                              <div className="copy mt-0.5 text-[11.5px] text-cyan">
                                {inspectedJob.questions.length > 0
                                  ? `✓ Detected ${inspectedJob.questions.length} exact application questions (drafts tailored answers for every question).`
                                  : "✓ Link ready — will draft standard application fields + tailored cover letter."}
                              </div>
                            </div>
                          )}
                        </div>
                      ) : (
                        <>
                          <label className="flex flex-col gap-1">
                            <span className="display text-[11px] tracking-[.14em] text-mute">TASK / GOAL</span>
                            <textarea value={goal} onChange={(e) => setGoal(e.target.value)} rows={2}
                              placeholder="Describe the roles you want to scout…"
                              className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                          </label>
                          <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_130px]">
                            <label className="flex flex-col gap-1">
                              <span className="display text-[11px] tracking-[.14em] text-mute">ROLE KEYWORDS</span>
                              <input value={keywords} onChange={(e) => setKeywords(e.target.value)}
                                className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none focus:border-cyan" />
                            </label>
                            <label className="flex flex-col gap-1">
                              <span className="display text-[11px] tracking-[.14em] text-mute">MAX APPS / RUN</span>
                              <input type="number" min={1} max={8} value={maxApps} onChange={(e) => setMaxApps(Number(e.target.value) || 3)}
                                className="font-mono border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none focus:border-cyan" />
                            </label>
                          </div>
                          <label className="flex flex-col gap-1">
                            <span className="display text-[11px] tracking-[.14em] text-mute">PUBLIC ATS BOARDS (WORKDAY / GREENHOUSE / LEVER / ASHBY)</span>
                            <input value={boardsText} onChange={(e) => setBoardsText(e.target.value)}
                              placeholder="workday:blackrock:wd1:BlackRock_Professional, greenhouse:stripe, lever:palantir"
                              className="font-mono border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12px] text-ink outline-none focus:border-cyan" />
                          </label>
                          <label className="flex flex-col gap-1">
                            <span className="display text-[11px] tracking-[.14em] text-mute">EXTRA ROLES (OPTIONAL · ONE PER LINE)</span>
                            <textarea value={manualJobs} onChange={(e) => setManualJobs(e.target.value)} rows={2}
                              placeholder="Goldman Sachs | 2027 Summer Finance Analyst | https://..."
                              className="font-mono border border-cyan/25 bg-void/90 px-2.5 py-1.5 text-[11.5px] text-ink outline-none placeholder:text-mute focus:border-cyan" />
                          </label>
                        </>
                      )}

                      {/* Inline document drop + picker (no hopping back to Bookshelf -> Sources!) */}
                      <div className="flex flex-col gap-2 border-t border-cyan/15 pt-2.5">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="display text-[11px] tracking-[.14em] text-cyan/85">
                            2 · YOUR MATERIALS (RESUME, TRANSCRIPT, RECOMMENDATION LETTER)
                          </span>
                          <button type="button" className="ml-auto text-[11px] text-cyan underline" onClick={() => setView("profile")}>
                            Edit contact details / browser
                          </button>
                        </div>
                        <AddDocs
                          compact
                          hideQuickBrief
                          onUploaded={(added) => {
                            const keys = added.map((d) => `${d.source}:${d.path}`);
                            setSelectedDocKeys((prev) => [...new Set([...prev, ...keys])]);
                            loadSourceFiles();
                            setTimeout(loadSourceFiles, 1000);
                          }}
                        />
                        {sourceFiles.length > 0 && (
                          <div className="flex flex-wrap gap-1.5">
                            {sourceFiles.slice(0, 24).map((f) => {
                              const k = `${f.source}:${f.path}`;
                              const on = selectedDocKeys.includes(k);
                              return (
                                <button key={k} type="button" onClick={() => toggleDoc(k)} title={`${f.source}/${f.path}`}
                                  className={`chip h-7 ${on ? "" : "mute"}`}>
                                  {on ? "✓ " : "+ "}{f.title}
                                </button>
                              );
                            })}
                          </div>
                        )}
                        <span className="copy text-[11px] text-mute">
                          Selected files ({selectedDocKeys.length}) are read in full by the agent and saved in your Bookshelf. A resume PDF is auto-attached during browser auto-fill.
                        </span>
                      </div>
                    </>
                  ) : (
                    <div className="flex flex-col gap-2.5">
                      <label className="flex flex-col gap-1">
                        <span className="display text-[11px] tracking-[.14em] text-mute">TASK / GOAL</span>
                        <textarea value={goal} onChange={(e) => setGoal(e.target.value)} rows={2}
                          placeholder={activeSwarm.config?.default_goal || "Describe what you want this swarm to research, extract, or prepare…"}
                          className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                      </label>
                      <div className="flex flex-wrap items-center gap-2 border-t border-cyan/15 pt-2 text-[11px]">
                        <span className="display tracking-[.12em] text-mute">TOOLS:</span>
                        {((activeSwarm.config?.tools as string[] | undefined) ?? ["bookshelf", "files"]).map((t) => (
                          <span key={t} className="chip h-6 text-[10.5px]">{t}</span>
                        ))}
                        <span className="display ml-auto tracking-[.12em] text-mute">SCHEDULE:</span>
                        {(["manual", "daily", "weekly"] as const).map((sc) => {
                          const cur = (activeSwarm.config?.schedule ?? "manual") as string;
                          return (
                            <button key={sc} type="button" disabled={savingSched}
                              onClick={() => saveSchedule(activeSwarm, sc, activeSwarm.config?.schedule_hour ?? 8)}
                              className={`chip h-6 text-[10.5px] ${cur === sc ? "" : "mute"}`}>
                              {sc.toUpperCase()}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Drive & Bookshelf Agent Skills */}
                  {skills.length > 0 && (
                    <div className="flex flex-col gap-1.5 border-t border-cyan/15 pt-2.5">
                      <span className="display text-[11px] tracking-[.14em] text-cyan/85">ATTACH DRIVE &amp; BOOKSHELF AGENT SKILLS ({selectedSkills.length} SELECTED)</span>
                      <div className="flex flex-wrap gap-1.5">
                        {skills.map((sk) => {
                          const on = selectedSkills.includes(sk.id);
                          return (
                            <button key={sk.id} type="button" onClick={() => toggleSkill(sk.id)}
                              title={sk.origin}
                              className={`chip h-7 ${on ? "" : "mute"}`}>
                              {on ? "✓ " : "+ "}{sk.title}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  )}

                  {/* Explicit local-first model picker */}
                  <div className="flex flex-col gap-1.5 border-t border-cyan/15 pt-2.5">
                    <span className="display text-[11px] tracking-[.14em] text-mute">
                      {activeSwarm.template === "internship_scout" ? "3 · MODEL FOR THIS APPLICATION" : "MODEL FOR THIS SWARM"}
                    </span>
                    <div className="flex flex-wrap items-center gap-2">
                      <select value={pickedKey} onChange={(e) => { setPickedKey(e.target.value); setErr(null); }}
                        aria-label="Model for this swarm"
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
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <button className="chip h-9 px-5 font-semibold" style={SOLID} disabled={running || !pickedAi} onClick={startRun}>
                    {running
                      ? "DRAFTING…"
                      : activeSwarm.template === "internship_scout" && applyMode === "single"
                        ? "DRAFT APPLICATION →"
                        : "DEPLOY & RUN SWARM →"}
                  </button>
                  <span className="copy text-[12px] text-mute">
                    Filled applications and notes always land in your <b>Inbox</b> first for approval.
                  </span>
                </div>
              </div>
            )}

            {view === "run" && activeRun && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center gap-2 border-b border-cyan/20 pb-3">
                  <span className={`light ${activeRun.status === "done" ? "up" : activeRun.status === "running" ? "idle" : "down"}`} />
                  <div className="min-w-0 flex-1">
                    <div className="display text-[17px] text-ink">{activeRun.swarm_name}</div>
                    <div className="font-mono text-[11px] text-mute">
                      {shortModel(activeRun.model)} · {activeRun.status.toUpperCase()} · {ago(activeRun.updated, now)}
                    </div>
                  </div>
                  {activeRun.status === "running" && (
                    <button className="chip red h-7" onClick={() => cancelRun(activeRun.id)}>STOP RUN</button>
                  )}
                  <button className="chip mute h-7" onClick={() => setView("tracker")}>OPEN TRACKER →</button>
                </div>

                {activeRun.error && (
                  <div className="copy border border-red/50 bg-red/5 px-3 py-2 text-[12.5px] text-red">{activeRun.error}</div>
                )}

                {/* Per-agent IDE step lanes */}
                <div className="flex flex-col gap-3">
                  {activeRun.steps.map((st, i) => (
                    <div key={st.id} className={`border p-3 ${st.status === "running" ? "border-cyan bg-cyan/[.05]" : "border-cyan/20 bg-void/40"}`}>
                      <div className="flex items-center gap-2">
                        <span className={`font-mono text-[12px] ${st.status === "done" ? "text-cyan" : st.status === "running" ? "text-amber" : st.status === "failed" ? "text-red" : "text-mute"}`}>
                          {st.status === "done" ? "✓" : st.status === "running" ? "◌" : st.status === "failed" ? "✕" : "·"}
                        </span>
                        <span className="display text-[13px] tracking-[.08em] text-ink">{i + 1} · {st.name}</span>
                        <span className="font-mono text-[11px] text-mute">{st.status}</span>
                        {st.thinking && (
                          <button className="chip mute ml-auto h-6 text-[10.5px]"
                            onClick={() => setOpenThink((m) => ({ ...m, [st.id]: !m[st.id] }))}>
                            {openThink[st.id] ? "HIDE THINKING" : "SHOW THINKING"}
                          </button>
                        )}
                      </div>
                      {st.tool_calls && st.tool_calls.length > 0 && (
                        <div className="mt-2 flex flex-col gap-1 border border-cyan/20 bg-[#010a05] px-2.5 py-1.5" data-testid="step-tool-calls">
                          <div className="display text-[10px] tracking-[.14em] text-cyan/80">
                            TOOL CALLS ({st.tool_calls.length})
                          </div>
                          {st.tool_calls.map((tc, j) => (
                            <div key={j} className="flex flex-wrap items-baseline gap-2 font-mono text-[11px]">
                              <span className={tc.ok ? "text-cyan" : "text-red"}>{tc.ok ? "▸" : "✕"} {tc.tool}</span>
                              <span className="truncate text-mute">
                                {Object.entries(tc.args || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(" ")}
                              </span>
                              <span className="ml-auto shrink-0 text-ink/80">{tc.preview} · {tc.ms} ms</span>
                            </div>
                          ))}
                        </div>
                      )}
                      {openThink[st.id] && st.thinking && (
                        <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap border border-cyan/15 bg-[#010a05] p-2 font-mono text-[11px] text-cyan/80">
                          {st.thinking}
                        </pre>
                      )}
                      {st.output && (
                        <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap font-mono text-[11.5px] leading-relaxed text-ink/85">
                          {st.output}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {view === "tracker" && (
              <div className="flex flex-col gap-4">
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="display m-0 text-[18px] normal-case tracking-[.05em] text-ink">Application Tracker</h2>
                  {gmail?.enabled && (
                    <button className="chip h-7" disabled={syncingGmail} onClick={syncGmailNow}>
                      {syncingGmail ? "CHECKING GMAIL…" : "CHECK GMAIL CONFIRMATIONS"}
                    </button>
                  )}
                  <div className="ml-auto flex flex-wrap gap-1.5">
                    {[["all", "All"], ["pending_approval", "In Inbox"], ["approved", "Approved"], ["submitted", "Submitted"], ["confirmed", "Confirmed"]].map(([k, lbl]) => (
                      <button key={k} className={`chip h-7 ${appFilter === k ? "" : "mute"}`} onClick={() => setAppFilter(k)}>{lbl}</button>
                    ))}
                  </div>
                </div>

                {/* Browser + Gmail readiness strip */}
                <div className="flex flex-wrap items-center gap-3 border border-cyan/20 bg-cyan/[.02] px-3 py-2 text-[11.5px]">
                  <span className="copy text-ink/85">
                    Auto-fill browser: <b className="text-cyan">{browser?.preferred?.label ?? "Not detected (open-only)"}</b>
                  </span>
                  {!browser?.cdp_ready && (
                    <button className="chip h-6" disabled={installingBrowser} onClick={installFallbackBrowser}>
                      {installingBrowser ? "DOWNLOADING CHROMIUM…" : "INSTALL CHROMIUM FALLBACK"}
                    </button>
                  )}
                  <span className="copy text-ink/85 md:ml-auto">
                    Gmail watcher: <b className={gmail?.enabled ? "text-cyan" : "text-mute"}>{gmail?.enabled ? `Active (${gmail.matches} matched)` : "Connect Google Suite in Sources"}</b>
                  </span>
                </div>

                {filteredApps.length === 0 ? (
                  <div className="copy border border-cyan/20 p-5 text-center text-[13px] text-mute">
                    No applications in this view yet. Run the <b>2027 Internship Scout &amp; Applier</b> swarm to draft filled-out packets into your Inbox.
                  </div>
                ) : (
                  <div className="flex flex-col gap-2.5">
                    {filteredApps.map((app) => {
                      const isOpen = openAppId === app.id;
                      const emails = gmailMatches.filter((m) => m.app_id === app.id);
                      const canAutofill = (app.status === "approved" || app.status === "submitted") && /^https?:\/\//.test(app.url);
                      return (
                        <div key={app.id} className="border border-cyan/25 bg-void/50 p-3">
                          <div className="flex flex-wrap items-baseline gap-2">
                            <span className="display text-[15px] text-ink">{app.company} — {app.role}</span>
                            <span className="chip">{app.fit_score}/100 FIT</span>
                            <span className={`chip ${STATUS_TONE[app.status] ?? "mute"} ml-auto`}>{STATUS_LABEL[app.status] ?? app.status}</span>
                          </div>
                          <div className="copy mt-1 text-[12px] text-mute">
                            {app.location ? `${app.location} · ` : ""}{app.fit_reason}
                          </div>

                          {emails.length > 0 && (
                            <div className="mt-2 flex flex-col gap-1 border border-cyan/30 bg-cyan/[.05] px-2.5 py-1.5 text-[11.5px]">
                              {emails.slice(0, 2).map((em) => (
                                <div key={em.message_id} className="flex flex-wrap items-center gap-2">
                                  <span className="font-mono text-cyan">✉ {em.kind.toUpperCase()}</span>
                                  <span className="copy min-w-0 flex-1 truncate text-ink/90">{em.subject}</span>
                                  <a href={em.url} target="_blank" rel="noreferrer noopener" className="font-mono text-[11px] text-cyan hover:underline">OPEN IN GMAIL ↗</a>
                                </div>
                              ))}
                            </div>
                          )}

                          <div className="mt-2 flex flex-wrap items-center gap-1.5">
                            {canAutofill && (
                              <button className="chip h-7 font-semibold" style={SOLID} disabled={fillingId === app.id}
                                onClick={() => autofillApp(app)}
                                title="Opens your default browser visibly, fills matching fields & attaches resume, then pauses for your review & Submit">
                                {fillingId === app.id ? "OPENING BROWSER…" : "AUTO-FILL IN BROWSER"}
                              </button>
                            )}
                            <button className="chip mute h-7" onClick={() => setOpenAppId(isOpen ? null : app.id)}>
                              {isOpen ? "HIDE FILLED PACKET" : "INSPECT FILLED PACKET"}
                            </button>
                            <button className="chip mute h-7" onClick={() => copyFields(app)}>
                              {copiedId === app.id ? "✓ COPIED" : "COPY FIELDS"}
                            </button>
                            {/^https?:\/\//.test(app.url) && (
                              <a href={app.url} target="_blank" rel="noreferrer noopener" className="chip mute h-7">
                                OPEN LINK ↗
                              </a>
                            )}
                            {app.note_uid && onOpenNote && (
                              <button className="chip mute h-7" onClick={() => { onClose(); onOpenNote(app.note_uid!); }}>OPEN NOTE</button>
                            )}
                            {app.status === "approved" && (
                              <button className="chip h-7 ml-auto" onClick={() => setAppStatus(app.id, "submitted")}>MARK SUBMITTED</button>
                            )}
                            {app.status === "submitted" && (
                              <button className="chip h-7 ml-auto" style={SOLID} onClick={() => setAppStatus(app.id, "confirmed")}>MARK CONFIRMED ✓</button>
                            )}
                          </div>

                          {isOpen && (
                            <div className="mt-2.5 flex flex-col gap-2 border-t border-cyan/15 pt-2">
                              <div className="grid gap-1 sm:grid-cols-2">
                                {Object.entries(app.fields || {}).map(([k, v]) => (
                                  <div key={k} className="copy text-[12px]"><span className="text-mute">{k}:</span> <span className="text-ink/90">{v}</span></div>
                                ))}
                              </div>
                              {app.cover_letter && (
                                <pre className="m-0 max-h-52 overflow-auto whitespace-pre-wrap border border-cyan/15 bg-void/70 p-2 font-sans text-[12px] leading-relaxed text-ink/85">
                                  {app.cover_letter}
                                </pre>
                              )}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {view === "profile" && (
              <div className="flex max-w-[780px] flex-col gap-4">
                <div>
                  <h2 className="display m-0 text-[18px] normal-case tracking-[.05em] text-ink">Candidate Profile &amp; Browser Auto-Fill</h2>
                  <p className="copy mt-1 text-[12.5px] text-mute">
                    Stored only on this computer. Used by your Internship Scout swarm and visible default-browser auto-fill (including automatic resume PDF attachment).
                  </p>
                </div>

                <div className="grid gap-3 border border-cyan/20 bg-void/40 p-3.5 sm:grid-cols-2">
                  {[
                    ["full_name", "Full Name", "Alex Rivera"],
                    ["email", "Email", "you@university.edu"],
                    ["phone", "Phone", "(555) 123-4567"],
                    ["university", "University", "University name"],
                    ["major", "Major / Degree", "B.S. Finance"],
                    ["gpa", "GPA", "3.85"],
                    ["graduation_year", "Expected Graduation", "May 2028"],
                    ["location", "City / State", "New York, NY"],
                    ["linkedin", "LinkedIn URL", "https://linkedin.com/in/..."],
                    ["portfolio", "Portfolio / GitHub", "https://..."],
                    ["work_authorization", "Work Authorization", "Authorized to work in the US"],
                    ["resume_path", "Local Resume PDF Path (auto-attached)", "/Users/you/Documents/Resume.pdf"],
                  ].map(([key, label, placeholder]) => (
                    <label key={key} className="flex flex-col gap-1">
                      <span className="display text-[10.5px] tracking-[.14em] text-mute">{label}</span>
                      <input
                        value={profile[key] ?? ""}
                        onChange={(e) => { setProfile({ ...profile, [key]: e.target.value }); setProfileDirty(true); }}
                        placeholder={placeholder}
                        className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none placeholder:text-mute/60 focus:border-cyan"
                      />
                    </label>
                  ))}
                </div>

                <div className="flex flex-wrap items-center gap-3">
                  <button className="chip h-9 px-5 font-semibold" style={SOLID} disabled={savingProfile} onClick={saveProfile}>
                    {savingProfile ? "SAVING…" : "SAVE PROFILE LOCALLY"}
                  </button>
                  <span className="copy text-[12px] text-mute">Never leaves your machine until you review &amp; submit an application.</span>
                </div>

                {/* Browser Auto-Fill status card */}
                <div className="flex flex-col gap-2 border border-cyan/20 bg-cyan/[.02] p-3.5">
                  <div className="display text-[12px] tracking-[.12em] text-cyan">VISIBLE BROWSER AUTO-FILL ENGINE</div>
                  <p className="copy m-0 text-[12.5px] text-ink/80">
                    Sage OS uses your <b>default browser</b> first ({browser?.preferred?.label ?? "no Chromium-based browser detected yet"}), with standalone Chromium as an optional fallback. It always runs visibly and stops before Submit so you handle any sign-in or verification yourself.
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="chip">{browser?.cdp_ready ? `READY · ${browser.preferred?.label}` : "FALLBACK RECOMMENDED"}</span>
                    {!browser?.fallback_installed && (
                      <button className="chip mute h-7" disabled={installingBrowser} onClick={installFallbackBrowser}>
                        {installingBrowser ? "DOWNLOADING CHROMIUM…" : "INSTALL CHROMIUM FALLBACK"}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            {view === "create" && (
              <div className="flex max-w-[780px] flex-col gap-4" data-testid="swarm-create-studio">
                <div className="flex flex-col gap-2 sm:flex-row sm:items-start">
                  <div className="min-w-0 flex-1">
                    <h2 className="display m-0 text-[18px] normal-case tracking-[.05em] text-ink">Create a Personal Agent or Workflow</h2>
                    <p className="copy mt-1 text-[12.5px] text-mute">
                      Describe any repeatable job in plain English and let your model design the agents, tools, and schedule — or edit every step manually. Outputs always land in your Inbox for approval.
                    </p>
                  </div>
                  <div className="flex shrink-0 gap-1.5">
                    <button type="button" className={`chip h-7 ${createMode === "ai" ? "" : "mute"}`} style={createMode === "ai" ? SOLID : undefined} onClick={() => setCreateMode("ai")}>
                      ✦ DESIGN WITH AI
                    </button>
                    <button type="button" className={`chip h-7 ${createMode === "manual" ? "" : "mute"}`} onClick={() => setCreateMode("manual")}>
                      MANUAL EDITOR
                    </button>
                  </div>
                </div>

                {createMode === "ai" && (
                  <div className="flex flex-col gap-3 border border-cyan/30 bg-cyan/[.03] p-3.5" data-testid="ai-workflow-designer">
                    <label className="flex flex-col gap-1">
                      <span className="display text-[11px] tracking-[.14em] text-cyan">1 · WHAT SHOULD THIS AGENT OR SWARM DO?</span>
                      <textarea value={designPrompt} onChange={(e) => setDesignPrompt(e.target.value)} rows={3}
                        placeholder="e.g. Every Monday morning, read my Finance lecture notes and uploaded 10-K PDFs to build a cited weekly sector briefing note in my Inbox."
                        className="copy border border-cyan/35 bg-void/90 px-2.5 py-2 text-[13px] text-ink outline-none placeholder:text-mute/70 focus:border-cyan" />
                    </label>
                    <div className="flex flex-wrap items-center gap-2">
                      <select value={pickedKey} onChange={(e) => { setPickedKey(e.target.value); setErr(null); }}
                        aria-label="Model for workflow designer"
                        className="copy min-w-[240px] flex-1 border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none focus:border-cyan">
                        {!pickedKey && <option value="">— Pick a local or cloud model —</option>}
                        {ais.filter((a) => a.kind === "local").map((a) => (
                          <option key={`${a.provider}|${a.model}`} value={`${a.provider}|${a.model}`}>
                            {a.name ?? shortModel(a.model ?? "")} {a.loaded ? "(running · local)" : "(on disk · local)"}
                          </option>
                        ))}
                        {ais.filter((a) => a.kind === "cloud").map((a) => (
                          <option key={`${a.provider}|${a.model}`} value={`${a.provider}|${a.model}`}>
                            {a.label} (cloud)
                          </option>
                        ))}
                      </select>
                      <button type="button" className="chip h-8 px-4 font-semibold" style={SOLID} disabled={designing || !designPrompt.trim() || !pickedAi} onClick={() => runDesign(false)}>
                        {designing ? "DESIGNING…" : "DESIGN WORKFLOW →"}
                      </button>
                    </div>

                    {designSummary && (
                      <div className="copy border-l-2 border-cyan bg-void/60 px-2.5 py-1.5 text-[12.5px] text-ink/90">
                        {designSummary}
                      </div>
                    )}

                    {designQuestions.length > 0 && (
                      <div className="flex flex-col gap-2 border border-amber/35 bg-amber/[.05] p-3">
                        <div className="display text-[11px] tracking-[.14em] text-amber">QUICK CLARIFYING QUESTIONS</div>
                        <ul className="copy m-0 list-disc pl-4 text-[12.5px] text-ink/90">
                          {designQuestions.map((q, i) => <li key={i}>{q}</li>)}
                        </ul>
                        <div className="flex gap-2">
                          <input value={designReply} onChange={(e) => setDesignReply(e.target.value)}
                            onKeyDown={(e) => { if (e.key === "Enter" && designReply.trim()) runDesign(true); }}
                            placeholder="Your answer (e.g. Focus on semiconductor 10-Ks, weekly on Mondays)…"
                            className="copy flex-1 border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[12.5px] text-ink outline-none focus:border-cyan" />
                          <button type="button" className="chip h-8 px-3 font-semibold" style={SOLID} disabled={designing || !designReply.trim()} onClick={() => runDesign(true)}>
                            {designing ? "REFINING…" : "BUILD PLAN →"}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Editable Workflow Blueprint (auto-filled by AI Designer or edited manually) */}
                <div className="flex flex-col gap-3 border border-cyan/20 bg-void/40 p-3.5">
                  <div className="grid gap-3 sm:grid-cols-2">
                    <label className="flex flex-col gap-1">
                      <span className="display text-[11px] tracking-[.14em] text-mute">WORKFLOW NAME</span>
                      <input value={newName} onChange={(e) => setNewName(e.target.value)} placeholder="e.g. Weekly Equity Pitch Swarm"
                        className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                    </label>
                    <label className="flex flex-col gap-1">
                      <span className="display text-[11px] tracking-[.14em] text-mute">OUTPUT BOOKSHELF FOLDER</span>
                      <input value={newFolder} onChange={(e) => setNewFolder(e.target.value)} placeholder="Workflows"
                        className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                    </label>
                  </div>

                  <label className="flex flex-col gap-1">
                    <span className="display text-[11px] tracking-[.14em] text-mute">DESCRIPTION</span>
                    <input value={newDesc} onChange={(e) => setNewDesc(e.target.value)} placeholder="What problem does this agent or swarm solve?"
                      className="copy border border-cyan/30 bg-void/90 px-2.5 py-1.5 text-[13px] text-ink outline-none focus:border-cyan" />
                  </label>

                  {/* Safe Read-Only Tool Permissions */}
                  <div className="flex flex-col gap-1.5">
                    <span className="display text-[11px] tracking-[.14em] text-cyan/85">ALLOWED READ-ONLY TOOLS</span>
                    <div className="flex flex-wrap gap-1.5">
                      {[
                        ["bookshelf", "Bookshelf Notes"],
                        ["files", "Uploaded & Drive Files"],
                        ["web", "Public Web Read (HTTPS)"],
                        ["gmail", gmail?.enabled ? "Gmail Read-Only" : "Gmail (connect in Sources)"],
                      ].map(([tid, label]) => {
                        const on = newTools.includes(tid);
                        const disabled = tid === "gmail" && !gmail?.enabled;
                        return (
                          <button key={tid} type="button" disabled={disabled} onClick={() => toggleNewTool(tid)}
                            className={`chip h-7 ${on ? "" : "mute"}`}>
                            {on ? "✓ " : "+ "}{label}
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Optional Local Recurring Schedule */}
                  <div className="flex flex-wrap items-center gap-2 border-t border-cyan/15 pt-2.5">
                    <span className="display text-[11px] tracking-[.14em] text-mute">SCHEDULE:</span>
                    {(["manual", "daily", "weekly"] as const).map((sc) => (
                      <button key={sc} type="button" onClick={() => setNewSchedule(sc)}
                        className={`chip h-7 ${newSchedule === sc ? "" : "mute"}`}>
                        {sc.toUpperCase()}
                      </button>
                    ))}
                    {newSchedule !== "manual" && (
                      <label className="ml-2 flex items-center gap-1.5 text-[12px] text-mute">
                        <span>at</span>
                        <input type="number" min={0} max={23} value={newHour} onChange={(e) => setNewHour(Math.max(0, Math.min(23, Number(e.target.value) || 0)))}
                          className="w-14 border border-cyan/30 bg-void/90 px-1.5 py-0.5 font-mono text-[12px] text-ink outline-none" />
                        <span>:00 local</span>
                      </label>
                    )}
                  </div>
                </div>

                <div className="flex flex-col gap-2.5">
                  <div className="flex items-center">
                    <span className="display text-[11px] tracking-[.14em] text-cyan">AGENTS ({newAgents.length})</span>
                    {newAgents.length < 6 && (
                      <button type="button" className="chip mute ml-auto h-6" onClick={() => setNewAgents([...newAgents, { name: `Specialist ${newAgents.length + 1}`, role: "", prompt: "" }])}>
                        + ADD AGENT
                      </button>
                    )}
                  </div>
                  {newAgents.map((ag, idx) => (
                    <div key={idx} className="flex flex-col gap-2 border border-cyan/25 bg-void/40 p-3">
                      <div className="flex items-center gap-2">
                        <input value={ag.name} onChange={(e) => setNewAgents(newAgents.map((x, j) => j === idx ? { ...x, name: e.target.value } : x))}
                          placeholder="Agent name" className="copy flex-1 border border-cyan/25 bg-void/90 px-2 py-1 text-[12.5px] text-ink outline-none" />
                        {newAgents.length > 1 && (
                          <button type="button" className="chip red h-6" onClick={() => setNewAgents(newAgents.filter((_, j) => j !== idx))}>REMOVE</button>
                        )}
                      </div>
                      <input value={ag.role} onChange={(e) => setNewAgents(newAgents.map((x, j) => j === idx ? { ...x, role: e.target.value } : x))}
                        placeholder="Short role summary" className="copy border border-cyan/20 bg-void/90 px-2 py-1 text-[12px] text-ink outline-none" />
                      <textarea value={ag.prompt} onChange={(e) => setNewAgents(newAgents.map((x, j) => j === idx ? { ...x, prompt: e.target.value } : x))}
                        rows={2} placeholder="Detailed instructions for this agent…"
                        className="copy border border-cyan/20 bg-void/90 px-2 py-1 text-[12px] text-ink outline-none" />
                    </div>
                  ))}
                </div>

                <div className="flex flex-wrap gap-2">
                  <button type="button" className="chip h-8 px-4 font-semibold" style={SOLID} disabled={creatingSwarm || !newName.trim()} onClick={() => saveNewSwarm(true)}>
                    {creatingSwarm ? "SAVING…" : pickedAi ? "SAVE & RUN NOW →" : "SAVE WORKFLOW"}
                  </button>
                  <button type="button" className="chip h-8 px-3" disabled={creatingSwarm || !newName.trim()} onClick={() => saveNewSwarm(false)}>
                    SAVE ONLY
                  </button>
                  <button type="button" className="chip mute h-8" onClick={() => setView("swarm")}>CANCEL</button>
                </div>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>,
    document.body,
  );
}
