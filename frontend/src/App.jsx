import { lazy, Suspense } from "react";
import { desktop, productName } from "./api/client";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./context/AuthContext";
import { DealProvider } from "./context/DealContext";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import StateMap from "./pages/StateMap";
import DealDetail from "./pages/DealDetail";
import ModelEditor from "./pages/ModelEditor";
import DealComparison from "./pages/DealComparison";
import Admin from "./pages/Admin";
import ClassificationReview from "./pages/ClassificationReview";
import Desc1Review from "./pages/Desc1Review";
import ClientTemplate from "./pages/ClientTemplate";
import IncExpVar from "./pages/IncExpVar";
import Workspace from "./pages/Workspace";
import DesktopNav from "./components/DesktopNav";
import Navbar from "./components/Navbar";
import AIChat from "./components/AIChat";
const PortfolioMap = desktop ? null : lazy(() => import("./pages/PortfolioMap"));
function Chat() {
  const deal = useLocation().pathname.match(/^\/deals\/([^/]+)/)?.[1];
  return <AIChat key={deal || "portfolio"} />;
}
function ProtectedRoute({ children, adminOnly = false }) {
  const { isAuthenticated, isLoading, currentUser, retry } = useAuth();
  if (isLoading) {
    return <div className="flex items-center justify-center min-h-screen"><div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-600" /></div>;
  }
  if (!isAuthenticated) {
    if (desktop) return <main className="flex min-h-screen flex-col items-center justify-center gap-4"><h1 className="text-2xl font-semibold">Couldn’t open your local workspace</h1><p>Try again, or close and reopen {productName}.</p><button className="primary" onClick={retry}>Try again</button></main>;
    return <Navigate to="/login" replace />;
  }
  if (adminOnly && currentUser?.role !== "admin") {
    return <Navigate to="/" replace />;
  }
  return children;
}
export default function App() {
  return <BrowserRouter><DealProvider><Routes><Route path="/login" element={desktop ? <Navigate to="/" replace /> : <Login />} /><Route
    path="/*"
    element={<ProtectedRoute><div className="min-h-screen bg-gray-50">{desktop ? <DesktopNav /> : <Navbar />}<Routes><Route path="/" element={<Dashboard />} /><Route path="/map" element={desktop ? <StateMap /> : <Suspense fallback={<p>Loading map…</p>}><PortfolioMap /></Suspense>} /><Route path="/deals/:id" element={<DealDetail />} /><Route path="/deals/:id/model" element={desktop ? <DealDetail /> : <ModelEditor />} />{desktop && <Route path="/workspace" element={<Workspace />} />}{desktop && <Route path="/categories" element={<Workspace section="categories" />} />}<Route path="/deals/:id/classify" element={<ClassificationReview />} /><Route path="/deals/:id/rent-roll/desc1" element={<Desc1Review />} /><Route path="/deals/:id/inc-exp-var" element={<IncExpVar />} /><Route path="/deals/:id/comparison" element={<IncExpVar />} /><Route path="/compare" element={<DealComparison />} /><Route
      path="/admin"
      element={<ProtectedRoute adminOnly>{desktop ? <Workspace section="templates" /> : <Admin />}</ProtectedRoute>}
    /><Route
      path="/admin/template"
      element={<ProtectedRoute adminOnly>{desktop ? <Navigate to="/admin" replace /> : <ClientTemplate />}</ProtectedRoute>}
    /><Route path="*" element={<Navigate to="/" replace />} /></Routes><Chat /></div></ProtectedRoute>}
  /></Routes></DealProvider></BrowserRouter>;
}
