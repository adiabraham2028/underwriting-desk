import { useState, useRef, useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { desktop, errorMessage } from "../api/client";
import { useAuth } from "../context/AuthContext";
import { aiApi } from "../api/ai";
import { MessageCircle, X, Send, Trash2, Loader } from "lucide-react";
export default function AIChat() {
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const messagesEndRef = useRef(null);
  const location = useLocation();
  const { workspace } = useAuth();
  const dealMatch = location.pathname.match(/\/deals\/([^/]+)/);
  const dealId = dealMatch ? dealMatch[1] : null;
  useEffect(() => {
    const pane = messagesEndRef.current?.parentNode;
    if (pane) pane.scrollTop = pane.scrollHeight;
  }, [open, history, loading]);
  const handleSend = async () => {
    if (!input.trim() || loading) return;
    const userMessage = { role: "user", content: input.trim() };
    setHistory((h) => [...h, userMessage]);
    setInput("");
    setLoading(true);
    try {
      let response;
      if (!dealId) {
        response = await aiApi.search(userMessage.content);
        const results = Array.isArray(response.data.results) ? response.data.results : [];
        const reply = response.data.explanation || response.data.interpretation || (results.length ? "Matching deals" : "No matching deals found. Try a property name, city or state.");
        setHistory((h) => [...h, { role: "assistant", content: reply, results }]);
      } else {
        response = await aiApi.chat(userMessage.content, dealId, history);
        setHistory((h) => [...h, { role: "assistant", content: response.data.reply }]);
      }
    } catch (err) {
      setHistory((h) => [...h, { role: "assistant", content: errorMessage(err, desktop ? "Couldn’t answer locally. Check the source documents or try a more specific question." : "Could not answer. Please try again.") }]);
    } finally {
      setLoading(false);
    }
  };
  const handleKeyDown = (e) => {
    if (e.key === "Escape") setOpen(false);
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSend();
    }
  };
  return <>{
    /* Toggle button */
  }<button
    aria-label={open ? "Close assistant" : dealId ? "Ask about this deal" : "Search deals"}
    aria-expanded={open}
    onClick={() => setOpen(!open)}
    className="fixed bottom-6 right-6 w-12 h-12 bg-blue-600 text-white rounded-full shadow-lg flex items-center justify-center hover:bg-blue-700 z-50 transition-transform hover:scale-105"
  >{open ? <X className="h-5 w-5" /> : <MessageCircle className="h-5 w-5" />}</button>{
    /* Chat panel */
  }{open && <div className="fixed bottom-20 right-6 w-96 bg-white rounded-xl shadow-2xl border border-gray-200 flex flex-col z-50" style={{ height: "min(520px, calc(100vh - 6rem))", maxWidth: "calc(100vw - 3rem)" }}>{
    /* Header */
  }<div className="flex items-center justify-between px-4 py-3 border-b border-gray-200 bg-blue-600 text-white rounded-t-xl"><div><p className="font-semibold text-sm">{desktop ? "Local assistant" : "AI Assistant"}</p><p className="text-xs text-blue-100">{dealId ? "Deal context active" : "Search mode"}</p></div><div className="flex items-center gap-2"><button
    disabled={loading}
    onClick={() => setHistory([])}
    className="p-1 hover:bg-blue-500 rounded"
    title="Clear chat"
  ><Trash2 className="h-4 w-4" /></button></div></div>{
    /* Messages */
  }<div aria-live="polite" className="flex-1 overflow-y-auto p-4 space-y-3">{history.length === 0 && <div className="text-center text-gray-400 text-sm py-8"><MessageCircle className="h-8 w-8 mx-auto mb-2 opacity-40" /><p className="font-medium text-slate-700">{dealId ? "Ask about this property" : "Find a deal"}</p><p className="mt-2 leading-5">{dealId ? "Try “What is the occupancy?” or “Show me operating expenses.”" : "Search by property name, city or state."}</p>{desktop && <p className="mt-4 text-xs">{workspace?.modelReady ? "Runs on this device. Check key figures against the original files." : "The local model is unavailable. Try a direct lookup from your saved data."}</p>}</div>}{history.map((msg, idx) => <div key={idx} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}><div className={`max-w-[92%] break-words rounded-lg px-3 py-2 text-sm whitespace-pre-wrap ${msg.role === "user" ? "bg-blue-600 text-white" : "bg-gray-100 text-gray-800"}`}>{msg.content}{msg.results?.map((d) => <Link key={d.id} to={`/deals/${d.id}`} className="mt-2 block rounded-lg border border-slate-200 bg-white px-3 py-2 hover:border-teal-600"><strong className="font-medium text-teal-800">{d.name}</strong><span className="block text-xs text-slate-600">{[d.city, d.state].filter(Boolean).join(", ")}{d.total_units ? ` · ${d.total_units} units` : ""}</span></Link>)}</div></div>)}{loading && <div className="flex justify-start"><div className="bg-gray-100 rounded-lg px-3 py-2"><Loader className="h-4 w-4 text-gray-500 animate-spin" /></div></div>}<div ref={messagesEndRef} /></div>{
    /* Input */
  }<div className="flex items-center gap-2 px-3 py-3 border-t border-gray-200"><textarea
    value={input}
    onChange={(e) => setInput(e.target.value)}
    onKeyDown={handleKeyDown}
    aria-label="Message"
    autoFocus
    placeholder={dealId ? "Ask about the deal…" : "Search deals…"}
    rows={1}
    className="flex-1 px-3 py-2 border border-gray-300 rounded-lg text-sm resize-none focus:outline-none focus:ring-blue-500 focus:border-blue-500"
  /><button
    aria-label="Send message"
    onClick={handleSend}
    disabled={!input.trim() || loading}
    className="p-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
  ><Send className="h-4 w-4" /></button></div></div>}</>;
}
