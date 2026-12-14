import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import toast from "react-hot-toast";
import { Building2 } from "lucide-react";
export default function Login() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const handleSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      await login(email, password);
      navigate("/");
    } catch (err) {
      toast.error(err.response?.data?.detail || "Login failed");
    } finally {
      setLoading(false);
    }
  };
  return <div className="min-h-screen flex items-center justify-center bg-gray-50"><div className="max-w-md w-full space-y-8 p-8 bg-white rounded-xl shadow-lg"><div className="text-center"><Building2 className="mx-auto h-12 w-12 text-blue-600" /><h2 className="mt-4 text-3xl font-bold text-gray-900">Underwriting Platform</h2><p className="mt-2 text-sm text-gray-600">Sign in to your account</p></div><form onSubmit={handleSubmit} className="space-y-6"><div><label className="block text-sm font-medium text-gray-700">Email</label><input
    type="email"
    value={email}
    onChange={(e) => setEmail(e.target.value)}
    required
    className="mt-1 block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500"
    placeholder="admin@example.com"
  /></div><div><label className="block text-sm font-medium text-gray-700">Password</label><input
    type="password"
    value={password}
    onChange={(e) => setPassword(e.target.value)}
    required
    className="mt-1 block w-full px-3 py-2 border border-gray-300 rounded-md shadow-sm focus:outline-none focus:ring-blue-500 focus:border-blue-500"
  /></div><button
    type="submit"
    disabled={loading}
    className="w-full flex justify-center py-2 px-4 border border-transparent rounded-md shadow-sm text-sm font-medium text-white bg-blue-600 hover:bg-blue-700 focus:outline-none disabled:opacity-50"
  >{loading ? "Signing in..." : "Sign in"}</button></form></div></div>;
}
