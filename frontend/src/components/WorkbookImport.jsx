import { useEffect, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileSpreadsheet, Search, X } from "lucide-react";
import toast from "react-hot-toast";
import client, { errorMessage } from "../api/client";
import Confirm from "./Confirm";
function send(file, selection, project, scope) {
  const body = new FormData();
  body.append("file", file);
  body.append("deal_id", project.id);
  body.append("scope", scope);
  if (selection) body.append("selection", JSON.stringify(selection));
  const action = selection ? "import-workbook" : "preview-workbook";
  return client.post("/my/classifications/" + action, body).then((r) => r.data);
}
const labels = { new: "New", same: "Already saved", conflict: "Conflict" };
function ReviewWorkbook({ file, project, preview, onClose, onSaved }) {
  const dialog = useRef(null);
  const scroll = useRef(null);
  const [filter, setFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(/* @__PURE__ */ new Set());
  const [confirm, setConfirm] = useState(false);
  const save = useMutation({
    mutationFn: (rows2) => send(file, rows2, project, preview.scope),
    onSuccess: onSaved
  });
  useEffect(() => {
    const el = dialog.current;
    el.showModal();
    return () => el.close();
  }, []);
  useEffect(() => {
    scroll.current.scrollTop = 0;
  }, [filter, query]);
  const rows = preview.rows;
  const term = query.trim().toLowerCase();
  const matches = rows.filter((r) => {
    if (filter === "selected" ? !selected.has(r.row) : filter !== "all" && filter !== r.status) return false;
    return [r.row, r.name, r.category, ...r.previous].join(" ").toLowerCase().includes(term);
  });
  const addable = matches.filter((r) => r.status === "new" && !selected.has(r.row));
  const conflicts = rows.filter((r) => r.status === "conflict" && selected.has(r.row));
  const hidden = selected.size - matches.filter((r) => selected.has(r.row)).length;
  const toggle = (number) => setSelected((old) => {
    const next = new Set(old);
    if (next.has(number)) next.delete(number);
    else next.add(number);
    return next;
  });
  return <dialog
    aria-labelledby="workbook-preview-title"
    ref={dialog}
    onCancel={(event) => {
      event.preventDefault();
      if (!save.isPending && !confirm) onClose();
    }}
    className="m-auto h-[89vh] w-[94vw] max-w-6xl rounded-2xl p-0 text-slate-900 shadow-xl backdrop:bg-slate-950/50"
  ><div className="flex h-full flex-col"><div className="flex items-start justify-between gap-3 px-5 pb-2 pt-4"><div className="min-w-0"><h2 id="workbook-preview-title" className="text-xl font-semibold">Review workbook categories</h2><p className="truncate text-sm text-slate-600" title={file.name}>{file.name} · Sheet {preview.sheet} · {rows.length} {rows.length === 1 ? "row" : "rows"} · {preview.skipped} skipped</p></div><button className="file-action" aria-label="Close preview" disabled={save.isPending} onClick={onClose}><X size={19} /></button></div><p className="mx-5 rounded-lg bg-slate-100 px-3 py-2 text-sm leading-5 text-slate-700"><strong>{project.name}</strong> · {preview.scope === "compatible" ? "Only rows matched to this T12 can transfer to other deals with the same layout." : "All selections stay with this deal."} Existing statements stay unchanged. Select replacements individually.
        </p><div className="flex flex-wrap items-center gap-2 px-5 py-3"><label className="relative min-w-52 flex-1"><Search className="absolute left-3 top-3 text-slate-400" size={16} /><input
    type="search"
    aria-label="Search workbook rows"
    className="field w-full pl-9"
    placeholder="Search by row, name or category"
    value={query}
    onChange={(e) => setQuery(e.target.value)}
  /></label><select className="field" aria-label="Filter workbook rows" value={filter} onChange={(e) => setFilter(e.target.value)}><option value="all">All rows ({rows.length})</option>{Object.entries(labels).map(([status, label]) => <option key={status} value={status}>{label} ({rows.filter((r) => r.status === status).length})</option>)}<option value="selected">Selected ({selected.size})</option></select><button
    className="secondary"
    disabled={!addable.length || save.isPending}
    onClick={() => setSelected((old) => /* @__PURE__ */ new Set([...old, ...addable.map((r) => r.row)]))}
  >
            Select visible new ({addable.length})
          </button><button className="secondary" disabled={!selected.size || save.isPending} onClick={() => setSelected(/* @__PURE__ */ new Set())}>Clear selection</button></div><div ref={scroll} tabIndex={0} aria-label="Workbook rows" role="region" className="min-h-0 flex-1 overflow-auto border-y border-slate-200"><table className="workspace-table"><thead className="sticky top-0 z-10"><tr><th>Save</th><th>Row</th><th>Line item</th><th>Workbook category</th><th>Previously saved</th><th>Status</th></tr></thead><tbody>{matches.map((r) => {
    const changed = r.status === "conflict";
    const eligible = changed || r.status === "new";
    const checked = selected.has(r.row);
    return <tr key={r.row} className={checked ? changed ? "bg-amber-50" : "bg-teal-50" : ""}><td style={{ paddingBlock: 0 }}><label className="flex min-h-10 items-center"><input
      type="checkbox"
      aria-label={`${changed ? "Replace" : "Save"} category for row ${r.row} ${r.name}`}
      className="h-4 w-4 accent-teal-800"
      disabled={!eligible || save.isPending}
      checked={checked}
      onChange={() => toggle(r.row)}
    /></label></td><td style={{ paddingBlock: 5 }} className="text-slate-600">{r.row}</td><td style={{ paddingBlock: 5 }} className="max-w-xs break-words font-medium">{r.name}<span className="block text-xs font-normal text-slate-600">{r.scope === "compatible" ? "Matching layouts" : "This deal only"}</span></td><td style={{ paddingBlock: 5 }}>{r.category}</td><td style={{ paddingBlock: 5 }}>{r.previous.join(", ") || "—"}</td><td style={{ paddingBlock: 5 }} className={changed ? "font-medium text-amber-900" : "text-slate-600"}>{checked && changed ? "Replace" : labels[r.status]}</td></tr>;
  })}{!matches.length && <tr><td colSpan={6} className="text-center text-slate-600">{rows.length ? "No rows match the current filters." : "No usable category mappings found. Try another reviewed workbook."}</td></tr>}</tbody></table></div>{save.isError && <p role="alert" className="bg-red-50 px-5 py-2 text-sm text-red-900">{errorMessage(save.error, "Could not import the selected categories. Preview the workbook again.")}</p>}<div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4"><div role="status" className="text-sm text-slate-700"><strong>{selected.size} selected</strong> · {conflicts.length} {conflicts.length === 1 ? "replacement" : "replacements"}{hidden ? ` · ${hidden} hidden by filters` : ""}</div><div className="flex gap-2"><button className="secondary" onClick={onClose} disabled={save.isPending}>Cancel</button><button className="primary" onClick={() => setConfirm(true)} disabled={!selected.size || save.isPending}>{save.isPending ? "Saving…" : "Import selected"}</button></div></div></div>{confirm && <Confirm
    title="Save selected categories?"
    accept={`Save ${selected.size} ${selected.size === 1 ? "row" : "rows"}`}
    onClose={() => setConfirm(false)}
    onConfirm={() => save.mutate(rows.filter((r) => selected.has(r.row) && r.status !== "same").map((r) => r.row))}
  ><p>Save {selected.size - conflicts.length} new {selected.size - conflicts.length === 1 ? "name" : "names"} and replace {conflicts.length} saved {conflicts.length === 1 ? "category" : "categories"} for {project.name}{preview.scope === "compatible" ? " and compatible statements where indicated" : " only"}.</p>{hidden > 0 && <p className="mt-2 font-medium">{hidden} selected {hidden === 1 ? "row is" : "rows are"} hidden by filters.</p>}{conflicts.length > 0 && <ul className="mt-3 max-h-40 overflow-y-auto rounded-md bg-amber-50 p-3 text-amber-950">{conflicts.map((r) => <li key={r.row}>Row {r.row} · {r.name} · {r.previous.join(", ")} → {r.category}</li>)}</ul>}</Confirm>}</dialog>;
}
export default function WorkbookImport({ blocked, projects }) {
  const cache = useQueryClient();
  const [file, setFile] = useState(null);
  const fileInput = useRef(null);
  const [target, setTarget] = useState("");
  const [share, setShare] = useState(false);
  const project = projects.find((p) => p.id === target);
  const preview = useMutation({ mutationFn: () => send(file, null, project, share ? "compatible" : "project") });
  const valid = file && /\.xls[mx]$/i.test(file.name);
  const onSaved = async ({ imported }) => {
    preview.reset();
    setFile(null);
    if (fileInput.current) fileInput.current.value = "";
    toast.success(`Saved ${imported} ${imported === 1 ? "category" : "categories"} for future statements`);
    await Promise.all(["kb-learned", "classification-session"].map((key) => cache.invalidateQueries({ queryKey: [key] })));
  };
  return <section className="sheet mb-5 px-5 py-4"><h2 className="flex items-center gap-2 font-semibold"><FileSpreadsheet size={18} className="text-teal-700" />Learn from a reviewed workbook</h2><p className="mb-3 mt-1 text-sm text-slate-600">Choose a completed .xlsx or .xlsm model. Preview its T12 categories locally, then select the names to remember.</p><div className="mb-3 flex flex-wrap items-center gap-3 text-sm"><select
    className="field max-w-full"
    aria-label="Deal for workbook"
    value={target}
    disabled={preview.isPending}
    onChange={(e) => {
      setTarget(e.target.value);
      setShare(false);
      preview.reset();
    }}
  ><option value="">{projects.length ? "Choose a deal" : "Create a deal before importing"}</option>{projects.map((p) => <option key={p.id} value={p.id}>{p.name} · {p.address || p.city || p.id.slice(0, 8)}</option>)}</select><label className="flex items-center gap-2"><input
    type="checkbox"
    className="accent-teal-800"
    checked={share}
    disabled={!project || preview.isPending}
    onChange={(e) => {
      setShare(e.target.checked);
      preview.reset();
    }}
  />
          Also use matching accounts on compatible layouts</label></div><div className="flex flex-wrap items-center gap-3"><input
    ref={fileInput}
    type="file"
    aria-label="Reviewed Excel workbook"
    accept=".xlsx,.xlsm"
    className="field min-w-56 max-w-full flex-1 file:mr-3 file:rounded file:border-0 file:bg-slate-100 file:px-2 file:py-1"
    disabled={preview.isPending}
    onChange={(event) => {
      preview.reset();
      setFile(event.target.files[0] || null);
    }}
  /><button className="secondary" disabled={!project || !valid || preview.isPending || blocked} onClick={() => preview.mutate()}>{preview.isPending ? "Reading workbook…" : "Preview categories"}</button></div>{file && !valid && <p role="alert" className="mt-2 text-sm text-red-800">Choose an .xlsx or .xlsm workbook.</p>}{preview.isError && <p role="alert" className="mt-2 text-sm text-red-800">{errorMessage(preview.error, "Could not preview that workbook. Check its T12 sheet and try again.")}</p>}{preview.isSuccess && project && <ReviewWorkbook project={project} file={file} preview={preview.data} onClose={() => preview.reset()} onSaved={onSaved} />}</section>;
}
