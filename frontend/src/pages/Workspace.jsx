import { useState, useRef } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Download, Search, FileSpreadsheet, Check, BookOpenCheck, HardDrive, Upload } from "lucide-react";
import toast from "react-hot-toast";
import { Link } from "react-router-dom";
import client, { desktop, download, errorMessage, productName } from "../api/client";
import { dealsApi } from "../api/deals";
import { templatesApi } from "../api/templates";
import { knowledgeBaseApi } from "../api/knowledge_base";
import { useAuth } from "../context/AuthContext";
import Confirm from "../components/Confirm";
import WorkbookImport from "../components/WorkbookImport";
async function getLearned() {
  const all = [];
  while (true) {
    const { data } = await client.get("/my/classifications", {
      params: { learned_only: true, skip: all.length, limit: 500 }
    });
    all.push(...data);
    if (data.length < 500) return all;
  }
}
function Entries() {
  const [filter, setFilter] = useState("");
  const [project, setProject] = useState("");
  const [change, setChange] = useState(null);
  const { data: projects = [], isError: projectError } = useQuery({
    queryKey: ["deals", "memory"],
    queryFn: dealsApi.listAll,
    enabled: desktop
  });
  const [candidate, setCandidate] = useState(null);
  const cache = useQueryClient();
  const { data = [], isLoading, isError, refetch } = useQuery({
    queryKey: ["kb-learned"],
    queryFn: getLearned,
    staleTime: 0
  });
  const remove = useMutation({
    mutationFn: (id) => knowledgeBaseApi.delete(id),
    onSuccess: async () => {
      await Promise.all(["kb-learned", "classification-session"].map((key2) => cache.invalidateQueries({ queryKey: [key2] })));
      toast.success("Saved category removed");
    },
    onError: (err) => toast.error(errorMessage(err, "Could not remove this category."))
  });
  const assign = useMutation({
    mutationFn: ({ row, deal_id, scope }) => client.patch("/my/classifications/" + row.id, { deal_id, scope }),
    onSuccess: async () => {
      await Promise.all(["kb-learned", "classification-session"].map((key2) => cache.invalidateQueries({ queryKey: [key2] })));
      toast.success("Saved category updated");
    },
    onError: (err) => toast.error(errorMessage(err, "Could not change this saved category."))
  });
  const key = (row) => JSON.stringify([row.deal_id, row.account_code, row.normalized_line_item]);
  const groups = /* @__PURE__ */ new Map();
  for (const row of data) {
    if (!groups.has(key(row))) groups.set(key(row), /* @__PURE__ */ new Set());
    groups.get(key(row)).add(row.assigned_category);
  }
  const hasConflict = (row) => groups.get(key(row)).size > 1;
  const filtered = data.filter(
    (row) => (!project || (project === "unscoped" ? row.scope === "unscoped" : row.deal_id === project && row.scope !== "unscoped")) && [row.original_line_item, row.account_code, row.assigned_category, row.project_name].some((v) => v?.toLowerCase().includes(filter.trim().toLowerCase()))
  ).sort((a, b) => new Date(b.confirmed_at || b.created_at) - new Date(a.confirmed_at || a.created_at));
  return <><h1>Saved categories</h1><p className="page-note">When you change or confirm a T12 category, the app remembers it for matching rows in future statements on this device.</p>{desktop && <WorkbookImport projects={projects} blocked={remove.isPending || assign.isPending} />}{projectError && <p role="alert" className="mb-3 text-sm text-red-800">Deal list unavailable. Reopen this page to try again.</p>}{desktop && data.some((r) => r.scope === "unscoped") && <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
        Older decisions are paused until you assign them to a deal. <button className="font-semibold underline" onClick={() => {
    setProject("unscoped");
    setFilter("");
  }}>Show unassigned</button></p>}{data.some(hasConflict) && <p className="mb-5 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
        Some matching rows have different saved categories. These will need review on future statements. Forget an outdated choice to resolve a conflict.
      </p>}<section className="sheet overflow-hidden"><div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4"><h2 className="font-semibold">Your decisions <span className="ml-1 font-normal text-slate-500">{isLoading || isError ? "" : data.length}</span></h2>{desktop && <select className="field max-w-56" aria-label="Filter saved categories by deal" value={project} onChange={(e) => setProject(e.target.value)}><option value="">All deals</option><option value="unscoped">Unassigned</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select>}<label className="relative"><Search size={16} className="absolute left-3 top-3 text-slate-400" /><input
    className="field w-80 max-w-full pl-9"
    type="search"
    aria-label="Search saved categories"
    placeholder="Search line item, code or category"
    value={filter}
    onChange={(e) => setFilter(e.target.value)}
  /></label></div>{isLoading ? <p className="p-6">Loading saved categories…</p> : isError ? <p className="p-6">Couldn’t load your categories. <button className="secondary" onClick={() => refetch()}>Try again</button></p> : filtered.length === 0 ? <div className="border-t border-slate-200 px-6 py-16 text-center"><BookOpenCheck size={32} className="mx-auto mb-4 text-teal-700" /><h2 className="font-semibold">{data.length ? "No matching categories" : "Your first T12 decision will appear here"}</h2>{data.length ? <button className="mt-2 text-sm text-teal-700" onClick={() => {
    setFilter("");
    setProject("");
  }}>Clear filters</button> : <Link className="secondary mt-5" to="/">Go to deals</Link>}</div> : <div className="overflow-x-auto"><table className="workspace-table"><thead><tr><th>Line item</th><th>Account code</th><th>Category</th>{desktop && <th>Use in</th>}<th>Last confirmed</th><th /></tr></thead><tbody>{filtered.map((row) => <tr key={row.id}><td className="font-medium">{row.original_line_item}{hasConflict(row) && <span className="ml-2 rounded bg-amber-100 px-1.5 py-1 text-xs font-medium text-amber-900">Conflict</span>}</td><td className="font-mono text-xs">{row.account_code || "—"}</td><td>{row.assigned_category}</td>{desktop && <td title={row.context || ""}><div className="font-medium">{row.scope === "unscoped" ? "Unassigned" : row.project_name || "Archived source"}</div><div className="text-xs text-slate-600">{row.scope === "compatible" ? "Also matching layouts" : row.scope === "project" ? "This deal only" : "Paused"}</div><button
    className="text-xs font-medium text-teal-800 underline"
    disabled={assign.isPending || remove.isPending || !projects.length}
    onClick={() => setChange({ row, deal_id: projects.find((p) => p.id === row.deal_id)?.id || projects[0].id, scope: row.scope === "compatible" ? "compatible" : "project" })}
  >{row.scope === "unscoped" ? "Assign" : "Change"}</button></td>}<td>{new Date(row.confirmed_at || row.created_at).toLocaleDateString()}</td><td><button
    className="text-sm font-medium text-red-700 hover:underline"
    disabled={remove.isPending}
    aria-label={`Forget ${row.original_line_item}`}
    onClick={() => setCandidate(row)}
  >Forget</button></td></tr>)}</tbody></table></div>}</section>{change && <Confirm title="Where should this category apply?" accept="Save choice" onClose={() => setChange(null)} onConfirm={() => assign.mutate(change)}><strong>{change.row.original_line_item} → {change.row.assigned_category}</strong><label className="mt-3 block">Deal<select
    className="field mt-1 block w-full"
    value={change.deal_id}
    onChange={(e) => setChange({ ...change, deal_id: e.target.value, scope: "project" })}
  >{projects.map((p) => <option value={p.id} key={p.id}>{p.name} · {p.address || p.city || p.id.slice(0, 8)}</option>)}</select></label><label className="my-3 flex items-start gap-2"><input
    className="mt-1 accent-teal-800"
    type="checkbox"
    checked={change.scope === "compatible"}
    onChange={(e) => setChange({ ...change, scope: e.target.checked ? "compatible" : "project" })}
  />Also use on matching layouts in other deals</label>
        The rule moves to this deal. Rows without a matching T12 account stay here. Existing statements stay unchanged.
      </Confirm>}{candidate && <Confirm
    title="Forget this category?"
    accept="Forget"
    destructive
    onClose={() => setCandidate(null)}
    onConfirm={() => remove.mutate(candidate.id)}
  >
        Future imports will stop using your saved choice of <b>{candidate.assigned_category}</b> for {candidate.original_line_item}. Existing statements will stay unchanged.
      </Confirm>}</>;
}
function Templates() {
  const [name, setName] = useState("");
  const [file, setFile] = useState(null);
  const fileInput = useRef();
  const [candidate, setCandidate] = useState(null);
  const cache = useQueryClient();
  const { data: templates = [], isError, isLoading, refetch } = useQuery({
    queryKey: ["templates"],
    queryFn: () => templatesApi.list().then((r) => r.data)
  });
  const upload = useMutation({
    mutationFn: () => templatesApi.upload(file, name.trim()),
    onSuccess: async () => {
      setName("");
      setFile(null);
      if (fileInput.current) fileInput.current.value = "";
      await refetch();
      toast.success("Template added. Choose Make default to use it for new deals.");
    },
    onError: (err) => toast.error(errorMessage(err, "Could not import the template."))
  });
  const select = useMutation({
    mutationFn: (id) => templatesApi.setDefault(id),
    onSuccess: async () => {
      await Promise.all([refetch(), cache.invalidateQueries({ queryKey: ["deal"] })]);
      toast.success("New deals will use this workbook");
    },
    onError: (err) => toast.error(errorMessage(err, "Could not update the default template."))
  });
  return <><h1>Workbook templates</h1><p className="page-note">New deals use the default Excel template. Existing deals keep their workbook until you choose to migrate them.</p><section className="sheet overflow-x-auto">{isLoading ? <p className="p-6">Loading templates…</p> : isError ? <p className="p-6">Couldn’t load templates. <button className="secondary" onClick={() => refetch()}>Try again</button></p> : <table className="workspace-table"><thead><tr><th>Template</th><th>Version</th><th>Added</th><th /></tr></thead><tbody>{templates.map((t) => <tr key={t.id}><td><span className="flex items-center gap-2 font-medium"><FileSpreadsheet size={18} className="text-teal-700" />{t.name}</span></td><td>v{t.version}</td><td>{new Date(t.created_at).toLocaleDateString()}</td><td>{t.is_default ? <span className="flex items-center gap-1.5 font-medium text-teal-700"><Check size={16} /> Default</span> : <button disabled={select.isPending || upload.isPending} className="secondary" onClick={() => setCandidate(t)}>Make default</button>}</td></tr>)}</tbody></table>}</section><form className="sheet mt-6 p-6" onSubmit={(e) => {
    e.preventDefault();
    if (name.trim() && file) upload.mutate();
  }}><h2 className="text-lg font-semibold">Add a workbook</h2><p className="mt-1 text-sm text-slate-600">Use an .xlsx or .xlsm workbook with the standard T12 and Rent Roll layout. Review the exported cells before relying on a new template.</p><div className="mt-5 flex flex-wrap items-end gap-4"><label className="flex flex-1 flex-col gap-2 text-sm font-medium">Name
            <input required className="field min-w-40" disabled={upload.isPending} value={name} onChange={(e) => setName(e.target.value)} /></label><label className="flex flex-1 flex-col gap-2 text-sm font-medium">Workbook
            <input
    required
    ref={fileInput}
    type="file"
    accept=".xlsm,.xlsx"
    disabled={upload.isPending}
    className="field min-w-56 max-w-full py-1.5 file:mr-2 file:rounded file:border-0 file:bg-slate-100 file:px-2 file:py-1"
    onChange={(e) => {
      const chosen = e.target.files[0];
      setFile(chosen || null);
      if (chosen && !name) setName(chosen.name.replace(/\.xls[mx]$/i, ""));
    }}
  /></label><button className="primary" type="submit" disabled={!name.trim() || !file || upload.isPending}><Upload size={16} />{upload.isPending ? "Adding…" : "Add template"}</button></div></form>{candidate && <Confirm
    title="Change default template?"
    accept="Make default"
    onClose={() => setCandidate(null)}
    onConfirm={() => select.mutate(candidate.id)}
  >New deals will use {candidate.name} v{candidate.version}.</Confirm>}</>;
}
function Backup() {
  const { workspace } = useAuth();
  const backup = useMutation({
    mutationFn: () => download("/desktop/backup", `${productName}-${(/* @__PURE__ */ new Date()).toISOString().slice(0, 10)}.sqlite3`),
    onError: (err) => toast.error(errorMessage(err, "Backup failed. Please try again."))
  });
  return <><h1>Local workspace</h1><p className="page-note">Deals, documents and saved categories stay on this computer. There is no cloud sync.</p><section className="sheet p-6"><h2 className="flex items-center gap-2 text-lg font-semibold"><HardDrive size={20} className="text-teal-700" /> Back up your workspace</h2><p className="mb-5 mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">
          Save a copy of your local database, including the original files. The backup contains sensitive deal data. Keep it in a secure location.
        </p><button className="primary" disabled={backup.isPending} onClick={() => backup.mutate()}><Download size={16} />{backup.isPending ? "Preparing backup…" : "Download backup"}</button>{backup.isSuccess && <p role="status" className="mt-3 text-sm text-slate-600">Check your chosen folder to verify the backup was saved.</p>}<details className="mt-6 border-t border-slate-200 pt-4 text-sm text-slate-700"><summary className="cursor-pointer font-medium">How to restore a backup</summary><ol className="ml-5 mt-3 list-decimal space-y-2 leading-6"><li>Note the workspace folder below. Close {productName} completely.</li><li>Rename the existing Data folder to keep your current work safe. Create a new Data folder in its place.</li><li>Copy your backup into the new folder and rename the file <code>underwriting.sqlite3</code>. Reopen the app and verify your deals.</li></ol><p className="mt-3 break-words font-mono text-xs">{workspace?.dataDir || (navigator.platform.startsWith("Win") ? "%LOCALAPPDATA%\\" + productName + "\\Data" : "~/Library/Application Support/" + productName + "/Data")}</p></details></section><p className="mt-4 text-sm text-slate-600">{productName} {workspace?.version} · {workspace?.modelReady ? "Local model ready" : "Local model unavailable"}</p></>;
}
export default function Workspace({ section }) {
  return <main className="mx-auto max-w-5xl px-4 py-9">{section === "categories" ? <Entries /> : section === "templates" ? <Templates /> : <Backup />}</main>;
}
