import { useState, useEffect } from "react";
import { Link, useParams, useNavigate } from "react-router-dom";
import { useQuery, useMutation, useIsMutating, useQueryClient } from "@tanstack/react-query";
import { classificationApi } from "../api/classification";
import { ArrowLeft, ChevronDown, ChevronRight, CheckCircle2, AlertCircle, PanelTop } from "lucide-react";
import { desktop, errorMessage } from "../api/client";
import { useMemoryScope, MemoryScope, MemorySource } from "../components/MemoryScope";
import { invalidateDeal, useCategoryEdit } from "../api/review";
import { dealsApi } from "../api/deals";
import toast from "react-hot-toast";
const THE_21_CATEGORIES = [
  "MarketRent",
  "LTL",
  "Vacancy",
  "Concessions",
  "BadDebt",
  "RUBSInc",
  "RetailInc",
  "OtherInc",
  "Payroll",
  "MgmtFee",
  "Landscaping",
  "Repairs",
  "Turnover",
  "Utilities",
  "SecurityLife",
  "Advert",
  "Admin",
  "Insurance",
  "PropTax",
  "MiscExp",
  "CapEx"
];
function fmt(n) {
  if (n == null) return "-";
  return new Intl.NumberFormat("en-US", { style: "currency", currency: "USD", maximumFractionDigits: desktop ? 2 : 0 }).format(n);
}
function MatchTypePill({ type }) {
  const styles = {
    exact_known: "bg-slate-100 text-slate-700",
    ai_high: "bg-blue-50 text-blue-800",
    ai_low: "bg-amber-50 text-amber-900",
    learned: "bg-teal-50 text-teal-900",
    accepted: "bg-slate-100 text-slate-700",
    blank: "bg-red-50 text-red-800",
    human_override: "bg-emerald-50 text-emerald-800"
  };
  const labels = {
    exact_known: "Known match",
    learned: "Saved category",
    accepted: "Applied",
    blank: "Unclassified",
    ai_high: desktop ? "Suggested" : "AI suggestion",
    ai_low: "Needs review",
    human_override: "Analyst reviewed"
  };
  return <span className={`inline-flex whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-medium ${styles[type] || "bg-slate-100 text-slate-600"}`}>{labels[type] || type}</span>;
}
function ItemRow({ item, scope, sessionId, dealId, onUpdated, readOnly, actionsPending, isApplied }) {
  const [expanded, setExpanded] = useState(false);
  const localMutation = useCategoryEdit(dealId, sessionId, item, scope);
  const hostedMutation = useMutation({
    mutationKey: ["classification-edit", dealId],
    mutationFn: (category) => classificationApi.updateItem(dealId, sessionId, item.id, { final_category: category }),
    onSuccess: async () => {
      await onUpdated();
      toast.success("Category updated for this review");
    },
    onError: () => toast.error("Failed to update category")
  });
  const mutation = desktop ? localMutation : hostedMutation;
  const suggested = ["ai_low", "ai_high"].includes(item.match_type);
  const source = !desktop ? item.match_type : !item.final_category ? "blank" : item.match_type === "human_override" ? "human_override" : item.remembered ? "learned" : isApplied && suggested ? "accepted" : item.match_type;
  return <><tr className={`border-b border-gray-100 ${item.was_corrected ? "bg-emerald-50/50" : "hover:bg-slate-50/70"}`}><td className="px-4 py-3"><button
    aria-expanded={expanded}
    onClick={() => setExpanded(!expanded)}
    className="flex items-center gap-1 text-left text-sm font-medium text-gray-900"
  >{expanded ? <ChevronDown className="h-3.5 w-3.5 text-gray-400" /> : <ChevronRight className="h-3.5 w-3.5 text-gray-400" />}{item.line_item_name}</button></td><td className="px-4 py-3 text-xs text-gray-500 font-mono">{item.account_code || "-"}</td><td className="px-4 py-3 text-sm text-gray-700 text-right tabular-nums">{fmt(item.trailing_total)}</td><td className="px-4 py-3">{readOnly ? <span className="text-sm font-medium text-slate-800">{item.final_category || "Unclassified"}</span> : <select
    aria-label={`Category for ${item.line_item_name}`}
    value={(mutation.isPending ? mutation.variables : item.final_category) ?? ""}
    onChange={(event) => mutation.mutate(event.target.value)}
    disabled={mutation.isPending || actionsPending}
    className="w-full min-w-[9rem] rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500 disabled:opacity-60"
  ><option value="">Unclassified</option>{THE_21_CATEGORIES.map((cat) => <option key={cat} value={cat}>{cat}</option>)}</select>}{item.was_corrected && item.ai_suggested_category && item.ai_suggested_category !== item.final_category && <p className="mt-1 text-xs text-gray-600">
              Original suggestion: {item.ai_suggested_category}</p>}</td><td className="px-4 py-3"><div className="flex flex-wrap items-center gap-1.5"><MatchTypePill type={source} /><MemorySource item={item} />{desktop && suggested && item.final_category && !item.remembered && <button
    className="rounded-md border border-teal-700/30 px-2 py-1 text-xs font-medium text-teal-800 hover:bg-teal-50"
    title="Confirm and save this category for matching rows in future statements"
    aria-label={`Remember ${item.final_category} for ${item.line_item_name}`}
    disabled={mutation.isPending || actionsPending}
    onClick={() => mutation.mutate(item.final_category)}
  >{mutation.isPending ? "Saving…" : "Remember"}</button>}</div>{!desktop && suggested && typeof item.ai_confidence === "number" && <span className="ml-2 whitespace-nowrap text-xs text-slate-600">{Math.round(item.ai_confidence * 100)}% confidence
            </span>}</td></tr>{expanded && <tr className="bg-gray-50 border-b border-gray-100"><td colSpan={5} className="px-8 py-3"><div className="text-xs text-gray-600"><p className="font-medium mb-2">Monthly Values</p>{
    /* W2: the statement's own period order, oldest column first — never
       a hardcoded Jan..Dec. None of the four fixtures measured this
       session run a calendar year, so a fixed array here would show
       every month under the wrong label. `Object.keys` reflects
       whatever order the backend sent (see models/classification.py
       and migration 0006 for how that order survives storage). */
  }<div className="grid grid-cols-6 gap-2">{Object.keys(item.monthly_values || {}).map((month) => <div key={month} className="text-center"><div className="text-gray-400">{month}</div><div className="font-medium">{fmt(item.monthly_values?.[month])}</div></div>)}</div></div></td></tr>}</>;
}
export default function ClassificationReview() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [filter, setFilter] = useState("all");
  const [remember, setRemember] = useState(false);
  const [search, setSearch] = useState("");
  const { data: deal } = useQuery({
    queryKey: ["deal", id],
    queryFn: () => dealsApi.get(id).then((r) => r.data),
    enabled: desktop
  });
  const isEditing = useIsMutating({ mutationKey: ["classification-edit", id] }) > 0;
  const { data: sessionData, isLoading, error } = useQuery({
    queryKey: ["classification-session", id],
    queryFn: () => classificationApi.getSession(id).then((r) => r.data),
    retry: false
  });
  useEffect(() => {
    setRemember(false);
  }, [sessionData?.id]);
  const memory = useMemoryScope(id, sessionData);
  const approveMutation = useMutation({
    mutationFn: () => classificationApi.approveSession(id, sessionData.id, desktop ? { scope: memory.scope, remember_reviewed: remember && suggestions.length > 0 } : void 0),
    onSuccess: async () => {
      toast.success(desktop && remember && suggestions.length > 0 ? "Applied to model and saved reviewed categories" : "Classifications applied to model");
      await invalidateDeal(queryClient, id);
      navigate(`/deals/${id}${desktop ? "/model" : ""}`);
    },
    onError: (err) => toast.error(errorMessage(err, "Failed to apply classifications"))
  });
  const bulkApproveMutation = useMutation({
    mutationFn: () => classificationApi.bulkApprove(id, sessionData.id),
    onSuccess: async (res) => {
      toast.success(`Accepted ${res.data.accepted_count} high-confidence items`);
      await queryClient.invalidateQueries({ queryKey: ["classification-session", id] });
    },
    onError: () => toast.error("Bulk accept failed")
  });
  if (isLoading) {
    return <div className="flex items-center justify-center h-64"><div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" /></div>;
  }
  if (error || !sessionData) {
    return <div className="max-w-5xl mx-auto px-4 py-8"><div className="flex items-center gap-3 mb-4"><button onClick={() => navigate(`/deals/${id}`)} className="p-1.5 hover:bg-gray-100 rounded-md"><ArrowLeft className="h-5 w-5 text-gray-600" /></button><h1 className="text-xl font-bold text-gray-900">T12 Classifications</h1></div><div className="bg-yellow-50 border border-yellow-200 rounded-lg p-6 text-center"><AlertCircle className="h-8 w-8 text-yellow-500 mx-auto mb-2" /><p className="text-yellow-800 font-medium">No classification session found for this deal.</p><p className="text-yellow-600 text-sm mt-1">Upload and process a T12 document first.</p></div></div>;
  }
  const items = sessionData.items || [];
  const isApplied = sessionData.status === "applied";
  const suggestions = items.filter((item) => ["ai_low", "ai_high"].includes(item.match_type) && item.final_category && item.ai_confidence > 0.3);
  const blank = items.filter((item) => !item.final_category);
  const needsReview = items.filter((item) => desktop ? !item.final_category || !isApplied && item.match_type === "ai_low" : item.match_type === "ai_low");
  const remembered = items.filter((item) => item.remembered && item.match_type !== "human_override");
  const reviewed = items.filter((item) => item.match_type === "human_override");
  const group = { review: needsReview, reviewed, remembered, blank, suggestions }[filter] || items;
  const filteredItems = group.filter((item) => [item.line_item_name, item.account_code, item.final_category].join(" ").toLowerCase().includes(search.trim().toLowerCase()));
  const actionsPending = approveMutation.isPending || bulkApproveMutation.isPending;
  return <main className="review-page mx-auto max-w-7xl px-4 py-5 sm:px-6 lg:px-8"><button
    onClick={() => navigate(`/deals/${id}`)}
    className="mb-5 inline-flex items-center gap-2 rounded-md text-sm font-medium text-slate-600 hover:text-slate-900"
  ><ArrowLeft className="h-4 w-4" /> Back to deal
      </button><div className="review-heading mb-5 rounded-xl border border-slate-200 bg-white p-5 sm:p-6"><div className="flex flex-wrap items-start justify-between gap-4"><div><div className="mb-2 flex items-center gap-2 text-xs font-semibold text-slate-600"><PanelTop className="h-4 w-4" />{deal?.name || "Trailing 12-month statement"}</div><h1 className="text-2xl font-semibold tracking-tight text-slate-950">Review T12 classifications</h1><p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600">{desktop ? <>Changes save for future matches. Use <b>Remember</b> to confirm a suggestion. <Link className="font-medium underline" to="/categories">View saved categories</Link></> : isApplied ? "These classifications have been applied to the deal model." : "Compare the source rows with their suggested categories. Applying them updates this deal model and saves your corrections for future statements in this workspace."}</p></div>{desktop && isApplied && <Link className="primary" to={`/deals/${id}/model`}>View model</Link>}{!isApplied && <div className="flex flex-wrap items-center gap-2">{!desktop && needsReview.length > 0 && <button
    onClick={() => bulkApproveMutation.mutate()}
    disabled={isEditing || actionsPending}
    className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
  >
                  Accept high-confidence
                </button>}<button
    onClick={() => approveMutation.mutate()}
    disabled={isEditing || actionsPending || desktop && blank.length > 0}
    className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50"
  ><CheckCircle2 className="h-4 w-4" />{approveMutation.isPending ? "Applying…" : "Apply to Model"}</button></div>}</div></div><MemoryScope memory={memory} disabled={actionsPending || isEditing} />{desktop && !isApplied && suggestions.length > 0 && <div className="remember-panel mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-slate-200 bg-white px-4 py-3"><label className="flex cursor-pointer items-start gap-3"><input
    className="mt-1 h-4 w-4 accent-teal-800"
    type="checkbox"
    checked={remember}
    disabled={actionsPending}
    onChange={(event) => setRemember(event.target.checked)}
  /><span className="text-sm font-semibold text-slate-900">
              Remember reviewed categories
              <span className="mt-1 block max-w-2xl font-normal text-slate-600">
                Verify all {suggestions.length} eligible {suggestions.length === 1 ? "suggestion" : "suggestions"} first. Includes rows hidden by filters.
              </span></span></label><button className="secondary" onClick={() => {
    setFilter(filter === "suggestions" ? "all" : "suggestions");
    setSearch("");
  }}>{filter === "suggestions" ? "Show all rows" : "Review suggestions"}</button></div>}{desktop && blank.length > 0 && <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-950"><span>Assign a category to {blank.length} unclassified {blank.length === 1 ? "row" : "rows"} before applying the model.</span><button className="font-semibold underline" onClick={() => {
    setFilter("blank");
    setSearch("");
  }}>Show unclassified</button></div>}<section aria-label="Statement line items" className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"><div className="flex flex-wrap items-center gap-2 border-b border-slate-200 p-3" aria-label="Filter line items">{[
    { id: "all", label: "All line items", count: items.length },
    { id: "review", label: "Needs review", count: needsReview.length },
    { id: "reviewed", label: "Analyst reviewed", count: reviewed.length },
    ...desktop ? [{ id: "remembered", label: "Saved matches", count: remembered.length }] : []
  ].map((tab) => <button
    key={tab.id}
    aria-pressed={filter === tab.id}
    onClick={() => setFilter(tab.id)}
    className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${filter === tab.id ? "bg-slate-900 text-white" : "text-slate-700 hover:bg-slate-100"}`}
  >{tab.label} <span className="ml-1 tabular-nums">{tab.count}</span></button>)}{desktop && <input
    className="field ml-auto min-w-52"
    type="search"
    aria-label="Search T12 lines"
    placeholder="Find a line or code"
    value={search}
    onChange={(event) => setSearch(event.target.value)}
  />}</div><div className={desktop ? "review-grid overflow-auto" : "overflow-x-auto"} tabIndex={0} role="region" aria-label="Classifications table"><table className="w-full min-w-[48rem] text-sm"><thead className={desktop ? "sticky top-0 z-10" : ""}><tr className="border-b border-slate-200 bg-slate-50 text-slate-700"><th scope="col" className="px-4 py-3 text-left font-medium">Source line item</th><th scope="col" className="px-4 py-3 text-left font-medium">Account code</th><th scope="col" className="px-4 py-3 text-right font-medium">12-month total</th><th scope="col" className="px-4 py-3 text-left font-medium">Model category</th><th scope="col" className="px-4 py-3 text-left font-medium">Review status</th></tr></thead><tbody>{filteredItems.map((item) => <ItemRow
    key={item.id}
    item={item}
    scope={memory.scope}
    sessionId={sessionData.id}
    dealId={id}
    readOnly={isApplied && !desktop}
    isApplied={isApplied}
    actionsPending={actionsPending}
    onUpdated={() => queryClient.invalidateQueries({ queryKey: ["classification-session", id] })}
  />)}{filteredItems.length === 0 && <tr><td colSpan={5} className="px-4 py-8 text-center text-gray-400">No items to show.
                    {desktop && <button className="ml-2 underline" onClick={() => {
    setFilter("all");
    setSearch("");
  }}>Show all rows</button>}</td></tr>}</tbody></table></div></section></main>;
}
