/** Typed client for the API in docs/API.md. */

export const API_URL: string | undefined = process.env.NEXT_PUBLIC_API_URL || undefined;

// ---- types (mirror API.md) ----
export type EquityMethod = "auto" | "exact" | "montecarlo";

export interface EquityRequest {
  players: string[];
  board?: string;
  dead?: string;
  method?: EquityMethod;
  iterations?: number;
  seed?: number;
}
export interface EquityResponse {
  equity: number[];
  win: number[];
  tie: number[];
  stderr: number[];
  samples: number;
  method: "exact" | "montecarlo";
  players: string[];
  board: string;
  cached: boolean;
  elapsed_ms: number;
}

export interface RangeParseRequest { range: string }
export interface RangeParseResponse {
  combos: number;
  percent: number;
  classes: string[];
  grid: number[][];
}

export interface PushFoldRequest { stack_bb: number }
export interface PushFoldResponse {
  stack_bb: number;
  push: Record<string, number>;
  call: Record<string, number>;
  push_percent: number;
  call_percent: number;
  exploitability_bb: number;
  iterations: number;
  cached: boolean;
  elapsed_ms: number;
}

export type ToyGame = "kuhn" | "leduc";
export type ToyVariant = "cfr" | "cfr+";
export interface ToyRequest { game: ToyGame; variant: ToyVariant; iterations: number }
export interface ToyResponse {
  game: string;
  variant: string;
  iterations: number;
  game_value: number;
  exploitability: number;
  curve: { iteration: number; exploitability: number }[];
  strategy: Record<string, Record<string, number>>;
  elapsed_ms: number;
}

export interface HealthResponse { status: string; version: string }

// ---- errors ----
export class ApiError extends Error {
  /** The server's own reply text (its `detail`), or "" when it sent none. */
  constructor(message: string, public readonly status: number, public readonly detail = "") {
    super(message);
    this.name = "ApiError";
  }
}

export function friendlyError(e: unknown): string {
  if (e instanceof ApiError) return e.message;
  if (e instanceof Error) return e.message;
  return "Unexpected error.";
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (!API_URL) throw new ApiError("NEXT_PUBLIC_API_URL is not set; the API is not configured.", 0);
  let res: Response;
  try {
    res = await fetch(`${API_URL.replace(/\/$/, "")}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  } catch {
    throw new ApiError("Unable to reach the server. Check your connection and try again.", 0);
  }
  if (res.status === 204) return undefined as T;
  if (res.ok) return (await res.json()) as T;

  let detail = "";
  try {
    const body: unknown = await res.json();
    if (body && typeof body === "object" && "detail" in body) {
      const d = (body as { detail: unknown }).detail;
      detail = typeof d === "string" ? d : JSON.stringify(d);
    }
  } catch {
    /* non-JSON body */
  }
  throw new ApiError(messageForStatus(res.status, detail), res.status, detail);
}

export function messageForStatus(status: number, detail: string): string {
  switch (status) {
    case 422:
      return detail ? `Invalid input: ${detail}` : "Invalid input.";
    case 429:
      return "Too many requests. Wait a few seconds and try again.";
    case 503:
      return "The server is busy. Try again in a few seconds.";
    default:
      return detail ? `Server error (${status}): ${detail}` : `Server error (${status}). Try again in a few seconds.`;
  }
}

const post = <T>(path: string, body: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(body) });

export const api = {
  health: () => request<HealthResponse>("/health"),
  equity: (b: EquityRequest) => post<EquityResponse>("/equity", b),
  parseRange: (range: string) => post<RangeParseResponse>("/ranges/parse", { range } satisfies RangeParseRequest),
  pushfold: (stack_bb: number) => post<PushFoldResponse>("/solve/pushfold", { stack_bb } satisfies PushFoldRequest),
  toy: (b: ToyRequest) => post<ToyResponse>("/solve/toy", b),
};
