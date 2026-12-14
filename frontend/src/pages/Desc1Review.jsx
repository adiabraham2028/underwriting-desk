import { useState, useMemo, useEffect } from "react";
import { useParams, useNavigate } from "react-router-dom";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { rentRollDesc1Api } from "../api/rentRollDesc1";
import { ArrowLeft, AlertCircle, Sparkles, CheckCircle2, RefreshCw, Bot, BookOpenCheck } from "lucide-react";
import client, { desktop, errorMessage } from "../api/client";
import toast from "react-hot-toast";
const BASE_OPTIONS = [
  "Studio",
  "Studio Loft",
  "1 BR / 1 BA",
  "2 BR / 1 BA",
  "2 BR / 2 BA",
  "3 BR / 1 BA",
  "3 BR / 2 BA",
  "3 BR / 3 BA"
];
const SEPARATOR = " - ";
function splitStoredValue(value) {
  if (!value) return { base: "", qualifier: "" };
  const idx = value.indexOf(SEPARATOR);
  if (idx === -1) return { base: value, qualifier: "" };
  return { base: value.slice(0, idx), qualifier: value.slice(idx + SEPARATOR.length) };
}
function composeValue(base, qualifier) {
  if (!base) return "";
  const q = (qualifier || "").trim();
  return q ? `${base}${SEPARATOR}${q}` : base;
}
function fmtNum(n, digits = 0) {
  if (n == null) return "-";
  return new Intl.NumberFormat("en-US", { maximumFractionDigits: digits }).format(n);
}
function fmtCurrency(n) {
  if (n == null) return "-";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 }).format(n);
}
function UnitTypeRow({ row, carried, stale, draft, onChangeBase, onChangeQualifier, onAcceptSuggestion }) {
  const stored = composeValue(draft.base, draft.qualifier);
  const isMapped = !!stored;
  const saved = desktop && row.suggestion_source === "saved";
  const hasSuggestion = !!row.suggestion && draft.base === "" && draft.qualifier === "";
  return <tr className={`border-b border-gray-100 ${isMapped ? "" : "bg-red-50/40"}`}><td className="px-4 py-3 text-sm font-mono text-gray-900">{row.unit_type}{desktop && carried && !stale && row.desc1 === stored && <small className="mt-1 block font-sans font-medium text-teal-800">Carried forward</small>}{desktop && stale && !isMapped && <small className="mt-1 block font-sans font-medium text-amber-800">Check again</small>}</td><td className="px-4 py-3 text-sm text-gray-700 text-right">{fmtNum(row.unit_count)}</td><td className="px-4 py-3 text-sm text-gray-700 text-right">{fmtNum(row.avg_sf)}</td><td className="px-4 py-3 text-sm text-gray-700 text-right">{fmtCurrency(row.avg_market_rent)}</td><td className="px-4 py-3 text-xs text-gray-500">{desktop && row.sample_units?.length > 3 ? <details className="max-w-40"><summary className="cursor-pointer">{row.sample_units.slice(0, 3).join(", ")} +{row.sample_units.length - 3}</summary><span className="mt-1 block max-h-28 overflow-y-auto">{row.sample_units.slice(3).join(", ")}</span></details> : (row.sample_units || []).join(", ") || "-"}</td><td className="px-4 py-3"><select
    aria-label={`Base for ${row.unit_type}`}
    value={draft.base}
    onChange={(e) => onChangeBase(row.unit_type, e.target.value)}
    className="text-sm border border-gray-300 rounded px-2 py-1 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white"
  ><option value="">-- select --</option>{BASE_OPTIONS.map((opt) => <option key={opt} value={opt}>{opt}</option>)}</select></td><td className="px-4 py-3"><input
    type="text"
    aria-label={`Qualifier for ${row.unit_type}`}
    value={draft.qualifier}
    onChange={(e) => onChangeQualifier(row.unit_type, e.target.value)}
    placeholder="optional qualifier"
    className="text-sm border border-gray-300 rounded px-2 py-1 w-32 focus:outline-none focus:ring-1 focus:ring-blue-500"
  /></td><td className="px-4 py-3">{isMapped ? <span className="px-2 py-0.5 rounded text-xs font-medium bg-green-100 text-green-700">{stored}</span> : <span className="px-2 py-0.5 rounded text-xs font-medium bg-red-100 text-red-700">
            Unmapped
          </span>}</td><td className="px-4 py-3">{hasSuggestion && <button
    onClick={() => onAcceptSuggestion(row.unit_type, row.suggestion)}
    title={saved ? "A prior deal has this plan code and square footage. Click to add to the draft." : "Suggestion — click to accept. Never applied automatically."}
    className={`flex items-center gap-1 px-2 py-1 rounded text-xs font-medium border hover:opacity-80 ${saved ? "bg-emerald-50 text-emerald-900 border-emerald-300" : row.suggestion_source === "ai" ? "bg-purple-50 text-purple-700 border-purple-200" : "bg-blue-50 text-blue-700 border-blue-200"}`}
  >{saved ? <BookOpenCheck className="h-3.5 w-3.5 shrink-0" /> : row.suggestion_source === "ai" ? <Bot className="h-3 w-3" /> : <Sparkles className="h-3 w-3" />}{saved ? "Saved · " : row.suggestion_source === "ai" ? "AI: " : "Heuristic: "}{row.suggestion}</button>}</td></tr>;
}
export default function Desc1Review() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState({});
  const [initialized, setInitialized] = useState(false);
  const [share, setShare] = useState(false);
  const [revision, setRevision] = useState(null);
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ["desc1-mapping", id],
    queryFn: () => rentRollDesc1Api.getMapping(id).then((r) => r.data),
    retry: false,
    ...desktop && { staleTime: 0, refetchOnWindowFocus: false }
  });
  const unitTypes = useMemo(() => {
    const rows = data?.unit_types || [];
    return desktop ? rows.filter((r) => r.unit_type) : rows;
  }, [data]);
  const missingCode = desktop && data?.unit_types?.some((r) => !r.unit_type);
  const savedChoices = desktop && !isFetching ? unitTypes.filter(
    (row) => row.suggestion_source === "saved" && row.suggestion && !row.desc1 && !draft[row.unit_type]?.base && !draft[row.unit_type]?.qualifier
  ) : [];
  function fillSavedChoices() {
    setDraft((prev) => {
      const next = { ...prev };
      for (const row of savedChoices) {
        if (!next[row.unit_type]?.base && !next[row.unit_type]?.qualifier) {
          next[row.unit_type] = splitStoredValue(row.suggestion);
        }
      }
      return next;
    });
  }
  useEffect(() => {
    if (!initialized && (!desktop || !isFetching) && unitTypes.length > 0) {
      const next = {};
      for (const row of unitTypes) {
        next[row.unit_type] = splitStoredValue(row.desc1);
      }
      setDraft(next);
      setShare(data.can_share && data.scope === "compatible");
      setRevision(data.review_revision);
      setInitialized(true);
    }
  }, [data, isFetching]);
  const mutation = useMutation({
    mutationFn: (mapping) => desktop ? client.put(`/deals/${id}/rent-roll/desc1-mapping`, {
      mapping,
      review_revision: revision,
      scope: share ? "compatible" : "project"
    }) : rentRollDesc1Api.saveMapping(id, mapping),
    onSuccess: (res) => {
      toast.success(desktop ? "Floor plan labels saved" : "Desc1 mapping saved");
      setShare(res.data.can_share && res.data.scope === "compatible");
      setRevision(res.data.review_revision);
      queryClient.setQueryData(["desc1-mapping", id], res.data);
      const next = {};
      for (const row of res.data.unit_types || []) {
        next[row.unit_type] = splitStoredValue(row.desc1);
      }
      setDraft(next);
    },
    onError: (err) => {
      toast.error(errorMessage(err, "Failed to save floor plans"));
    }
  });
  const handleChangeBase = (code, base) => {
    setDraft((prev) => ({ ...prev, [code]: { base, qualifier: prev[code]?.qualifier || "" } }));
  };
  const handleChangeQualifier = (code, qualifier) => {
    setDraft((prev) => ({ ...prev, [code]: { base: prev[code]?.base || "", qualifier } }));
  };
  const handleAcceptSuggestion = (code, suggestion) => {
    setDraft((prev) => ({ ...prev, [code]: splitStoredValue(suggestion) }));
  };
  const refreshMutation = useMutation({
    mutationFn: () => rentRollDesc1Api.refreshAiSuggestions(id),
    onSuccess: (res) => {
      const data2 = res.data;
      queryClient.setQueryData(["desc1-mapping", id], data2);
      const total = data2.unit_types?.length ?? 0;
      const unplaced = data2.ai_unplaced_codes ?? [];
      const placedCount = Math.max(total - unplaced.length, 0);
      if (data2.ai_status === "failed") {
        const message = data2.ai_error?.message || "The AI suggestion call failed.";
        const codesNote = unplaced.length > 0 ? ` Still unplaced: ${unplaced.join(", ")}.` : "";
        toast(`AI suggestions could not be refreshed: ${message}${codesNote}`, {
          icon: "⚠️",
          duration: 8e3,
          style: { background: "#fef3c7", color: "#92400e", border: "1px solid #f59e0b" }
        });
      } else if (data2.ai_status === "not_needed") {
        toast("Every code is already placed by the offline heuristic — no AI call was made.", {
          icon: "ℹ️"
        });
      } else if (data2.ai_status === "ok") {
        toast.success(`AI suggestions refreshed — ${placedCount} of ${total} codes labelled`);
      } else {
        toast("AI suggestion refresh finished with an unknown status.", { icon: "⚠️" });
      }
    },
    onError: (err) => {
      toast.error(errorMessage(err, "Failed to refresh AI suggestions"));
    }
  });
  const handleSave = () => {
    const mapping = desktop ? { ...data.mapping } : {};
    for (const row of unitTypes) {
      const stored = composeValue(draft[row.unit_type]?.base, draft[row.unit_type]?.qualifier);
      if (stored) mapping[row.unit_type] = stored;
      else if (desktop) delete mapping[row.unit_type];
    }
    mutation.mutate(mapping);
  };
  const dirty = initialized && (desktop && Boolean(share) !== Boolean(data?.can_share && data?.scope === "compatible") || unitTypes.some(
    (row) => composeValue(draft[row.unit_type]?.base, draft[row.unit_type]?.qualifier) !== (row.desc1 || "")
  ));
  useEffect(() => {
    if (!dirty) return;
    const warn = (event) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  const unmappedCount = useMemo(() => {
    return unitTypes.filter((row) => !composeValue(draft[row.unit_type]?.base, draft[row.unit_type]?.qualifier)).length;
  }, [unitTypes, draft]);
  if (isLoading || desktop && isFetching && !initialized) {
    return <div className="flex items-center justify-center h-64"><div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" /></div>;
  }
  if (error || !data) {
    return <div className="max-w-5xl mx-auto px-4 py-8"><div className="flex items-center gap-3 mb-4"><button onClick={() => navigate(`/deals/${id}`)} className="p-1.5 hover:bg-gray-100 rounded-md"><ArrowLeft className="h-5 w-5 text-gray-600" /></button><h1 className="text-xl font-bold text-gray-900">Floor Plan (Desc1) Mapping</h1></div><div className="bg-yellow-50 border border-yellow-200 rounded-lg p-6 text-center"><AlertCircle className="h-8 w-8 text-yellow-500 mx-auto mb-2" /><p className="text-yellow-800 font-medium">{errorMessage(error, "Could not load the floor plan mapping for this deal.")}</p></div></div>;
  }
  return <div className="max-w-7xl mx-auto px-4 py-6"><div className="flex flex-wrap items-center gap-3 mb-6"><button onClick={() => navigate(`/deals/${id}`)} className="p-1.5 hover:bg-gray-100 rounded-md"><ArrowLeft className="h-5 w-5 text-gray-600" /></button><div className="min-w-72 flex-1"><h1 className="text-2xl font-bold text-gray-900">Floor Plan (Desc1) Mapping</h1><p className="text-sm text-gray-500">
            Match each unit code to a floor plan. Add a qualifier to distinguish rent restrictions. Choose a suggestion to accept it, then save your changes.
          </p><p className="text-xs text-gray-400 mt-1 flex flex-wrap items-center gap-3"><span className="flex items-center gap-1"><Sparkles className="h-3 w-3 text-blue-500" /> From unit code
            </span><span className="flex items-center gap-1"><Bot className="h-3 w-3 text-purple-500" /> {desktop ? "Local suggestion" : "AI suggestion (Claude, cached per deal)"}</span></p></div><div className="flex flex-wrap items-center gap-3">{dirty && <span className="text-sm font-medium text-amber-800">Unsaved changes</span>}{missingCode ? <span className="text-sm text-amber-800">Missing plan codes</span> : unmappedCount > 0 ? <span className="text-sm text-red-600 font-medium">{unmappedCount} unmapped</span> : <span className="flex items-center gap-1 text-sm text-green-600 font-medium"><CheckCircle2 className="h-4 w-4" /> All mapped
            </span>}<button
    onClick={() => refreshMutation.mutate()}
    disabled={!initialized || !unitTypes.length || mutation.isPending || refreshMutation.isPending}
    title="Refresh suggestions for codes that need review"
    className="flex items-center gap-1.5 px-3 py-2 text-sm border border-purple-200 text-purple-700 bg-purple-50 rounded-md hover:bg-purple-100 disabled:opacity-50"
  ><RefreshCw className={`h-3.5 w-3.5 ${refreshMutation.isPending ? "animate-spin" : ""}`} />{refreshMutation.isPending ? "Asking AI..." : "Refresh AI suggestions"}</button><button
    onClick={handleSave}
    disabled={!initialized || !unitTypes.length || mutation.isPending || refreshMutation.isPending}
    className="px-4 py-2 text-sm bg-blue-600 text-white rounded-md hover:bg-blue-700 disabled:opacity-50"
  >{mutation.isPending ? "Saving..." : "Save mapping"}</button></div></div>{desktop && unitTypes.length > 0 && <div className="mb-3 flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm"><label className="flex items-center gap-2 font-medium"><input
    type="checkbox"
    className="accent-teal-800"
    disabled={!data.can_share || mutation.isPending}
    checked={Boolean(share)}
    onChange={(e) => setShare(e.target.checked)}
  />
            Offer these labels to matching deals
          </label><span className="min-w-56 flex-1 text-xs leading-5 text-slate-600">{data.can_share ? "When saved, only matching layouts, plan codes and square footage qualify. Other deals must accept each suggestion or use all." : "Without a reliable layout and consistent square footage, labels stay with this deal."}</span></div>}{desktop && (missingCode || data.carried_codes?.length > 0 || data.review_codes?.length > 0) && <div className="mb-4 space-y-1 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">{data.carried_codes?.length > 0 && <p>Labels marked <strong>Carried forward</strong> came from this deal’s previous rent rolls with the same layout, plan code and square footage.</p>}{data.review_codes?.length > 0 && <p className="text-amber-900">Rows marked <strong>Check again</strong> have changed or incomplete plan details. Select a label before exporting.</p>}{missingCode && <p className="text-amber-900">Some units have no plan code. Include a Floor Plan column in the source to map those units.</p>}</div>}{savedChoices.length > 0 && <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-950"><BookOpenCheck size={19} aria-hidden /><p className="min-w-64 flex-1">{savedChoices.length === 1 ? "One saved choice matches" : `${savedChoices.length} saved choices match`} the same plan code and square footage in other deals.
            Check any rent restrictions. These choices stay in draft until you save.
          </p><button className="secondary" onClick={fillSavedChoices} disabled={!initialized || mutation.isPending || refreshMutation.isPending}>{savedChoices.length === 1 ? "Use saved choice" : `Use all ${savedChoices.length} saved choices`}</button></div>}<div className="bg-white rounded-xl border border-gray-200 overflow-x-auto"><fieldset disabled={mutation.isPending}><table className="w-full text-sm"><thead><tr className="bg-gray-50 border-b border-gray-200"><th className="text-left px-4 py-3 font-medium text-gray-700">Code</th><th className="text-right px-4 py-3 font-medium text-gray-700">Units</th><th className="text-right px-4 py-3 font-medium text-gray-700">Avg SF</th><th className="text-right px-4 py-3 font-medium text-gray-700">Avg Market Rent</th><th className="text-left px-4 py-3 font-medium text-gray-700">Sample Units</th><th className="text-left px-4 py-3 font-medium text-gray-700">Base</th><th className="text-left px-4 py-3 font-medium text-gray-700">Qualifier</th><th className="text-left px-4 py-3 font-medium text-gray-700">Stored Value</th><th className="text-left px-4 py-3 font-medium text-gray-700">Suggestion</th></tr></thead><tbody>{unitTypes.map((row) => <UnitTypeRow
    key={row.unit_type}
    row={row}
    carried={data.carried_codes?.includes(row.unit_type)}
    stale={data.review_codes?.includes(row.unit_type)}
    draft={draft[row.unit_type] || { base: "", qualifier: "" }}
    onChangeBase={handleChangeBase}
    onChangeQualifier={handleChangeQualifier}
    onAcceptSuggestion={handleAcceptSuggestion}
  />)}{unitTypes.length === 0 && <tr><td colSpan={9} className="px-4 py-8 text-center text-gray-400">
                  No unit types found. Upload and process a rent roll first.
                </td></tr>}</tbody></table></fieldset></div></div>;
}
