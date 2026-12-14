import axios from "axios";
export const desktop = import.meta.env.VITE_DESKTOP === "1";
export const productName = import.meta.env.VITE_PRODUCT || "Underwriting Desk";
const client = axios.create({
  baseURL: desktop ? "/api" : import.meta.env.VITE_API_URL || "http://localhost:8000"
});
let desktopToken;
let pending;
export function openWorkspace() {
  if (!pending) {
    pending = client.get("/desktop/session", { noAuth: true }).then(({ data }) => {
      if (!data.user || !data.access_token) throw new Error("Missing local session");
      desktopToken = data.access_token;
      return data;
    }).finally(() => {
      pending = null;
    });
  }
  return pending;
}
client.interceptors.request.use((config) => {
  if (config.noAuth) return config;
  const token = desktop ? desktopToken : localStorage.getItem("token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});
client.interceptors.response.use(
  (response) => {
    if (desktop && response.data) {
      const items = Array.isArray(response.data) ? response.data : [response.data];
      for (const item of items) {
        for (const field of ["uploaded_at", "confirmed_at", "created_at", "last_updated"]) {
          if (/^\d{4}-\d\d-\d\dT[\d:.]+$/.test(item?.[field])) item[field] += "Z";
        }
      }
    }
    return response;
  },
  async (error) => {
    if (error.response?.status === 401) {
      if (desktop) {
        if (error.config && !error.config.noAuth && !error.config.retried) {
          await openWorkspace();
          return client({ ...error.config, retried: true });
        }
      } else {
        localStorage.removeItem("token");
        window.location.href = "/login";
      }
    }
    throw error;
  }
);
export function errorMessage(error, fallback) {
  const detail = error?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail[0]?.msg) return detail[0].msg;
  return fallback;
}
export async function download(path, fallbackName) {
  try {
    const { data, headers } = await client.get(path, { responseType: "blob" });
    if (!data?.size || data.type?.startsWith("text/html")) throw new Error("Missing file");
    const disposition = headers["content-disposition"] || "";
    let filename = disposition.match(/filename="?([^";\n]+)"?/i)?.[1] || fallbackName;
    const encoded = disposition.match(/filename\*=UTF-8''([^;\n]+)/i)?.[1];
    if (encoded) {
      try {
        filename = decodeURIComponent(encoded);
      } catch {
      }
    }
    if (path.endsWith("/model/export") && data.type.toLowerCase().includes("macroenabled")) {
      filename = filename.replace(/\.xlsx$/i, ".xlsm");
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(data);
    a.download = filename.replace(/[\\/:*?"<>|]/g, "_");
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 6e4);
  } catch (error) {
    if (error.response?.data instanceof Blob) {
      const body = await error.response.data.text();
      try {
        error.response.data = JSON.parse(body);
      } catch {
      }
    }
    throw error;
  }
}
export default client;
