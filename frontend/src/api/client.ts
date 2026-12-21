export const BASE: string = import.meta.env.VITE_API_URL ?? "http://localhost:8010";

/** A refused or failed request, with the API's own explanation when it gave one. */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly runId: string | null = null,
  ) {
    super(message);
  }
}

async function send<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, init);
  } catch {
    throw new ApiError(`The API at ${BASE} is not reachable. Start it with "make serve".`, 0);
  }
  if (res.ok) return res.json() as Promise<T>;
  const body = await res.json().catch(() => null);
  const detail = body?.detail;
  const message =
    typeof detail === "string"
      ? detail
      : Array.isArray(detail)
        ? detail.map((d: { msg: string }) => d.msg).join(" ")
        : `${path} returned ${res.status}.`;
  throw new ApiError(message, res.status, body?.run_id ?? null);
}

export function getJson<T>(path: string, params?: Record<string, string | number | boolean | null | undefined>): Promise<T> {
  const query = new URLSearchParams();
  for (const [k, v] of Object.entries(params ?? {})) if (v !== null && v !== undefined && v !== "") query.set(k, String(v));
  const qs = query.toString();
  return send<T>(qs ? `${path}?${qs}` : path);
}

export function postJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

/** Where a link from the API opens: a public URL as is, a stored file on the API. */
export function sourceHref(link: string): string {
  return link.startsWith("/files/") ? `${BASE}${link}` : link;
}

/** DELETE; the API answers 204 with no body. */
export async function deleteJson(path: string): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { method: "DELETE" });
  } catch {
    throw new ApiError(`The API at ${BASE} is not reachable. Start it with "make serve".`, 0);
  }
  if (res.ok) return;
  const body = await res.json().catch(() => null);
  throw new ApiError(typeof body?.detail === "string" ? body.detail : `${path} returned ${res.status}.`, res.status);
}

export function putJson<T>(path: string, body: unknown): Promise<T> {
  return send<T>(path, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}
