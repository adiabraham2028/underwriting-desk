import { useQuery } from "@tanstack/react-query";
import { ArrowLeft } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { dealsApi } from "../api/deals";
const grid = [
  "AK -- -- -- -- -- -- -- -- -- -- ME",
  "-- -- -- -- -- -- -- -- -- VT NH --",
  "WA ID MT ND MN WI -- MI -- NY MA RI",
  "OR NV WY SD IA IL IN OH PA NJ CT --",
  "CA UT CO NE MO KY WV VA MD DE -- --",
  "-- AZ NM KS AR TN NC SC DC -- -- --",
  "-- -- -- OK LA MS AL GA -- -- -- --",
  "HI -- -- TX -- -- -- FL -- -- -- --"
].join(" ").split(" ");
const names = {
  AK: "Alaska",
  AL: "Alabama",
  AR: "Arkansas",
  AZ: "Arizona",
  CA: "California",
  CO: "Colorado",
  CT: "Connecticut",
  DC: "District of Columbia",
  DE: "Delaware",
  FL: "Florida",
  GA: "Georgia",
  HI: "Hawaii",
  IA: "Iowa",
  ID: "Idaho",
  IL: "Illinois",
  IN: "Indiana",
  KS: "Kansas",
  KY: "Kentucky",
  LA: "Louisiana",
  MA: "Massachusetts",
  MD: "Maryland",
  ME: "Maine",
  MI: "Michigan",
  MN: "Minnesota",
  MO: "Missouri",
  MS: "Mississippi",
  MT: "Montana",
  NC: "North Carolina",
  ND: "North Dakota",
  NE: "Nebraska",
  NH: "New Hampshire",
  NJ: "New Jersey",
  NM: "New Mexico",
  NV: "Nevada",
  NY: "New York",
  OH: "Ohio",
  OK: "Oklahoma",
  OR: "Oregon",
  PA: "Pennsylvania",
  RI: "Rhode Island",
  SC: "South Carolina",
  SD: "South Dakota",
  TN: "Tennessee",
  TX: "Texas",
  UT: "Utah",
  VA: "Virginia",
  VT: "Vermont",
  WA: "Washington",
  WI: "Wisconsin",
  WV: "West Virginia",
  WY: "Wyoming"
};
const codes = new Map(Object.entries(names).flatMap(([code, name]) => [[code, code], [name.toUpperCase(), code]]));
function dealCount(n) {
  return n.toLocaleString() + (n === 1 ? " deal" : " deals");
}
export default function StateMap() {
  const [params, setParams] = useSearchParams();
  const { data: deals = [], isLoading, isError, refetch } = useQuery({
    queryKey: ["deals", "all"],
    queryFn: dealsApi.listAll,
    staleTime: 0
  });
  const groups = /* @__PURE__ */ new Map();
  for (const deal of deals) {
    const code = codes.get(deal.state?.trim().toUpperCase()) || "other";
    if (!groups.has(code)) groups.set(code, []);
    groups.get(code).push(deal);
  }
  const state = params.get("state");
  const selected = groups.has(state) ? state : null;
  const rows = groups.get(selected) || deals;
  const select = (code) => setParams(code && code !== selected ? { state: code } : {}, { replace: true });
  return <main className="mx-auto max-w-7xl px-4 py-5"><Link to="/" className="inline-flex items-center gap-1 text-sm font-medium text-teal-800 hover:underline"><ArrowLeft size={15} /> Deals</Link><h1 className="mt-2">Property map</h1><p className="mb-5 mt-1 text-sm text-slate-600">Each count includes all deals in the property’s state. Select a highlighted state to see its locations.</p>{isLoading ? <p role="status">Loading locations…</p> : isError ? <div role="alert" className="sheet p-6">Couldn’t load locations. <button className="secondary ml-2" onClick={() => refetch()}>Try again</button></div> : <div className="grid items-start gap-5 lg:grid-cols-[1.35fr_1fr]"><section aria-label="US deals by state" className="sheet overflow-x-auto p-4"><div className="grid min-w-[31rem] grid-cols-12 gap-1 p-1">{grid.map((code, i) => {
    if (code === "--") return <span key={i} aria-hidden />;
    const count = groups.get(code)?.length || 0;
    const label = names[code] + " · " + dealCount(count);
    if (!count) return <span key={code} title={label} className="flex h-12 items-center justify-center rounded-md bg-slate-100 text-xs font-medium text-slate-500">{code}</span>;
    const active = code === selected;
    return <button
      key={code}
      aria-label={label}
      title={label}
      aria-pressed={active}
      onClick={() => select(code)}
      className={`flex h-12 flex-col items-center justify-center rounded-md text-sm font-semibold tabular-nums ${active ? "bg-teal-800 text-white ring-2 ring-teal-900 ring-offset-1" : "bg-teal-100 text-teal-950 hover:bg-teal-200"}`}
    ><span className="text-xs">{code}</span>{count}</button>;
  })}</div>{groups.has("other") && <button
    aria-pressed={selected === "other"}
    onClick={() => select("other")}
    className="ml-1 mt-3 text-sm font-medium text-teal-800 underline"
  >Other or missing state · {dealCount(groups.get("other").length)}</button>}</section><section aria-label="Property locations" className="sheet min-w-0 overflow-hidden"><div className="flex min-h-16 items-center justify-between gap-2 px-4 py-2"><h2 aria-live="polite" className="font-semibold">{selected ? names[selected] || "Other or missing state" : "All locations"}<span className="ml-2 text-sm font-normal text-slate-600">{dealCount(rows.length)}</span></h2>{selected && <button onClick={() => select(null)} className="shrink-0 text-sm font-medium text-teal-800 hover:underline">Show all</button>}</div>{rows.length ? <div key={selected} className="max-h-[25rem] overflow-auto"><table className="workspace-table deal-table"><thead className="sticky top-0 z-10"><tr><th>Property and address</th><th>Units</th><th>Status</th></tr></thead><tbody>{rows.map((deal) => <tr key={deal.id}><td className="break-words"><Link className="deal-link font-semibold text-teal-800 hover:underline" to={`/deals/${deal.id}`}>{deal.name}</Link><span className="mt-1 block text-xs text-slate-600">{[deal.address, deal.city, deal.state].filter(Boolean).join(", ")} {deal.zip_code}</span></td><td>{deal.total_units?.toLocaleString() ?? "—"}</td><td><span className={`deal-status ${deal.status}`}>{deal.status}</span></td></tr>)}</tbody></table></div> : <p className="px-4 pb-5 text-sm text-slate-600">Add a deal with a property state to see it here.</p>}</section></div>}</main>;
}
