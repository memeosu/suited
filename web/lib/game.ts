/** Client for the play-money game endpoints. */
import { z } from "zod";
import { API_URL, ApiError, errorFrom, friendlyError, messageForStatus, request } from "./api";
import type { components } from "./api-schema.gen";

type Schemas = components["schemas"];
export type GameView = Schemas["GameView"];
export type GameEvent = Schemas["EventView"];
export type ActionName = Schemas["ActionRequest"]["action"];
export type StyleName = Schemas["NewGameRequest"]["style"];
export type HandReview = Schemas["HandReview"];
export type ReviewDecision = Schemas["ReviewDecision"];
export type CoachResponse = Schemas["CoachResponse"];
export type CoachCitation = Schemas["CoachCitation"];

/** You are always seat 0; the computer is seat 1. */
export const YOU = 0;
export const COMPUTER = 1;

// ---- runtime checks ----
// The generated types only describe what the server should send. These schemas check what it
// actually sent, and the type assertions below fail the build if the two ever drift apart.

const int = z.number().int();
const street = z.enum(["preflop", "flop", "turn", "river", "complete"]);
const actionName = z.enum(["fold", "check", "call", "bet", "raise"]);

export const gameViewSchema = z.object({
  id: z.string(),
  style: z.enum(["cautious", "balanced", "aggressive"]),
  hand_number: int,
  seat: int,
  button: int,
  small_blind: int,
  big_blind: int,
  street,
  board: z.array(z.string()),
  hole: z.array(z.string()),
  opponent_hole: z.array(z.string()).nullable(),
  stacks: z.array(int),
  committed: z.array(int),
  pot: int,
  actor: int.nullable(),
  sequence: int,
  legal: z
    .object({ actions: z.array(actionName), call_amount: int, min_to: int, max_to: int })
    .nullable(),
  events: z.array(z.object({ street, seat: int, action: z.string(), amount: int, to: int })),
  result: z
    .object({
      winners: z.array(int),
      pot: int,
      payouts: z.array(int),
      showdown: z.boolean(),
      hand_names: z.array(z.string()).nullable(),
    })
    .nullable(),
  match_winner: int.nullable(),
});

const newGameSchema = z.object({ token: z.string(), game: gameViewSchema });

type MutuallyAssignable<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;

const schemaMatchesContract: MutuallyAssignable<z.infer<typeof gameViewSchema>, GameView> = true;
void schemaMatchesContract;

export const handReviewSchema = z.object({
  hand_number: int,
  hole: z.array(z.string()),
  strong_range: z.string(),
  strong_range_percent: z.number(),
  stages: z.array(
    z.object({
      street,
      board: z.array(z.string()),
      equity_any: z.number(),
      equity_strong: z.number(),
      decisions: z.array(
        z.object({
          action: actionName,
          amount: int,
          to: int,
          call_amount: int,
          price: z.number().nullable(),
          verdict: z.enum(["above", "below", "close", "depends"]).nullable(),
        }),
      ),
    }),
  ),
});
const reviewMatchesContract: MutuallyAssignable<z.infer<typeof handReviewSchema>, HandReview> = true;
void reviewMatchesContract;

const coachCitationSchema = z.object({
  ref: z.string(),
  title: z.string(),
  section: z.string(),
  url: z.string(),
  snippet: z.string(),
});

export const coachResponseSchema = z.object({
  hand_number: int,
  answer: z.string(),
  refused: z.boolean(),
  model: z.string(),
  tool_calls: z.array(
    z.object({
      name: z.string(),
      input: z.record(z.string(), z.unknown()),
      output: z.record(z.string(), z.unknown()),
      is_error: z.boolean(),
    }),
  ),
  unverified_numbers: z.array(z.string()),
  // Older servers do not send citations; treat that as "no sources".
  citations: z.array(coachCitationSchema).default([]),
});
const coachMatchesContract: MutuallyAssignable<z.infer<typeof coachResponseSchema>, CoachResponse> = true;
void coachMatchesContract;

export function parseResponse<T>(schema: z.ZodType<T>, data: unknown): T {
  const result = schema.safeParse(data);
  if (!result.success) {
    throw new ApiError("The server sent an unexpected reply. Reload the page and try again.", 0);
  }
  return result.data;
}

// ---- requests ----

export interface Session {
  id: string;
  token: string;
}

