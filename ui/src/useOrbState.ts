import { useEffect, useRef, useState } from "react";
import { onChat } from "./api";
import { toolActionLabel } from "./components/AgentTerminal";
import type { OrbState } from "./components/Orb";

export type OrbAction = { id: string; tool: string; label: string; done: boolean; error?: boolean };

/**
 * Drives an orb from live chat frames for panes whose key starts with `prefix`.
 * `busy`/`waiting`/`error` come from the session status the hub publishes.
 */
export function useOrbState(prefix: string | null, s: { busy: boolean; waiting?: boolean; error?: boolean }) {
  const [pulse, setPulse] = useState(0);
  const [tool, setTool] = useState(0);
  const [streaming, setStreaming] = useState(false);
  const [thinking, setThinking] = useState(false);
  const [activeTool, setActiveTool] = useState<{ name: string; label: string } | null>(null);
  const [recentActions, setRecentActions] = useState<OrbAction[]>([]);
  const lastDelta = useRef(0);
  const lastThink = useRef(0);

  useEffect(() => {
    setActiveTool(null);
    setRecentActions([]);
    setStreaming(false);
    setThinking(false);
  }, [prefix]);

  useEffect(() => {
    if (!prefix) return;
    return onChat((f) => {
      if (!f.pane.startsWith(prefix)) return;
      if (f.op === "delta") {
        lastDelta.current = performance.now();
        setPulse((p) => p + 1);
        setStreaming(true);
        setThinking(false);
      } else if (f.op === "thinking_delta") {
        lastThink.current = performance.now();
        setPulse((p) => p + 1);
        setThinking(true);
      } else if (f.op === "item" && f.item?.kind === "tool_use") {
        const d = f.item.data ?? {};
        const name = String(d.tool ?? "tool");
        const label = toolActionLabel(name, d.input);
        const id = String(d.id ?? f.item.id ?? `${Date.now()}`);
        setTool((t) => t + 1);
        setThinking(false);
        setActiveTool({ name, label });
        setRecentActions((prev) => [{ id, tool: name, label, done: false }, ...prev.filter((x) => x.id !== id)].slice(0, 4));
      } else if (f.op === "item" && f.item?.kind === "tool_result") {
        const d = f.item.data ?? {};
        const id = String(d.id ?? "");
        setActiveTool(null);
        setRecentActions((prev) => prev.map((a) => (a.id === id ? { ...a, done: true, error: !!d.error } : a)));
      } else if (f.op === "item" && f.item?.data?.turn_end) {
        setActiveTool(null);
        setStreaming(false);
        setThinking(false);
      } else if (f.op === "tool" && f.event === "tool.started") {
        setTool((t) => t + 1);
      }
    });
  }, [prefix]);

  useEffect(() => {  // streaming/thinking decays when chunks pause
    if (!streaming && !thinking) return;
    const id = setInterval(() => {
      const now = performance.now();
      if (streaming && now - lastDelta.current > 1200) setStreaming(false);
      if (thinking && now - lastThink.current > 1500) setThinking(false);
    }, 300);
    return () => clearInterval(id);
  }, [streaming, thinking]);

  const busy = s.busy || streaming || thinking || !!activeTool;
  const state: OrbState = s.waiting ? "waiting" : s.error ? "error" : busy ? (streaming ? "streaming" : "thinking") : "idle";
  return { state, pulse, tool, thinking, activeTool, recentActions };
}

/** ?demo in the URL shows buttons that force each orb state (no Claude usage needed). */
export const DEMO = new URLSearchParams(location.search).has("demo");
