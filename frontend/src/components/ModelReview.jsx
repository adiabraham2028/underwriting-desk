import { useState } from "react";
import { INCOME_CATS, OPEX_CATS, OTHER_CATS, summarize } from "../api/metrics";
import client, { download, desktop, errorMessage } from "../api/client";
import { Link } from "react-router-dom";
import { useCategoryEdit, invalidateDeal } from "../api/review";
import { classificationApi } from "../api/classification";
import { useMemoryScope, MemoryScope, MemorySource } from "./MemoryScope";
import OfferingMemo from "./OfferingMemo";
import toast from "react-hot-toast";
import FlagsPanel from "./FlagsPanel";
import { useQueryClient, useQuery, useMutation, useIsMutating } from "@tanstack/react-query";
const CATEGORIES = [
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
const MATCH_COLORS = {
  exact_known: "bg-green-100 text-green-800",
  exact_gl: "bg-green-100 text-green-800",
  name_match: "bg-green-100 text-green-800",
  learned: "bg-blue-100 text-blue-800",
  ai_high: "bg-yellow-100 text-yellow-800",
  ai_low: "bg-red-100 text-red-800",
  human_override: "bg-purple-100 text-purple-800"
};
function fmt(n) {
  return Number(n || 0).toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: desktop ? 2 : 0 });
}
function fmtPct(n, d) {
  return d ? (n / d * 100).toFixed(1) + "%" : "—";
}
function CategorySelect({ dealId, item, exporting, scope }) {
  const local = useCategoryEdit(dealId, item.session_id, item, scope);
  const cache = useQueryClient();
  const hosted = useMutation({
    mutationKey: ["classification-edit", dealId],
    mutationFn: (category) => client.patch(`/deals/${dealId}/classification-session/items/${item.id}`, { final_category: category }),
    onSuccess: () => invalidateDeal(cache, dealId),
    onError: () => toast.error("Could not update the category")
  });
  const edit = desktop ? local : hosted;
  return <select
    value={edit.isPending ? edit.variables : item.final_category || ""}
    disabled={edit.isPending || exporting}
    aria-label={`Category for ${item.line_item_name}`}
    onChange={(event) => edit.mutate(event.target.value)}
    className="w-full rounded border border-gray-200 bg-white px-1 py-1.5 text-sm"
  ><option value="">Unclassified</option>{CATEGORIES.map((c) => <option key={c} value={c}>{c}</option>)}</select>;
}
function T12Tab({ items, dealId, exporting, applied, memory }) {
  const autoCount = items.filter(
    (i) => ["exact_known", "exact_gl", "name_match"].includes(i.match_type)
  ).length;
  return <div><p className="mb-3 text-sm text-gray-500">{items.length} line items &bull; {autoCount} auto-classified
        {desktop && <> · Changes save for future matches. <Link to={`/deals/${dealId}/classify`} className="font-medium text-teal-800 underline">Review all categories</Link></>}</p><MemoryScope memory={memory} disabled={exporting} /><div className="overflow-x-auto"><table className="w-full text-sm border-collapse"><thead><tr className="bg-gray-50 text-left sticky top-0"><th className="p-2 border border-gray-200 font-medium">Line Item</th><th className="p-2 border border-gray-200 font-medium">GL Code</th><th className="p-2 border border-gray-200 font-medium">Category</th><th className="p-2 border border-gray-200 font-medium text-right">Annual Total</th><th className="p-2 border border-gray-200 font-medium">Source</th></tr></thead><tbody>{items.map((item) => <tr key={item.id} className="hover:bg-gray-50 border-b border-gray-100"><td className="p-2 border-x border-gray-100">{item.line_item_name}</td><td className="p-2 border-x border-gray-100 font-mono text-xs text-gray-500">{item.account_code || "—"}</td><td className="p-2 border-x border-gray-100"><CategorySelect scope={memory.scope} item={item} dealId={dealId} exporting={exporting} /></td><td className="p-2 border-x border-gray-100 text-right font-mono">{fmt(item.trailing_total)}</td><td className="p-2 border-x border-gray-100"><span className={`px-2 py-0.5 rounded text-xs font-medium ${MATCH_COLORS[item.match_type] || "bg-gray-100 text-gray-600"}`}>{!desktop ? item.match_type?.replace("_", " ") : !item.final_category ? "Unclassified" : item.match_type === "human_override" ? "Analyst" : item.remembered ? "Saved category" : item.match_type === "exact_known" ? "Known match" : applied ? "Applied" : "Suggested"}</span><MemorySource item={item} /></td></tr>)}</tbody></table></div></div>;
}
function MetricsTab({ items, rrData, deal }) {
  const { totals, totalIncome, totalOpex, noi, noiAfterAll } = summarize(items);
  const rrUnits = rrData?.total_units;
  const usingRentRollUnits = !!rrUnits;
  const fallbackUnits = deal?.total_units;
  const units = rrUnits || fallbackUnits || 1;
  const noUnitsAvailable = !usingRentRollUnits && !fallbackUnits;
  return <div className="space-y-4">{!usingRentRollUnits && rrData && <div className="bg-amber-50 border border-amber-300 rounded-lg p-3 text-sm text-amber-800"><strong>Warning:</strong> the extracted rent roll reports 0 units
          {fallbackUnits ? ` — using the deal's manually entered unit count (${fallbackUnits}) for NOI / Unit instead. Verify the uploaded rent roll parsed correctly.` : " and the deal has no manually entered unit count either, so NOI / Unit below is not a valid per-unit figure. Verify the uploaded rent roll and enter a unit count on the deal."}</div>}<div className="grid grid-cols-1 md:grid-cols-2 gap-4"><div className="bg-white border border-gray-200 rounded-lg p-4"><h3 className="font-semibold text-gray-800 mb-3">Income</h3>{INCOME_CATS.map((c) => totals[c] ? <div key={c} className="flex justify-between py-1 border-b border-gray-100 text-sm"><span className="text-gray-600">{c}</span><span className="font-mono">{fmt(totals[c])}</span></div> : null)}<div className="flex justify-between py-2 font-semibold text-sm border-t border-gray-300 mt-1"><span>Total Income</span><span className="font-mono">{fmt(totalIncome)}</span></div></div><div className="bg-white border border-gray-200 rounded-lg p-4"><h3 className="font-semibold text-gray-800 mb-3">Operating Expenses</h3>{OPEX_CATS.map((c) => totals[c] ? <div key={c} className="flex justify-between py-1 border-b border-gray-100 text-sm"><span className="text-gray-600">{c}</span><span className="font-mono">{fmt(totals[c])}</span></div> : null)}<div className="flex justify-between py-2 font-semibold text-sm border-t border-gray-300 mt-1"><span>Total OpEx</span><span className="font-mono">{fmt(totalOpex)}</span></div><div className="mt-2 space-y-1">{OTHER_CATS.map((c) => totals[c] ? <div key={c} className="flex justify-between py-0.5 text-sm text-gray-500"><span>{c}</span><span className="font-mono">{fmt(totals[c])}</span></div> : null)}</div></div></div><div className="bg-blue-50 border border-blue-200 rounded-lg p-4"><div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-center"><div><div className="text-2xl font-bold text-blue-700">{fmt(noi)}</div><div className="text-xs text-gray-500 mt-1">NOI (before Ins/Tax/CapEx)</div></div><div><div className="text-2xl font-bold">{noUnitsAvailable ? "—" : fmt(noi / units)}</div><div className="text-xs text-gray-500 mt-1">NOI / Unit / Year</div></div><div><div className="text-2xl font-bold">{fmt(noiAfterAll)}</div><div className="text-xs text-gray-500 mt-1">NOI (after All Expenses)</div></div><div><div className="text-2xl font-bold">{fmtPct(totalOpex, totalIncome)}</div><div className="text-xs text-gray-500 mt-1">OpEx Ratio</div></div></div></div></div>;
}
function RentRollTab({ rrData }) {
  const [showUnits, setShowUnits] = useState(false);
  if (!rrData) return <p className="text-gray-500 text-sm">No rent roll data. Upload a rent roll document first.</p>;
  const { total_units, occupied_units, avg_current_rent, avg_market_rent, occupancy_rate, unit_mix = [] } = rrData;
  return <div className="space-y-4">{rrData.rentable_units_warning && <p className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{rrData.rentable_units_warning}</p>}<div className="grid grid-cols-2 md:grid-cols-5 gap-3">{[
    ["Total Units", total_units],
    ["Occupied", occupied_units],
    [desktop ? "Not occupied" : "Vacant", desktop && (total_units == null || occupied_units == null) ? null : (total_units || 0) - (occupied_units || 0)],
    ["Occupancy", occupancy_rate != null ? (occupancy_rate * 100).toFixed(1) + "%" : "—"],
    ["Avg Current Rent", avg_current_rent != null ? fmt(avg_current_rent) : "—"]
  ].map(([label, val]) => <div key={label} className="bg-white border border-gray-200 rounded-lg p-3 text-center"><div className="text-xl font-bold text-gray-900">{val ?? "—"}</div><div className="text-xs text-gray-500 mt-0.5">{label}</div></div>)}</div><div className="flex items-center gap-2"><span className="text-sm text-gray-500">{unit_mix.length} units parsed
          {rrData.rentable_units != null && ` · ${rrData.rentable_units} rentable units used for occupancy`}{rrData.as_of_date && ` · As of ${rrData.as_of_date}`}</span><button
    onClick={() => setShowUnits((v) => !v)}
    className="text-sm text-blue-600 hover:underline"
  >{showUnits ? "Hide" : "Show"} unit list
        </button></div>{showUnits && <div className="overflow-x-auto"><table className="w-full text-xs border-collapse"><thead><tr className="bg-gray-50">{["Unit", "Type", "SF", "Status", "Current Rent", "Market Rent", "Lease End"].map((h) => <th key={h} className="p-1.5 border border-gray-200 text-left font-medium">{h}</th>)}</tr></thead><tbody>{unit_mix.map((u, i) => <tr key={i} className="border-b border-gray-100"><td className="p-1.5 border-x border-gray-100">{u.unit_number}</td><td className="p-1.5 border-x border-gray-100 text-gray-500">{u.unit_type}</td><td className="p-1.5 border-x border-gray-100">{u.sf}</td><td className="p-1.5 border-x border-gray-100"><span className={`px-1.5 py-0.5 rounded text-xs ${u.status === "occupied" ? "bg-green-100 text-green-700" : u.status === "vacant" ? "bg-red-100 text-red-700" : "bg-gray-100 text-gray-600"}`}>{u.status}</span></td><td className="p-1.5 border-x border-gray-100 font-mono">{u.base_rent != null ? fmt(u.base_rent) : "—"}</td><td className="p-1.5 border-x border-gray-100 font-mono">{u.market_rent != null ? fmt(u.market_rent) : "—"}</td><td className="p-1.5 border-x border-gray-100 text-gray-500">{u.lease_expiration || "—"}</td></tr>)}</tbody></table></div>}</div>;
}
export function useExtraction(dealId, type) {
  return useQuery({
    queryKey: ["extractions", dealId, type],
    enabled: !!dealId && (desktop || type === "rent_roll"),
    queryFn: () => client.get(`/deals/${dealId}/extractions/${type}`).then((r) => r.data).catch((err) => {
      if (err.response?.status === 404) return null;
      throw err;
    }),
    retry: false
  });
}
export default function ModelReview({ dealId, deal, flags = [], onFlagResolved }) {
  const [activeTab, setActiveTab] = useState("t12");
  const { data: session, isLoading: loading, isError: sessionError } = useQuery({
    queryKey: ["classification-session", dealId],
    queryFn: () => classificationApi.getSession(dealId).then((r) => r.data).catch((err) => {
      if (err.response?.status === 404) return null;
      throw err;
    }),
    retry: false
  });
  const memory = useMemoryScope(dealId, session);
  const items = session?.items || [];
  const rentRoll = useExtraction(dealId, "rent_roll");
  const memo = useExtraction(dealId, "om");
  const rrData = rentRoll.data;
  const editing = useIsMutating({ mutationKey: ["classification-edit", dealId] }) > 0;
  const exports = useMutation({
    mutationFn: (kind) => {
      const names = { "model/export": "Model.xlsx", "export/rentroll": "RentRoll.xlsx", "export/t12": "T12.xlsx" };
      return download(`/deals/${dealId}/${kind}`, names[kind]);
    },
    onError: (err) => toast.error(errorMessage(err, "Could not export this workbook. Check the template and source files."))
  });
  const busy = exports.isPending || editing;
  const missing = items.filter((i) => !i.final_category).length;
  const TABS = [
    { id: "t12", label: "T12 Classifications" },
    { id: "rentroll", label: "Rent Roll" },
    { id: "metrics", label: "Key Metrics" },
    ...desktop ? [{ id: "om", label: "Offering memo" }] : [{ id: "flags", label: `Flags (${flags.filter((f) => !f.resolved).length})` }]
  ];
  if (loading || rentRoll.isLoading || memo.isLoading) {
    return <div className="flex items-center justify-center h-64"><div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" /></div>;
  }
  return <div className="flex flex-col h-full">{
    /* Toolbar */
  }<div className="flex flex-wrap items-center justify-between gap-2 p-3 border-b border-gray-200 bg-white sticky top-0 z-10"><div className="flex flex-wrap gap-1">{TABS.map((tab) => <button
    key={tab.id}
    onClick={() => setActiveTab(tab.id)}
    className={`px-3 py-1.5 rounded text-sm font-medium transition-colors ${activeTab === tab.id ? "bg-blue-600 text-white" : "text-gray-600 hover:bg-gray-100"}`}
  >{tab.label}</button>)}</div><div className="flex flex-wrap items-center gap-2"><button className="secondary" onClick={() => exports.mutate("export/t12")} disabled={busy || !session}>
            ↓ T12
          </button><button className="secondary" onClick={() => exports.mutate("export/rentroll")} disabled={busy || !rrData}>
            ↓ Rent roll
          </button><button className="primary" onClick={() => exports.mutate("model/export")} disabled={busy || !session || !!missing}>{exports.isPending ? "Exporting…" : "↓ Export to Excel"}</button></div></div>{(sessionError || rentRoll.isError || memo.isError) && <p role="alert" className="bg-red-50 px-4 py-2 text-sm text-red-900">Some extracted data could not be loaded. Reopen this deal to try again.</p>}{missing > 0 && <p className="bg-amber-50 px-4 py-2 text-sm text-amber-900">{missing} unclassified {missing === 1 ? "row is" : "rows are"} excluded from category totals. <Link className="underline" to={`/deals/${dealId}/classify`}>Assign categories before exporting the full model.</Link></p>}{
    /* Tab content */
  }<div className="flex-1 overflow-auto p-4">{activeTab === "t12" && (!session ? <p className="text-gray-500 text-sm">No classification data yet. Upload a T12 document first.</p> : <T12Tab memory={memory} items={items} dealId={dealId} exporting={exports.isPending} applied={session.status === "applied"} />)}{activeTab === "rentroll" && <RentRollTab rrData={rrData} />}{activeTab === "metrics" && (items.length ? <MetricsTab items={items} rrData={rrData} deal={deal} /> : <p className="text-sm text-slate-600">Add a T12 statement to see income, expenses and NOI.</p>)}{activeTab === "om" && <OfferingMemo data={memo.data} />}{activeTab === "flags" && <FlagsPanel dealId={dealId} flags={flags} onResolved={onFlagResolved} />}</div></div>;
}