const auth = (s: Session) => ({ "X-Player-Token": s.token });

export const gameApi = {
  async create(style: StyleName) {
    const data = await request<unknown>("/games", { method: "POST", body: JSON.stringify({ style }) });
    return parseResponse(newGameSchema, data);
  },
  async get(s: Session) {
    const data = await request<unknown>(`/games/${encodeURIComponent(s.id)}`, { headers: auth(s) });
    return parseResponse(gameViewSchema, data);
  },
  async act(s: Session, body: Schemas["ActionRequest"]) {
    const data = await request<unknown>(`/games/${encodeURIComponent(s.id)}/actions`, {
      method: "POST",
      headers: auth(s),
      body: JSON.stringify(body),
    });
    return parseResponse(gameViewSchema, data);
  },
  async review(s: Session, handNumber: number) {
    const path = `/games/${encodeURIComponent(s.id)}/hands/${handNumber}/review`;
    const data = await request<unknown>(path, { headers: auth(s) });
    return parseResponse(handReviewSchema, data);
  },
  async coach(s: Session, handNumber: number, question: string) {
    // The server keeps the conversation about each hand, so only the new question is sent.
    const path = `/games/${encodeURIComponent(s.id)}/hands/${handNumber}/coach`;
    const body = { question } satisfies Schemas["CoachRequest"];
    const data = await request<unknown>(path, { method: "POST", headers: auth(s), body: JSON.stringify(body) });
    return parseResponse(coachResponseSchema, data);
  },
  /**
   * Ask the coach and follow the answer as it is written. `onEvent` hears each engine tool as it
   * runs and each piece of text; the checked answer is returned at the end. Falls back to the
   * plain endpoint when the server has no streaming endpoint.
   */
  async coachStream(s: Session, handNumber: number, question: string, onEvent: (e: CoachEvent) => void) {
    if (!API_URL) throw new ApiError("NEXT_PUBLIC_API_URL is not set; the API is not configured.", 0);
    const path = `/games/${encodeURIComponent(s.id)}/hands/${handNumber}/coach/stream`;
    const body = { question } satisfies Schemas["CoachRequest"];
    let res: Response;
    try {
      res = await fetch(`${API_URL.replace(/\/$/, "")}${path}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream", ...auth(s) },
        body: JSON.stringify(body),
      });
    } catch {
      throw new ApiError("Unable to reach the server. Check your connection and try again.", 0);
    }
    if (!res.ok) {
      const error = await errorFrom(res);
      // An older server without the route answers FastAPI's own "Not Found".
      if (res.status === 404 && error.detail === "Not Found") return gameApi.coach(s, handNumber, question);
      throw error;
    }
    if (!res.body) return gameApi.coach(s, handNumber, question);
    return readCoachStream(res.body, onEvent);
  },
  async nextHand(s: Session, handNumber: number) {
    const data = await request<unknown>(`/games/${encodeURIComponent(s.id)}/hands`, {
      method: "POST",
      headers: auth(s),
      body: JSON.stringify({ hand_number: handNumber } satisfies Schemas["NextHandRequest"]),
    });
    return parseResponse(gameViewSchema, data);
  },
};

// ---- wording and bet sizes ----

export function describeEvent(e: GameEvent): string {
  const you = e.seat === YOU;
  const who = you ? "You" : "Computer";
  const s = you ? "" : "s";
  const n = (v: number) => v.toLocaleString("en-US");
  switch (e.action) {
    case "small_blind":
      return `${who} post${s} the small blind, ${n(e.amount)}`;
    case "big_blind":
      return `${who} post${s} the big blind, ${n(e.amount)}`;
    case "fold":
      return `${who} fold${s}`;
    case "check":
      return `${who} check${s}`;
    case "call":
      return `${who} call${s} ${n(e.amount)}`;
    case "bet":
      return `${who} bet${s} ${n(e.to)}`;
    case "raise":
      return `${who} raise${s} to ${n(e.to)}`;
    default:
      return `${who}: ${e.action}`;
  }
}

export function describeResult(game: GameView): string {
  const result = game.result;
  if (!result) return "";
  const mine = result.hand_names?.[YOU];
  const theirs = result.hand_names?.[COMPUTER];
  if (result.winners.length > 1) return `Split pot. You both have ${mine ?? "the same hand"}.`;
  const youWon = result.winners[0] === YOU;
  const pot = result.pot.toLocaleString("en-US");
  if (!result.showdown) {
    return youWon
      ? `The computer folded. You win the pot of ${pot}.`
      : `You folded. The computer wins the pot of ${pot}.`;
  }
  return youWon
    ? `You win the pot of ${pot}. Your ${mine} beats ${theirs}.`
    : `The computer wins the pot of ${pot}. Its ${theirs} beats your ${mine}.`;
}

export interface BetPreset {
  label: string;
  to: number;
}

/** What bet sizes depend on; both the computer game and private tables can supply it. */
export interface PresetInput {
  committed: number[];
  pot: number;
  legal: { call_amount: number; min_to: number; max_to: number } | null;
}

/** Quick bet sizes as "to" amounts, kept inside the legal range without duplicates. */
export function sizePresets({ committed, pot, legal }: PresetInput): BetPreset[] {
  if (!legal || legal.max_to === 0) return [];
  const current = Math.max(0, ...committed);
  const potAfterCall = pot + legal.call_amount;
  const clamp = (to: number) => Math.min(Math.max(to, legal.min_to), legal.max_to);
  const all: BetPreset[] = [
    { label: "Minimum", to: legal.min_to },
    { label: "Half pot", to: clamp(current + Math.round(potAfterCall / 2)) },
    { label: "Pot", to: clamp(current + potAfterCall) },
    { label: "All-in", to: legal.max_to },
  ];
  // When two sizes collide, keep the later label so "All-in" is never hidden.
  return all.filter((p, i) => !all.slice(i + 1).some((q) => q.to === p.to));
}

export function betPresets(game: GameView): BetPreset[] {
  return sizePresets({ committed: game.committed, pot: game.pot, legal: game.legal });
}

/** A share as a whole percentage. Only a true 0 or 1 is shown as 0% or 100%. */
export function percent(share: number): string {
  if (share > 0 && share < 0.005) return "under 1%";
  if (share < 1 && share >= 0.995) return "over 99%";
  return `${Math.round(share * 100)}%`;
}

const VERDICTS = {
  above: "Your equity was above that against both.",
  below: "Your equity was below that against both.",
  close: "Your equity was about the same, so it was close either way.",
  depends: "Whether that was enough depends on which hands you assume.",
} as const;

/** One decision in a review: what you did, and how the price of calling compared. */
export function describeDecision(d: ReviewDecision): { did: string; price: string | null } {
  const n = (v: number) => v.toLocaleString("en-US");
  const did = {
    fold: "You folded.",
    check: "You checked.",
    call: `You called ${n(d.amount)}.`,
    bet: `You bet ${n(d.to)}.`,
    raise: `You raised to ${n(d.to)}.`,
  }[d.action];
  if (d.price === null || d.verdict === null) return { did, price: null };
  const calling = d.action === "raise" ? "Just calling" : "Calling";
  return { did, price: `${calling} needed ${percent(d.price)} to break even. ${VERDICTS[d.verdict]}` };
}

// ---- hand coach ----

/** Progress from the streamed coach endpoint. */
export type CoachEvent = { type: "tool"; name: string } | { type: "text"; delta: string } | { type: "reset" };

/** Reads server-sent events until the checked answer arrives, passing progress to `onEvent`. */
export async function readCoachStream(
  stream: ReadableStream<Uint8Array>,
  onEvent: (e: CoachEvent) => void,
): Promise<CoachResponse> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (value) buffer += decoder.decode(value, { stream: true });
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = block
        .split("\n")
        .filter((line) => line.startsWith("data: "))
        .map((line) => line.slice(6))
        .join("\n");
      if (!data) continue; // a keep-alive comment
      let event: { type?: string; [key: string]: unknown };
      try {
        event = JSON.parse(data);
      } catch {
        continue;
      }
      if (event.type === "done") return parseResponse(coachResponseSchema, event.answer);
      if (event.type === "error") {
        const status = typeof event.status === "number" ? event.status : 0;
        const detail = typeof event.detail === "string" ? event.detail : "";
        throw new ApiError(messageForStatus(status, detail), status, detail);
      }
      if (event.type === "tool" && typeof event.name === "string") onEvent({ type: "tool", name: event.name });
      else if (event.type === "text" && typeof event.delta === "string") onEvent({ type: "text", delta: event.delta });
      else if (event.type === "reset") onEvent({ type: "reset" });
    }
    if (done) break;
  }
  throw new ApiError("The coach stopped before it finished. Try again.", 0);
}

/** What the coach is doing while a tool runs, for the waiting message. */
export function coachToolProgress(name: string): string {
  switch (name) {
    case "review_hand":
      return "Reviewing your hand street by street";
    case "read_opponent":
      return "Reading the computer's likely hand from its moves";
    case "match_habits":
      return "Looking at your habits across the match";
    case "search_docs":
      return "Looking it up in the library";
    case "equity":
      return "Working out the equity";
    case "parse_range":
      return "Counting the range";
    case "pushfold_chart":
      return "Checking the push/fold chart";
    default:
      return "Working out the numbers";
  }
}

/** Plain name for an engine tool the coach called. Unknown names are shown as they are. */
export function coachToolLabel(name: string): string {
  switch (name) {
    case "review_hand":
      return "Hand review";
    case "equity":
      return "Equity";
    case "parse_range":
      return "Range size";
    case "pushfold_chart":
      return "Push/fold chart";
    case "read_opponent":
      return "Computer's likely hand and your options";
    case "match_habits":
      return "Your habits this match";
    case "search_docs":
      return "Library search";
    default:
      return name;
  }
}

/**
 * Wording for a failed coach request. The server writes its 429 and 503 replies for players
 * (which limit was reached, or when to come back), so those are shown as they are.
 * Other failures use the fixed wording below, or the general message.
 */
export function coachErrorMessage(e: unknown): string {
  if (e instanceof ApiError) {
    if ((e.status === 429 || e.status === 503) && e.detail) return e.detail;
    switch (e.status) {
      case 404:
        return "The coach could not find this hand. Reload the page and try again.";
      case 409:
        return "The coach can only answer once this hand is over.";
      case 422:
        return "That question could not be sent. Shorten it and try again.";
      case 429:
        return "That's a lot of questions at once. Wait a few seconds and ask again.";
      case 502:
        return "The coach couldn't answer just now. Try again in a moment.";
      case 503:
        return "The coach is not switched on for this site.";
    }
  }
  return friendlyError(e);
}

// ---- coach sources ----

/** A piece of the coach's answer: plain text, or a [S<n>] marker that points at a source. */
export type AnswerPart =
  | { kind: "text"; text: string }
  | { kind: "cite"; number: number; source: CoachCitation };

const SOURCE_MARKER = /\[(S\d+)\]/g;

/**
 * Splits an answer at its [S<n>] markers. A source's number is its place in the citations list,
 * which the server gives in the order each source was first used, so the numbers read 1, 2, 3.
 * A marker whose ref is not in the list is left in the text as it is.
 */
export function answerParts(answer: string, citations: CoachCitation[]): AnswerPart[] {
  const byRef = new Map<string, { number: number; source: CoachCitation }>();
  citations.forEach((source, i) => byRef.set(source.ref, { number: i + 1, source }));

  const parts: AnswerPart[] = [];
  let last = 0;
  for (const match of answer.matchAll(SOURCE_MARKER)) {
    const found = byRef.get(match[1] ?? "");
    if (!found) continue;
    const at = match.index ?? 0;
    if (at > last) parts.push({ kind: "text", text: answer.slice(last, at) });
    parts.push({ kind: "cite", ...found });
    last = at + match[0].length;
  }
  if (last < answer.length) parts.push({ kind: "text", text: answer.slice(last) });
  return parts;
}

const SITE_ORIGIN = "https://poker-equity-engine.vercel.app";

/**
 * Where a source link goes: a path on this site (served from the current origin), or any other
 * http(s) address. The coach panel opens both in a new tab, so the chat is not lost. Anything
 * else (such as a javascript: address) is not a link at all.
 */
export type SourceTarget = { kind: "internal"; path: string } | { kind: "external"; href: string };

export function sourceTarget(url: string): SourceTarget | null {
  let parsed: URL;
  try {
    parsed = new URL(url);
  } catch {
    return null;
  }
  if (parsed.origin === SITE_ORIGIN) {
    return { kind: "internal", path: `${parsed.pathname}${parsed.search}${parsed.hash}` };
  }
  if (parsed.protocol === "https:" || parsed.protocol === "http:") {
    return { kind: "external", href: parsed.href };
  }
  return null;
}
