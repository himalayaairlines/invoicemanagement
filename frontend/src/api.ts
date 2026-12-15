export class ApiError extends Error {
  constructor(public status: number, message: string, public data: any = null) {
    super(message);
  }
}

function messageFrom(data: any, status: number): string {
  const d = data?.detail;
  if (typeof d === "string") return d;
  if (d && typeof d === "object" && d.message) return [d.message, ...(d.problems ?? [])].join(" ");
  if (status === 403) return "You do not have permission for this action.";
  if (status === 404) return "Not found, or outside the stations you are assigned to.";
  return `Request failed (${status}).`;
}

async function request(method: string, path: string, body?: unknown, form?: FormData): Promise<Response> {
  let res: Response;
  try {
    res = await fetch("/api" + path, {
      method,
      credentials: "same-origin",
      headers: { "X-Requested-With": "afin", ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check your connection and try again.");
  }
  if (!res.ok) {
    let data: any = null;
    try { data = await res.json(); } catch { /* non-JSON error body */ }
    if (res.status === 401 && !path.startsWith("/auth/")) window.dispatchEvent(new Event("afin:signed-out"));
    throw new ApiError(res.status, messageFrom(data, res.status), data);
  }
  return res;
}

async function json<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  const res = await request(method, path, body, form);
  return res.status === 204 ? (undefined as T) : res.json();
}

export const api = {
  get: <T,>(path: string) => json<T>("GET", path),
  post: <T,>(path: string, body: unknown = {}) => json<T>("POST", path, body),
  put: <T,>(path: string, body: unknown) => json<T>("PUT", path, body),
  patch: <T,>(path: string, body: unknown) => json<T>("PATCH", path, body),
  del: (path: string) => json<void>("DELETE", path),
  upload: <T,>(path: string, form: FormData) => json<T>("POST", path, undefined, form),
  blob: async (path: string) => (await request("GET", path)).blob(),
};

export function qs(params: Record<string, string | number | undefined | null>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? "?" + s : "";
}

export async function saveBlob(path: string, filename: string) {
  const blob = await api.blob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export function reportClientError(message: string, stack = "") {
  fetch("/api/health/client-error", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Requested-With": "afin" },
    body: JSON.stringify({ message: message.slice(0, 500), stack: stack.slice(0, 4000), url: location.pathname }),
  }).catch(() => undefined);
}

export function money(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const n = Number(value);
  return n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function signed(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const n = Number(value);
  return (n > 0 ? "+" : "") + money(value);
}

export function utcStamp(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toISOString().slice(0, 16).replace("T", " ") + " UTC";
}
