import React from "react";
import ReactDOM from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Toaster } from "react-hot-toast";
import App from "./App";
import { AuthProvider } from "./context/AuthContext";
import { desktop, productName } from "./api/client";
import "./index.css";
if (desktop) {
  document.documentElement.classList.add("desktop");
  document.title = productName;
  window.addEventListener("dragover", (event) => event.preventDefault());
  window.addEventListener("drop", (event) => event.preventDefault());
}
const queryClient = new QueryClient({
  defaultOptions: {
    // Local HTTP works with the laptop in airplane mode.
    mutations: { networkMode: desktop ? "always" : "online" },
    queries: {
      networkMode: desktop ? "always" : "online",
      retry: 1,
      staleTime: 3e4
    }
  }
});
ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode><QueryClientProvider client={queryClient}><AuthProvider><App /><Toaster position="top-right" /></AuthProvider></QueryClientProvider></React.StrictMode>
);
