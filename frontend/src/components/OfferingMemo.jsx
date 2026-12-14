const labels = [
  ["property_name", "Property"],
  ["address", "Address"],
  ["city", "City"],
  ["state", "State"],
  ["zip_code", "ZIP code"],
  ["year_built", "Year built"],
  ["total_units", "Total units"],
  ["total_sf", "Total SF"],
  ["avg_unit_sf", "Avg. unit SF"],
  ["current_occupancy", "Occupancy", "percent"],
  ["asking_price", "Asking price", "currency"],
  ["price_per_unit", "Price per unit", "currency"],
  ["price_per_sf", "Price per SF", "currency"],
  ["current_noi", "Current NOI", "currency"],
  ["proforma_noi", "Pro forma NOI", "currency"],
  ["cap_rate_in_place", "In-place cap rate", "percent"],
  ["cap_rate_proforma", "Pro forma cap rate", "percent"],
  ["current_egi", "Effective gross income", "currency"],
  ["current_expenses", "Current expenses", "currency"]
];
function format(value, style) {
  if (value == null || value === "" || typeof value === "object") return "—";
  if (!style || !Number.isFinite(Number(value))) return String(value);
  return Number(value).toLocaleString("en-US", { style, currency: "USD", maximumFractionDigits: 2 });
}
export default function OfferingMemo({ data }) {
  if (!data) return <p className="text-sm text-slate-600">Add an offering memorandum on the Documents tab to see extracted figures here.</p>;
  return <><p className="mb-4 text-sm text-slate-600">Review these extracted values against the original memorandum. A dash indicates a missing value.</p><dl className="grid grid-cols-2 gap-x-6 sm:grid-cols-3 md:grid-cols-4">{labels.map(([key, caption, style]) => <div key={key} className="border-b border-slate-200 py-3"><dt className="text-sm text-slate-600">{caption}</dt><dd className="mt-1 break-words font-medium text-slate-950">{format(data[key], style)}</dd>{data._sources?.[key]?.quote && <details className="mt-1 text-xs text-slate-600"><summary className="cursor-pointer text-teal-800">
                Source {data._sources[key].page ? `· page ${data._sources[key].page}` : ""}</summary><p className="mt-1 whitespace-pre-wrap break-words">{String(data._sources[key].quote)}</p></details>}</div>)}</dl>{Array.isArray(data.unit_mix) && data.unit_mix.length > 0 && <table className="workspace-table mt-6"><thead><tr><th>Unit type</th><th>Units</th><th>Avg. SF</th><th>Avg. market rent</th></tr></thead><tbody>{data.unit_mix.map((u, i) => <tr key={i}><td>{format(u?.type)}</td><td>{format(u?.units)}</td><td>{format(u?.avg_sf)}</td><td>{format(u?.avg_market_rent, "currency")}</td></tr>)}</tbody></table>}</>;
}
