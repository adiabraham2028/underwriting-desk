import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { dealsApi } from "../api/deals";
import { classificationApi } from "../api/classification";
import { summarize } from "../api/metrics";
import { useExtraction } from "../components/ModelReview";
function dollars(n) {
  return n == null || !Number.isFinite(Number(n)) ? "—" : Number(n).toLocaleString("en-US", { style: "currency", currency: "USD" });
}
function percent(n) {
  return n == null || !Number.isFinite(Number(n)) ? "—" : Number(n).toLocaleString("en-US", { style: "percent", maximumFractionDigits: 2 });
}
function useColumn(id, deals) {
  const roll = useExtraction(id, "rent_roll");
  const memo = useExtraction(id, "om");
  const review = useQuery({
    queryKey: ["classification-session", id],
    queryFn: () => classificationApi.getSession(id).then((r) => r.data).catch((err) => {
      if (err.response?.status === 404) return null;
      throw err;
    }),
    enabled: !!id,
    retry: false
  });
  return {
    selected: deals.find((d) => d.id === id),
    rent: roll.data,
    memo: memo.data,
    review: review.data,
    financials: review.data?.items?.length ? summarize(review.data.items) : null,
    error: review.isError || roll.isError || memo.isError,
    loading: review.isLoading || roll.isLoading || memo.isLoading
  };
}
export default function DealComparison() {
  const [first, selectFirst] = useState("");
  const [second, selectSecond] = useState("");
  const { data: deals = [], isLoading, isError, refetch } = useQuery({
    queryKey: ["deals", "all"],
    queryFn: dealsApi.listAll,
    staleTime: 0
  });
  const columns = [useColumn(first, deals), useColumn(second, deals)];
  const waiting = columns.some((c) => c.loading) || isLoading;
  const failed = columns.some((c) => c.error);
  const sections = [
    ["Property", [
      ["Location", (c) => `${c.selected.city}, ${c.selected.state}`],
      ["Status", (c) => c.selected.status],
      ["Entered units", (c) => c.selected.total_units],
      ["Open flags", (c) => c.selected.flag_count]
    ]],
    ["Rent roll", [
      ["As of", (c) => c.rent?.as_of_date],
      ["Total units", (c) => c.rent?.total_units],
      ["Rentable units", (c) => c.rent?.rentable_units],
      ["Occupied units", (c) => c.rent?.occupied_units],
      ["Occupancy", (c) => percent(c.rent?.occupancy_rate)],
      ["Average current rent", (c) => dollars(c.rent?.avg_current_rent)],
      ["Average market rent", (c) => dollars(c.rent?.avg_market_rent)]
    ]],
    ["T12 annual amounts", [
      ["Categories", (c) => c.review && <Link className="font-medium text-teal-800 underline" to={`/deals/${c.selected.id}/classify`}>{c.review.status === "applied" ? "Applied" : c.review.needs_review ? `${c.review.needs_review} need review` : "Ready to apply"}</Link>],
      ["Income", (c) => dollars(c.financials?.totalIncome)],
      ["Operating expenses", (c) => dollars(c.financials?.totalOpex)],
      ["NOI before insurance, tax, misc. and CapEx", (c) => dollars(c.financials?.noi)],
      ["Net after all expenses", (c) => dollars(c.financials?.noiAfterAll)]
    ]],
    ["Offering memorandum", [
      ["Current NOI", (c) => dollars(c.memo?.current_noi)],
      ["Asking price", (c) => dollars(c.memo?.asking_price)],
      ["In-place cap rate", (c) => percent(c.memo?.cap_rate_in_place)],
      ["Price per unit", (c) => dollars(c.memo?.price_per_unit)]
    ]]
  ];
  return <main className="mx-auto max-w-5xl px-4 py-9"><h1>Compare deals</h1><p className="page-note">Choose two properties to compare their latest statements, rent rolls and offering memoranda.</p>{isError && <p role="alert">Couldn’t load deals. <button onClick={() => refetch()} className="secondary">Try again</button></p>}<div className="mb-6 mt-5 grid gap-5 sm:grid-cols-2">{[[first, selectFirst, second], [second, selectSecond, first]].map(([id, set, other], i) => <label key={i} className="min-w-0 text-sm font-medium">{i ? "Deal B" : "Deal A"}<select value={id} onChange={(e) => set(e.target.value)} className="field mt-1.5 w-full rounded-md border bg-white p-2"><option value="">Select a deal…</option>{deals.map((d) => <option key={d.id} value={d.id} disabled={other === d.id}>{d.name} — {d.city}, {d.state}</option>)}</select></label>)}</div>{waiting ? <p>Loading deal data…</p> : failed ? <p role="alert">Couldn’t load all source data for this comparison. Reopen the deal and check the documents.</p> : columns.some((c) => !c.selected) ? <p className="sheet px-6 py-14 text-center text-slate-600">{deals.length < 2 ? <Link className="font-medium text-teal-800 underline" to="/">Add at least two deals to start comparing</Link> : "Select two deals to show a comparison."}</p> : <>{columns.some((c) => c.financials?.unclassified) && <p className="mb-4 rounded-md bg-amber-50 p-3 text-sm text-amber-900">Unclassified rows are excluded from T12 totals. Review those categories before relying on this comparison.</p>}<div className="sheet overflow-auto"><table className="workspace-table w-full table-fixed bg-white"><thead><tr><th>Metric</th>{columns.map((c) => <th key={c.selected.id} style={{ textAlign: "right", whiteSpace: "normal" }}><Link className="break-words text-sm font-semibold text-teal-800 underline" to={`/deals/${c.selected.id}`}>{c.selected.name}</Link></th>)}</tr></thead>{sections.map(([title, rows]) => <tbody key={title}><tr><td colSpan={3} className="bg-slate-100 text-xs font-semibold uppercase tracking-wide text-slate-600">{title}</td></tr>{rows.map(([label, value]) => <tr key={label}><td className="text-slate-600">{label}</td>{columns.map((c) => <td key={c.selected.id} className="text-right font-medium">{value(c) ?? "—"}</td>)}</tr>)}</tbody>)}</table></div></>}</main>;
}
