/** The API under one origin (/api). Errors keep the API's code; a step-up
challenge (RFC 9470) becomes `StepUpRequired`. */

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | null;
  readonly permission: string | null;

  constructor(status: number, code: string | null, message: string, permission: string | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.permission = permission;
  }
}

export class StepUpRequired extends ApiError {
  constructor(code: string | null, message: string) {
    super(401, code, message);
    this.name = "StepUpRequired";
  }
}

/** Step-up challenges no screen handled itself: the app-wide prompt
(`StepUpPrompt`) offers the second factor for them. A screen that shows
its own (ActionButton) calls `handledStepUp` in its catch, which runs
before the announcement (a later task). */
type StepUpListener = (err: StepUpRequired) => void;
const stepUpListeners = new Set<StepUpListener>();
const handled = new WeakSet<StepUpRequired>();

export function onStepUp(listener: StepUpListener): () => void {
  stepUpListeners.add(listener);
  return () => {
    stepUpListeners.delete(listener);
  };
}

export function handledStepUp(err: StepUpRequired): void {
  handled.add(err);
}

function announced(err: StepUpRequired): StepUpRequired {
  setTimeout(() => {
    if (handled.has(err)) return;
    for (const listener of stepUpListeners) listener(err);
  }, 0);
  return err;
}

export type TokenSource = () => Promise<string | null>;

function detailOf(body: unknown): { code: string | null; message: string; permission: string | null } {
  if (body !== null && typeof body === "object" && "detail" in body) {
    const detail = body.detail;
    if (typeof detail === "string") return { code: null, message: detail, permission: null };
    if (detail !== null && typeof detail === "object") {
      const d = detail as { code?: unknown; message?: unknown; permission?: unknown };
      return {
        code: typeof d.code === "string" ? d.code : null,
        message: typeof d.message === "string" ? d.message : "request refused",
        permission: typeof d.permission === "string" ? d.permission : null,
      };
    }
  }
  return { code: null, message: "request failed", permission: null };
}

export function isStepUp(header: string | null): boolean {
  return header !== null && header.includes('error="insufficient_user_authentication"');
}

export interface Api {
  get: <T>(path: string) => Promise<T>;
  post: <T>(path: string, body?: unknown) => Promise<T>;
  put: <T>(path: string, body?: unknown) => Promise<T>;
  /** GET a non-JSON body (a CSV export) as text. */
  text?: (path: string) => Promise<string>;
}

export function createApi(base: string, token: TokenSource, fetcher: typeof fetch = fetch): Api {
  async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { Accept: "application/json" };
    const bearer = await token();
    if (bearer !== null) headers.Authorization = `Bearer ${bearer}`;
    const init: RequestInit = { method, headers };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    const response = await fetcher(`${base}${path}`, init);
    const text = await response.text();
    let parsed: unknown;
    try {
      parsed = text ? JSON.parse(text) : null;
    } catch {
      // not JSON: a proxy's own error page (the API down) or a broken answer
      if (response.ok) throw new ApiError(response.status, "bad_answer", "the API's answer could not be read");
      throw new ApiError(response.status, "unreachable", `the API did not answer (${String(response.status)} ${response.statusText})`.trim());
    }
    if (!response.ok) {
      const { code, message, permission } = detailOf(parsed);
      if (response.status === 401 && isStepUp(response.headers.get("WWW-Authenticate"))) {
        throw announced(new StepUpRequired(code, message));
      }
      throw new ApiError(response.status, code, message, permission);
    }
    return parsed as T;
  }
  async function text(path: string): Promise<string> {
    const headers: Record<string, string> = {};
    const bearer = await token();
    if (bearer !== null) headers.Authorization = `Bearer ${bearer}`;
    const response = await fetcher(`${base}${path}`, { method: "GET", headers });
    const body = await response.text();
    if (!response.ok) {
      let parsed: unknown;
      try {
        parsed = JSON.parse(body);
      } catch {
        parsed = null;
      }
      const { code, message, permission } = detailOf(parsed);
      throw new ApiError(response.status, code, message, permission);
    }
    return body;
  }
  return {
    text,
    get: (path) => request("GET", path),
    post: (path, body) => request("POST", path, body),
    put: (path, body) => request("PUT", path, body),
  };
}
