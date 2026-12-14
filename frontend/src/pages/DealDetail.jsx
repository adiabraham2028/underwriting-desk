import toast from "react-hot-toast";
import { useState, useEffect, useRef } from "react";
import { useParams, useNavigate, useLocation, Link } from "react-router-dom";
import { useQuery, useQueryClient, useIsMutating } from "@tanstack/react-query";
import { desktop } from "../api/client";
import { documentsApi } from "../api/documents";
import { invalidateDeal } from "../api/review";
import { CreateDealModal } from "./Dashboard";
import LocalDocuments, { inProgress } from "../components/LocalDocuments";
import { dealsApi } from "../api/deals";
import { classificationApi } from "../api/classification";
import DocumentUploader from "../components/DocumentUploader";
import FlagsPanel from "../components/FlagsPanel";
import ModelReview from "../components/ModelReview";
import TemplateOutdatedBanner from "../components/TemplateOutdatedBanner";
import { ArrowLeft, Pencil, FileText, BarChart2, Flag, ClipboardCheck, TrendingUp, Building2 } from "lucide-react";
export default function DealDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const location = useLocation();
  const [tab, chooseTab] = useState("documents");
  const [edit, setEdit] = useState(false);
  const activeTab = !desktop ? tab : location.pathname.endsWith("/model") ? "model" : location.hash === "#flags" ? "flags" : "documents";
  const setActiveTab = (value) => {
    if (!desktop) return chooseTab(value);
    const suffix = { documents: "", flags: "#flags", model: "/model", comparison: "/inc-exp-var" };
    navigate(`/deals/${id}${suffix[value]}`);
  };
  const files = useQuery({
    queryKey: ["documents", id],
    queryFn: () => documentsApi.list(id).then((r) => r.data),
    enabled: desktop,
    staleTime: 0,
    refetchInterval: (q) => q.state.data?.some(inProgress) ? 1500 : false
  });
  const processing = files.data?.some(inProgress);
  const lastStatus = useRef(null);
  const refresh = async () => {
    await files.refetch();
    await invalidateDeal(queryClient, id);
  };
  useEffect(() => {
    if (!desktop || !files.data) return;
    const signature = files.data.map((d) => [d.id, d.extraction_status].join(":")).join(",");
    if (lastStatus.current !== signature) {
      lastStatus.current = signature;
      if (!processing) invalidateDeal(queryClient, id);
    }
  }, [files.data, processing, id, queryClient]);
  const editing = useIsMutating({ mutationKey: ["classification-edit", id] }) > 0;
  const writing = useIsMutating({ mutationKey: ["document-write", id] }) > 0;
  const busy = processing || writing;
  const reviewFlags = () => {
    queryClient.invalidateQueries({ queryKey: ["flags", id] });
    queryClient.invalidateQueries({ queryKey: ["deals"] });
  };
  const { data: deal, isLoading } = useQuery({
    queryKey: ["deal", id],
    queryFn: () => dealsApi.get(id).then((r) => r.data)
  });
  const { data: flags = [], isError: flagError } = useQuery({
    queryKey: ["flags", id],
    queryFn: () => dealsApi.getFlags(id).then((r) => r.data)
  });
  const { data: classificationSession, isError: sessionError } = useQuery({
    queryKey: ["classification-session", id],
    queryFn: () => classificationApi.getSession(id).then((r) => r.data).catch((err) => {
      if (err.response?.status === 404) return null;
      throw err;
    }),
    retry: false
  });
  if (isLoading) {
    return <div className="flex items-center justify-center h-64"><div className="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600" /></div>;
  }
  if (!deal) return <div className="p-6 text-red-500">Deal not found</div>;
  const hasRentRoll = files.data?.some((d) => d.document_type === "rent_roll" && d.extraction_status === "complete");
  const hasPendingClassification = classificationSession && !busy && (classificationSession.status === "pending_review" || classificationSession.status === "approved");
  const tabs = [
    { id: "documents", label: "Documents", icon: FileText },
    { id: "model", label: desktop ? "Model & exports" : "Model", icon: BarChart2 },
    { id: "flags", label: `Flags (${flags.filter((f) => !f.resolved).length})`, icon: Flag },
    { id: "comparison", label: "Comparison", icon: TrendingUp }
  ];
  return <div className="deal-page max-w-7xl mx-auto px-4 py-6">{edit && <CreateDealModal deal={deal} onClose={() => setEdit(false)} onDeleted={() => {
    queryClient.invalidateQueries({ queryKey: ["deals"] });
    queryClient.invalidateQueries({ queryKey: ["expense-comps"] });
    queryClient.invalidateQueries({ queryKey: ["kb-learned"] });
    navigate("/", { replace: true });
  }} onCreated={() => {
    setEdit(false);
    invalidateDeal(queryClient, id);
  }} />}{
    /* Header */
  }<div className="flex flex-wrap items-center gap-3 mb-4"><button aria-label="Back to deals" onClick={() => navigate("/")} className="p-1.5 hover:bg-gray-100 rounded-md"><ArrowLeft className="h-5 w-5 text-gray-600" /></button><div className="flex-1"><h1 className="text-2xl font-bold text-gray-900">{deal.name}</h1><p className="text-sm text-gray-500">{deal.address}, {deal.city}, {deal.state} {deal.zip_code}</p></div><div className="flex flex-wrap items-center gap-2">{desktop && <button className="secondary" disabled={busy || editing} onClick={() => setEdit(true)}><Pencil size={15} />Edit deal</button>}{desktop && classificationSession?.status === "applied" && !busy && <Link className="secondary" to={`/deals/${id}/classify`}><ClipboardCheck size={16} /> T12 categories</Link>}{(!desktop || hasRentRoll && !busy) && <button
    onClick={() => navigate(`/deals/${id}/rent-roll/desc1`)}
    className="flex items-center gap-2 px-3 py-1.5 text-sm border border-gray-300 text-gray-700 rounded-md hover:bg-gray-50"
  ><Building2 className="h-4 w-4" />
            Floor Plan Mapping
          </button>}<span className={`px-3 py-1 rounded-full text-sm font-medium ${deal.status === "active" ? "bg-green-100 text-green-800" : deal.status === "archived" ? "bg-gray-100 text-gray-700" : "bg-blue-100 text-blue-800"}`}>{deal.status}</span></div></div>{deal.template_outdated && <TemplateOutdatedBanner
    dealId={id}
    onMigrated={() => queryClient.invalidateQueries({ queryKey: ["deal", id] })}
    onDismiss={() => dealsApi.update(id, { template_outdated: false }).then(() => queryClient.invalidateQueries({ queryKey: ["deal", id] })).catch(() => toast.error("Could not dismiss the template update."))}
  />}{(sessionError || flagError) && <p role="alert" className="mb-4 rounded-lg bg-red-50 p-4 text-sm text-red-800">
        Couldn’t load all deal details. <button className="underline" onClick={() => invalidateDeal(queryClient, id)}>Try again</button></p>}{desktop && !busy && files.data?.some((d) => d.is_latest && d.extraction_status === "failed") && <p className="mb-4 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          A recent document failed to process. The model may show an earlier version. <button className="underline" onClick={() => setActiveTab("documents")}>Check documents</button></p>}{
    /* Classification pending banner */
  }{hasPendingClassification && <div className="review-banner mb-4 bg-amber-50 border border-amber-200 rounded-lg p-4 flex flex-wrap gap-2 items-center justify-between"><div className="flex items-center gap-3"><ClipboardCheck className="h-5 w-5 text-amber-600 flex-shrink-0" /><div><p className="text-sm font-medium text-amber-900">Review T12 categories</p><p className="text-xs text-amber-700">{classificationSession.needs_review} to check · {classificationSession.total_line_items} total rows
              </p></div></div><button
    onClick={() => navigate(`/deals/${id}/classify`)}
    className="flex items-center gap-2 px-4 py-2 bg-amber-800 text-white text-sm rounded-md hover:bg-amber-900"
  ><ClipboardCheck className="h-4 w-4" />
            Review Classifications
          </button></div>}{
    /* Tabs */
  }<div className="border-b border-gray-200 mb-6"><nav className="flex gap-6 overflow-x-auto whitespace-nowrap">{tabs.map((tab2) => <button
    key={tab2.id}
    onClick={() => setActiveTab(tab2.id)}
    className={`flex items-center gap-2 py-3 text-sm font-medium border-b-2 -mb-px transition-colors ${activeTab === tab2.id ? "border-blue-600 text-blue-600" : "border-transparent text-gray-500 hover:text-gray-700"}`}
  ><tab2.icon className="h-4 w-4" />{tab2.label}</button>)}</nav></div>{
    /* Tab content */
  }{activeTab === "documents" && <div className="grid grid-cols-1 lg:grid-cols-3 gap-6"><div className="lg:col-span-2">{desktop ? <LocalDocuments
    dealId={id}
    files={files.data || []}
    refresh={refresh}
    loading={files.isLoading}
    error={files.isError}
    blocked={editing}
  /> : <DocumentUploader dealId={id} onUploaded={reviewFlags} />}</div><div className={desktop ? "sheet self-start" : ""}><FlagsPanel dealId={id} flags={flags} onResolved={() => reviewFlags()} compact /></div></div>}{activeTab === "flags" && <section className="sheet p-5"><FlagsPanel dealId={id} flags={flags} onResolved={reviewFlags} /></section>}{desktop && activeTab === "model" && busy && <p role="status" className="sheet p-6 text-sm">Processing your documents. The model will refresh when processing finishes.</p>}{activeTab === "model" && !busy && <div className="model-frame min-h-[360px] h-[calc(100vh-17rem)] border border-gray-200 bg-white rounded-lg overflow-hidden"><ModelReview
    dealId={id}
    deal={deal}
    flags={flags}
    onFlagResolved={() => reviewFlags()}
  /></div>}{activeTab === "comparison" && <div className="text-center py-12 text-gray-500"><TrendingUp className="h-10 w-10 mx-auto mb-3 text-gray-300" /><p className="font-medium">Open full comparison view</p><p className="text-sm mt-1">The comparison grid needs more space to display properly.</p><button
    onClick={() => navigate(`/deals/${id}/inc-exp-var`)}
    className="mt-4 inline-flex items-center gap-2 px-4 py-2 bg-blue-600 text-white text-sm rounded-md hover:bg-blue-700"
  ><TrendingUp className="h-4 w-4" />
            Open Inc-Exp Var Comparison
          </button></div>}</div>;
}
