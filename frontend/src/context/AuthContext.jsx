import { createContext, useContext, useState, useEffect, useCallback } from "react";
import client, { desktop, openWorkspace } from "../api/client";
const AuthContext = createContext(null);
export function AuthProvider({ children }) {
  const [currentUser, setCurrentUser] = useState(null);
  const [workspace, setWorkspace] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const verifyToken = useCallback(async () => {
    if (desktop) {
      setIsLoading(true);
      try {
        const session = await openWorkspace();
        setCurrentUser(session.user);
        setWorkspace({ modelReady: session.model_ready, version: session.version, dataDir: session.data_dir });
      } catch {
        setCurrentUser(null);
      } finally {
        setIsLoading(false);
      }
      return;
    }
    const token = localStorage.getItem("token");
    if (!token) {
      setIsLoading(false);
      return;
    }
    try {
      const res = await client.get("/auth/me");
      setCurrentUser(res.data);
    } catch {
      localStorage.removeItem("token");
      setCurrentUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);
  useEffect(() => {
    verifyToken();
  }, [verifyToken]);
  const login = async (email, password) => {
    const res = await client.post("/auth/login", { email, password });
    const { access_token, user } = res.data;
    localStorage.setItem("token", access_token);
    setCurrentUser(user);
    return user;
  };
  const logout = () => {
    localStorage.removeItem("token");
    setCurrentUser(null);
  };
  const isAuthenticated = !!currentUser;
  return <AuthContext.Provider value={{ currentUser, isAuthenticated, isLoading, login, logout, retry: verifyToken, workspace }}>{children}</AuthContext.Provider>;
}
export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
