// Thin fetch wrapper. Errors keep the API's {error: {code, message, request_id}} body.
export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public requestId: string | null,
  ) {
    super(message);
  }
}

export async function api<T = unknown>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("content-type")) {
    headers.set("content-type", "application/json");
  }
  const res = await fetch(`/api${path}`, { ...init, headers, credentials: "same-origin" });
  if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/auth/")) {
    // A full reload on purpose: it drops every cached query of the expired session.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.href = "/login";
  }
  if (!res.ok) {
    let code = "error";
    let message = res.statusText;
    let requestId: string | null = res.headers.get("x-request-id");
    try {
      const body = await res.json();
      code = body?.error?.code ?? code;
      message = body?.error?.message ?? message;
      requestId = body?.error?.request_id ?? requestId;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message, requestId);
  }
  if (res.status === 204) return undefined as T;
  const type = res.headers.get("content-type") ?? "";
  return (type.includes("application/json") ? res.json() : res.text()) as Promise<T>;
}

export const post = <T = unknown>(path: string, body?: unknown) =>
  api<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const patch = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "PATCH", body: JSON.stringify(body) });

export const put = <T = unknown>(path: string, body: unknown) =>
  api<T>(path, { method: "PUT", body: JSON.stringify(body) });

export const upload = <T = unknown>(path: string, form: FormData) =>
  api<T>(path, { method: "POST", body: form });

export function errorText(err: unknown): string {
  if (err instanceof ApiError) {
    const map: Record<number, string> = {
      403: "Bạn không có quyền thực hiện thao tác này.",
      404: "Không tìm thấy (hoặc bạn không có quyền xem).",
      410: "Yêu cầu đã hết hạn.",
    };
    return `${map[err.status] ?? err.message}${err.requestId ? ` (mã: ${err.requestId})` : ""}`;
  }
  return err instanceof Error ? err.message : String(err);
}
