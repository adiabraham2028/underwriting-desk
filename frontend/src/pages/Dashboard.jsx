import { useState, useRef, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { dealsApi } from "../api/deals";
import { desktop } from "../api/client";
import Confirm from "../components/Confirm";
import DealList from "../components/DealList";
import DealCard from "../components/DealCard";
import { Plus, Search } from "lucide-react";
import { useNavigate } from "react-router-dom";
import toast from "react-hot-toast";
const US_STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY"];
const INPUT_CLASS = "mt-1 w-full px-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500";
function errorMessage(err, fallback) {
  const detail = err?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) {
    const loc = detail[0].loc;
    const field = Array.isArray(loc) ? loc[loc.length - 1] : null;
    return field ? `${field}: ${detail[0].msg}` : detail[0].msg;
  }
  return fallback;
}
export default function Dashboard() {
  const [search, setSearch] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showCreateModal, setShowCreateModal] = useState(false);
  const navigate = useNavigate();
  const { data: deals = [], isLoading, error, refetch } = useQuery({
    queryKey: desktop ? ["deals", "all"] : ["deals", stateFilter, statusFilter],
    staleTime: desktop ? 0 : void 0,
    queryFn: desktop ? dealsApi.listAll : () => dealsApi.list({ state: stateFilter || void 0, status: statusFilter || void 0 }).then((r) => r.data)
  });
  const filteredDeals = deals.filter(
    (d) => !search || d.name.toLowerCase().includes(search.toLowerCase()) || d.city.toLowerCase().includes(search.toLowerCase()) || d.address.toLowerCase().includes(search.toLowerCase())
  );
  return <div className="max-w-7xl mx-auto px-4 py-6">{desktop && <DealList
    deals={deals}
    loading={isLoading}
    error={error}
    refetch={refetch}
    onNew={() => setShowCreateModal(true)}
  />}{!desktop && <>{
    /* Toolbar */
  }<div className="flex flex-wrap items-center gap-3 mb-6"><div className="relative flex-1 min-w-[200px] max-w-sm"><Search className="absolute left-3 top-2.5 h-4 w-4 text-gray-400" /><input
    type="text"
    placeholder="Search deals..."
    value={search}
    onChange={(e) => setSearch(e.target.value)}
    className="w-full pl-9 pr-3 py-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500"
  /></div><select
    value={stateFilter}
    onChange={(e) => setStateFilter(e.target.value)}
    className="py-2 px-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-blue-500"
  ><option value="">All States</option>{US_STATES.map((s) => <option key={s} value={s}>{s}</option>)}</select><select
    value={statusFilter}
    onChange={(e) => setStatusFilter(e.target.value)}
    className="py-2 px-2 border border-gray-300 rounded-md text-sm focus:outline-none focus:ring-blue-500"
  ><option value="">All Statuses</option><option value="active">Active</option><option value="archived">Archived</option><option value="closed">Closed</option></select><button
    onClick={() => setShowCreateModal(true)}
    className="flex items-center gap-1.5 px-3 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700"
  ><Plus className="h-4 w-4" />
          New Deal
        </button></div>{
    /* Deal grid */
  }{isLoading ? <div className="text-center py-20 text-gray-500">Loading deals...</div> : filteredDeals.length === 0 ? <div className="text-center py-20 text-gray-400">{deals.length === 0 ? "No deals yet. Create your first deal!" : "No deals match your filters."}</div> : <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">{filteredDeals.map((deal) => <DealCard key={deal.id} deal={deal} onClick={() => navigate(`/deals/${deal.id}`)} />)}</div>}</>}{
    /* Create Deal Modal */
  }{showCreateModal && <CreateDealModal
    onClose={() => setShowCreateModal(false)}
    onCreated={(deal) => {
      refetch();
      setShowCreateModal(false);
      navigate(`/deals/${deal.id}`);
    }}
  />}</div>;
}
export function CreateDealModal({ onClose, onCreated, deal, onDeleted }) {
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [form, setForm] = useState(deal ? {
    name: deal.name,
    address: deal.address,
    city: deal.city,
    state: deal.state,
    zip_code: deal.zip_code,
    total_units: deal.total_units ?? "",
    status: deal.status
  } : { name: "", address: "", city: "", state: desktop ? "" : "NY", zip_code: "", total_units: "" });
  const [loading, setLoading] = useState(false);
  const dialogRef = useRef(null);
  const firstFieldRef = useRef(null);
  useEffect(() => {
    firstFieldRef.current?.focus();
  }, []);
  const handleKeyDown = (e) => {
    if (confirmDelete) return;
    if (!loading && e.key === "Escape") {
      onClose();
      return;
    }
    if (e.key !== "Tab") return;
    const focusable = dialogRef.current?.querySelectorAll("input:enabled, select:enabled, button:enabled");
    if (!focusable?.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  };
  const deleteDeal = async () => {
    if (loading || !deal) return;
    setLoading(true);
    try {
      await dealsApi.delete(deal.id);
      toast.success("Deal deleted. Saved categories are still available.");
      onDeleted();
    } catch (err) {
      toast.error(errorMessage(err, "Could not delete this deal."));
    } finally {
      setLoading(false);
    }
  };
  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loading) return;
    setLoading(true);
    try {
      const payload = {
        ...form,
        name: form.name.trim(),
        address: form.address.trim(),
        city: form.city.trim(),
        zip_code: form.zip_code.trim(),
        total_units: form.total_units === "" ? null : Number(form.total_units)
      };
      if (!payload.name || !payload.address || !payload.city || !payload.zip_code) {
        toast.error("Please enter the property name and address.");
        return;
      }
      const res = deal ? await dealsApi.update(deal.id, payload) : await dealsApi.create(payload);
      toast.success(deal ? "Deal updated" : "Deal created");
      onCreated(res.data);
    } catch (err) {
      toast.error(errorMessage(err, "Could not save the deal."));
    } finally {
      setLoading(false);
    }
  };
  return <div
    className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    onMouseDown={(e) => {
      if (!loading && e.target === e.currentTarget) onClose();
    }}
  ><div
    ref={dialogRef}
    role="dialog"
    aria-modal="true"
    aria-labelledby="create-deal-title"
    onKeyDown={handleKeyDown}
    className="bg-white rounded-xl shadow-xl w-full max-w-md p-6 max-h-[90vh] overflow-y-auto"
  ><h2 id="create-deal-title" className="text-xl font-semibold mb-4">{deal ? "Edit deal" : "Create new deal"}</h2><form onSubmit={handleSubmit} className="space-y-4"><div><label htmlFor="deal-name" className="block text-sm font-medium text-gray-700">Deal Name</label><input
    id="deal-name"
    ref={firstFieldRef}
    type="text"
    required
    value={form.name}
    onChange={(e) => setForm({ ...form, name: e.target.value })}
    className={INPUT_CLASS}
  /></div><div><label htmlFor="deal-address" className="block text-sm font-medium text-gray-700">Address</label><input
    id="deal-address"
    type="text"
    required
    value={form.address}
    onChange={(e) => setForm({ ...form, address: e.target.value })}
    className={INPUT_CLASS}
  /></div><div className="grid grid-cols-2 gap-3"><div><label htmlFor="deal-city" className="block text-sm font-medium text-gray-700">City</label><input
    id="deal-city"
    type="text"
    required
    value={form.city}
    onChange={(e) => setForm({ ...form, city: e.target.value })}
    className={INPUT_CLASS}
  /></div><div><label htmlFor="deal-state" className="block text-sm font-medium text-gray-700">State</label><select
    id="deal-state"
    required
    value={form.state}
    onChange={(e) => setForm({ ...form, state: e.target.value })}
    className={INPUT_CLASS}
  ><option value="" disabled>Select…</option>{US_STATES.map((s) => <option key={s}>{s}</option>)}</select></div></div><div className="grid grid-cols-2 gap-3"><div><label htmlFor="deal-zip" className="block text-sm font-medium text-gray-700">Zip Code</label><input
    id="deal-zip"
    type="text"
    inputMode="numeric"
    required
    value={form.zip_code}
    onChange={(e) => setForm({ ...form, zip_code: e.target.value })}
    className={INPUT_CLASS}
  /></div><div><label htmlFor="deal-units" className="block text-sm font-medium text-gray-700">Total Units</label><input
    id="deal-units"
    type="number"
    min="1"
    max="10000000"
    value={form.total_units}
    onChange={(e) => setForm({ ...form, total_units: e.target.value })}
    className={INPUT_CLASS}
  /></div></div>{deal && <label className="block text-sm font-medium text-gray-700">Status
            <select className={INPUT_CLASS} value={form.status} onChange={(e) => setForm({ ...form, status: e.target.value })}><option value="active">Active</option><option value="archived">Archived</option><option value="closed">Closed</option></select></label>}<div className="flex items-center justify-between gap-3 pt-2">{deal ? <button
    type="button"
    disabled={loading}
    onClick={() => setConfirmDelete(true)}
    className="text-sm font-medium text-red-700 hover:underline"
  >Delete deal</button> : <p className="text-xs text-gray-500">Uses the default workbook.</p>}<div className="flex gap-3 whitespace-nowrap"><button type="button" onClick={onClose} disabled={loading} className="px-4 py-2 text-sm text-gray-700 border border-gray-300 rounded-md hover:bg-gray-50 focus:outline-none focus:ring-2 focus:ring-blue-500">Cancel</button><button type="submit" disabled={loading} className="px-4 py-2 text-sm text-white bg-blue-600 rounded-md hover:bg-blue-700 disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-blue-500">{loading ? "Saving…" : deal ? "Save changes" : "Create deal"}</button></div></div></form>{confirmDelete && <Confirm
    title="Delete this deal?"
    onClose={() => setConfirmDelete(false)}
    accept="Delete permanently"
    destructive
    onConfirm={deleteDeal}
  >
          This permanently removes <strong>{deal.name}</strong> and its documents, reviews and model from this workspace. Your saved categories will remain. To keep this deal, change its status to Archived instead.
        </Confirm>}</div></div>;
}
