import { useState } from "react";
import { desktop } from "../api/client";
export function useMemoryScope(dealId, session) {
  const [, refresh] = useState(0);
  const key = "memory:" + dealId;
  const enabled = desktop && Boolean(session?.context);
  const scope = enabled && sessionStorage.getItem(key) !== "project" ? "compatible" : "project";
  return { scope, context: session?.context, setScope(value) {
    sessionStorage.setItem(key, value);
    refresh((n) => n + 1);
  } };
}
export function MemoryScope({ memory, disabled }) {
  if (!desktop) return null;
  return <div className="mb-3 flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-2 text-sm"><label className="flex items-center gap-2 font-medium">
        Save changes for
        <select
    className="field"
    value={memory.scope}
    disabled={disabled || !memory.context}
    onChange={(event) => memory.setScope(event.target.value)}
  ><option value="project">This deal only</option><option value="compatible">This deal and matching layouts</option></select></label><span className="flex-1 text-xs leading-5 text-slate-600" title={memory.context || ""}>{memory.scope === "compatible" ? "Other deals must match the statement layout and account. Conflicts need review." : memory.context ? "These decisions stay with this property." : "This statement lacks a reliable layout match. Changes stay with this deal."}</span></div>;
}
export function MemorySource({ item }) {
  if (!desktop || !item.memory_origin) return null;
  return <span className="mt-1 block text-xs text-slate-600">{item.memory_origin === "project" ? "This deal" : "Matching layout · " + (item.memory_project_name || "Another deal")}</span>;
}
