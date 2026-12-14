import { useRef, useState } from "react";
import { Upload, FileText, Trash2, Download, RotateCcw, CheckCircle2, Loader2, AlertCircle } from "lucide-react";
import { useMutation } from "@tanstack/react-query";
import toast from "react-hot-toast";
import { documentsApi } from "../api/documents";
import client, { download, errorMessage } from "../api/client";
import Confirm from "./Confirm";
const types = {
  t12: ["T12 operating statement", ".xlsx,.xls,.xlsm,.csv,.tsv"],
  rent_roll: ["Rent roll", ".xlsx,.xls,.xlsm,.csv,.tsv,.pdf"],
  om: ["Offering memorandum", ".pdf,.docx,.xlsx,.xls"],
  other: ["Other", ".pdf,.docx,.xlsx,.xls"]
};
export const inProgress = (doc) => ["pending", "processing"].includes(doc.extraction_status);
function Warning({ text }) {
  const [headline, ...rest] = text.trim().split("\n");
  return <div className="mt-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950"><p>{headline}</p>{rest.length > 0 && <details className="mt-1"><summary className="cursor-pointer font-medium">Show details ({rest.length})</summary><p className="mt-2 whitespace-pre-wrap break-words">{rest.join("\n")}</p></details>}</div>;
}
export default function LocalDocuments({ dealId, files, refresh, loading, error, blocked }) {
  const input = useRef();
  const [type, setType] = useState("");
  const [drag, setDrag] = useState(false);
  const [action, setAction] = useState(null);
  const [failure, setFailure] = useState("");
  const mutation = useMutation({
    mutationKey: ["document-write", dealId],
    mutationFn: ({ op, file, id }) => {
      if (op === "remove") return documentsApi.delete(dealId, id);
      if (op === "retry") return client.post(`/deals/${dealId}/documents/${id}/reprocess`);
      return documentsApi.upload(dealId, file, type);
    },
    onSuccess: async (_, { op }) => {
      setFailure("");
      if (op === "upload") setType("");
      if (op === "remove") toast.success("Document removed");
      await refresh();
    },
    onError: (err) => setFailure(errorMessage(err, "Couldn’t update your documents. Please try again."))
  });
  const busy = blocked || mutation.isPending || files.some(inProgress);
  const accept = types[type]?.[1] || "";
  const upload = (list) => {
    setDrag(false);
    if (busy || !list?.length) return;
    if (!type) return setFailure("Choose the document type before adding a file.");
    if (list.length !== 1) return setFailure("Please add one file at a time.");
    const file = list[0];
    if (!accept.split(",").some((ext) => file.name.toLowerCase().endsWith(ext))) {
      return setFailure(`Use ${accept.replaceAll(",", ", ")} for this document type.`);
    }
    setFailure("");
    mutation.mutate({ op: "upload", file });
  };
  return <div className="space-y-5"><section className="sheet p-5"><h2 className="mb-4 text-lg font-semibold">Add a document</h2><label className="block text-sm font-medium">Document type
          <select
    className="field mt-1.5 w-full"
    value={type}
    disabled={busy}
    onChange={(e) => {
      setType(e.target.value);
      setFailure("");
    }}
  ><option value="" disabled>Choose a document type</option>{Object.entries(types).map(([value, [name]]) => <option key={value} value={value}>{name}</option>)}</select></label><div
    onDragOver={(e) => {
      e.preventDefault();
      setDrag(true);
    }}
    onDragLeave={() => setDrag(false)}
    onDrop={(e) => {
      e.preventDefault();
      upload(e.dataTransfer.files);
    }}
  ><button
    disabled={busy || !type}
    onClick={() => input.current.click()}
    className={`mt-4 flex w-full flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-8 text-sm transition-colors ${drag ? "border-teal-600 bg-teal-50" : "border-slate-300 enabled:hover:border-teal-600 enabled:hover:bg-teal-50/40"}`}
  ><Upload size={24} className="mb-3 text-teal-800" /><span className="font-medium">{busy ? files.find((d) => d.processing_detail)?.processing_detail || "Saving this deal…" : type ? "Drop a file here or browse" : "Choose a document type first"}</span>{busy && <span className="mt-1 text-xs text-slate-600">You can work on another deal. Keep the app open until processing finishes.</span>}{accept && <span className="mt-1 text-xs text-slate-600">{accept.replaceAll(",", " · ")}</span>}</button><input
    ref={input}
    className="hidden"
    type="file"
    disabled={busy || !type}
    accept={accept}
    onChange={(e) => {
      upload(e.target.files);
      e.target.value = "";
    }}
  /></div>{(type === "t12" || type === "rent_roll") && <p className="mt-3 text-xs leading-5 text-slate-600">{type === "t12" ? "Use one table with descriptions and 12 consecutive months, or one amount per account and month. Include the year when available." : "Include a unit number, occupancy status and market rent. Floor plan codes and square footage let the app match reviewed plans."}{" "}Save calculated values first. Macros never run.
        </p>}{failure && <p role="alert" className="mt-3 rounded-lg bg-red-50 p-3 text-sm text-red-800">{failure}</p>}</section>{error && <div role="alert" className="sheet p-5">Couldn’t load files. <button className="secondary" onClick={refresh}>Retry</button></div>}{loading && <p role="status">Loading documents…</p>}{files.length > 0 && <section className="sheet"><h2 className="px-5 py-4 font-semibold">Source documents <span className="font-normal text-slate-500">{files.length}</span></h2>{files.map((doc) => {
    const pending = inProgress(doc);
    const failed = doc.extraction_status === "failed";
    const latest = files.find((d) => d.document_type === doc.document_type)?.id === doc.id;
    const status = failed ? "Failed" : pending ? "Processing" : latest ? "Complete" : "Earlier version";
    return <article key={doc.id} className="border-t border-slate-200 px-5 py-4"><div className="flex flex-wrap items-center gap-3"><FileText className="text-slate-500" size={18} /><div className="min-w-40 flex-1"><h3 className="break-words text-sm font-medium">{doc.file_name}</h3><p className="mt-0.5 text-xs text-slate-600">{types[doc.document_type]?.[0]} · {new Date(doc.uploaded_at).toLocaleString()}</p></div><div role="status" className={`flex items-center gap-1.5 text-xs font-medium ${failed ? "text-red-700" : pending ? "text-slate-600" : "text-teal-700"}`}>{failed ? <AlertCircle size={15} /> : pending ? <Loader2 size={15} className="animate-spin" /> : <CheckCircle2 size={15} />}{status}</div><div className="flex items-center"><button
      className="file-action"
      title="Save original"
      aria-label={`Save original ${doc.file_name}`}
      onClick={() => download(`/deals/${dealId}/documents/${doc.id}/content`, doc.file_name).catch((err) => toast.error(errorMessage(err, "Could not save the original.")))}
    ><Download size={17} /></button>{failed && latest && <button
      disabled={busy}
      className="file-action"
      title="Retry processing"
      aria-label={`Retry ${doc.file_name}`}
      onClick={() => mutation.mutate({ op: "retry", id: doc.id })}
    ><RotateCcw size={17} /></button>}<button
      disabled={busy}
      className="file-action hover:text-red-700"
      aria-label={`Remove ${doc.file_name}`}
      title="Remove document"
      onClick={() => setAction(doc)}
    ><Trash2 size={17} /></button></div></div>{doc.extraction_error && <p role="alert" className="mt-3 whitespace-pre-wrap break-words rounded-lg bg-red-50 p-3 text-sm text-red-800">{doc.extraction_error}</p>}{doc.extraction_warning && <Warning text={doc.extraction_warning} />}</article>;
  })}</section>}{action && <Confirm
    title="Remove this document?"
    accept="Remove document"
    destructive
    onClose={() => setAction(null)}
    onConfirm={() => mutation.mutate({ op: "remove", id: action.id })}
  >
        Removing <b>{action.file_name}</b> also removes its extracted data and review. Your saved categories will remain available for future statements.
      </Confirm>}</div>;
}
