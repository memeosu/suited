/** Client for the play-money game endpoints. */
import { z } from "zod";
import { ApiError, request } from "./api";
import type { components } from "./api-schema.gen";

type Schemas = components["schemas"];
export type GameView = Schemas["GameView"];
export type GameEvent = Schemas["EventView"];
export type ActionName = Schemas["ActionRequest"]["action"];
export type StyleName = Schemas["NewGameRequest"]["style"];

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

/** Quick bet sizes as "to" amounts, kept inside the legal range without duplicates. */
export function betPresets(game: GameView): BetPreset[] {
  const legal = game.legal;
  if (!legal || legal.max_to === 0) return [];
  const current = Math.max(...game.committed);
  const potAfterCall = game.pot + legal.call_amount;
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
