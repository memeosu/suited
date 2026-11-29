/** Client for private play-money tables: schemas, requests, invite links and wording. */
import { z } from "zod";
import { request } from "./api";
import type { components } from "./api-schema.gen";
import { parseResponse } from "./game";

type Schemas = components["schemas"];
export type TableView = Schemas["TableView"];
export type TableHand = Schemas["TableHandView"];
export type TableHandPlayer = Schemas["TableHandPlayer"];
export type TableSeat = Schemas["TableSeatView"];
export type TableEvent = Schemas["TableEventView"];
export type TableResult = Schemas["TableResultView"];
export type TablePreview = Schemas["TablePreview"];
export type TableSummary = Schemas["TableSummary"];
export type PlayerResponse = Schemas["PlayerResponse"];
export type TableActionName = Schemas["TableActionRequest"]["action"];

/** Who you are in the browser. The token is secret; it only goes to the API. */
export interface Player {
  token: string;
  id: string;
  name: string;
}

export const MAX_SEATS = 4;

// ---- runtime checks (see lib/game.ts for the reasoning) ----

const int = z.number().int();
const street = z.enum(["preflop", "flop", "turn", "river", "complete"]);
const actionName = z.enum(["fold", "check", "call", "bet", "raise"]);

const handPlayerSchema = z.object({
  seat: int,
  dealt: z.boolean(),
  stack: int,
  committed: int,
  total_in: int,
  folded: z.boolean(),
  all_in: z.boolean(),
  hole: z.array(z.string()).nullable(),
  name: z.string(),
});

const tableResultSchema = z.object({
  pots: z.array(z.object({ amount: int, winners: z.array(int) })),
  payouts: z.array(int),
  showdown: z.boolean(),
  hand_names: z.array(z.string().nullable()),
});

const tableHandSchema = z.object({
  number: int,
  button: int,
  street,
  board: z.array(z.string()),
  hole: z.array(z.string()),
  pot: int,
  actor: int.nullable(),
  sequence: int,
  legal: z
    .object({
      actions: z.array(actionName),
      call_amount: int,
      min_to: int.nullable(),
      max_to: int.nullable(),
    })
    .nullable(),
  players: z.array(handPlayerSchema.nullable()),
  events: z.array(z.object({ street, seat: int, action: z.string(), amount: int, to: int })),
  result: tableResultSchema.nullable(),
  turn_deadline: z.string().nullable(),
});

export const tableViewSchema = z.object({
  id: z.string(),
  code: z.string(),
  name: z.string(),
  small_blind: int,
  big_blind: int,
  starting_stack: int,
  turn_seconds: int,
  you: int.nullable(),
  host: int.nullable(),
  closed: z.boolean(),
  seats: z.array(
    z
      .object({
        seat: int,
        player_id: z.string(),
        name: z.string(),
        stack: int,
        leaving: z.boolean(),
        away: z.boolean(),
      })
      .nullable(),
  ),
  hand: tableHandSchema.nullable(),
  next_hand_at: z.string().nullable(),
  can_deal: z.boolean(),
  can_rebuy: z.boolean(),
});

export const tablePreviewSchema = z.object({
  code: z.string(),
  name: z.string(),
  seats: z.array(z.string().nullable()),
});

export const tableSummarySchema = z.object({
  id: z.string(),
  code: z.string(),
  name: z.string(),
  players: int,
  your_seat: int,
});

export const playerResponseSchema = z.object({
  token: z.string(),
  player: z.object({ id: z.string(), name: z.string() }),
});

type MutuallyAssignable<A, B> = [A] extends [B] ? ([B] extends [A] ? true : false) : false;

const viewMatchesContract: MutuallyAssignable<z.infer<typeof tableViewSchema>, TableView> = true;
const previewMatchesContract: MutuallyAssignable<z.infer<typeof tablePreviewSchema>, TablePreview> = true;
const summaryMatchesContract: MutuallyAssignable<z.infer<typeof tableSummarySchema>, TableSummary> = true;
const playerMatchesContract: MutuallyAssignable<z.infer<typeof playerResponseSchema>, PlayerResponse> = true;
void viewMatchesContract;
void previewMatchesContract;
void summaryMatchesContract;
void playerMatchesContract;

// ---- requests ----

const auth = (p: Pick<Player, "token">) => ({ "X-Player-Token": p.token });
const tablePath = (id: string) => `/tables/${encodeURIComponent(id)}`;
const json = (body: unknown) => JSON.stringify(body);

export const tablesApi = {
  async guest(name: string): Promise<Player> {
    const data = await request<unknown>("/players", {
      method: "POST",
      body: json({ name } satisfies Schemas["NewPlayerRequest"]),
    });
    const r = parseResponse(playerResponseSchema, data);
    return { token: r.token, id: r.player.id, name: r.player.name };
  },
  async telegram(initData: string): Promise<Player> {
    const data = await request<unknown>("/players/telegram", {
      method: "POST",
      body: json({ init_data: initData } satisfies Schemas["TelegramSignInRequest"]),
    });
    const r = parseResponse(playerResponseSchema, data);
    return { token: r.token, id: r.player.id, name: r.player.name };
  },
  async mine(p: Player) {
    const data = await request<unknown>("/tables", { headers: auth(p) });
    return parseResponse(z.array(tableSummarySchema), data);
  },
  async create(p: Player, name?: string) {
    const body: Schemas["NewTableRequest"] = { name: name?.trim() || null };
    const data = await request<unknown>("/tables", { method: "POST", headers: auth(p), body: json(body) });
    return parseResponse(tableViewSchema, data);
  },
  async preview(p: Player, code: string) {
    const data = await request<unknown>(`/tables/join/${encodeURIComponent(code)}`, { headers: auth(p) });
    return parseResponse(tablePreviewSchema, data);
  },
  async join(p: Player, code: string) {
    const data = await request<unknown>(`/tables/join/${encodeURIComponent(code)}`, {
      method: "POST",
      headers: auth(p),
    });
    return parseResponse(tableViewSchema, data);
  },
  async get(p: Player, id: string) {
    const data = await request<unknown>(tablePath(id), { headers: auth(p) });
    return parseResponse(tableViewSchema, data);
  },
  async act(p: Player, id: string, body: Schemas["TableActionRequest"]) {
    const data = await request<unknown>(`${tablePath(id)}/actions`, {
      method: "POST",
      headers: auth(p),
      body: json(body),
    });
    return parseResponse(tableViewSchema, data);
  },
  async deal(p: Player, id: string, handNumber: number) {
    const data = await request<unknown>(`${tablePath(id)}/hands`, {
      method: "POST",
      headers: auth(p),
      body: json({ hand_number: handNumber } satisfies Schemas["NextHandRequest"]),
    });
    return parseResponse(tableViewSchema, data);
  },
  async rebuy(p: Player, id: string) {
    const data = await request<unknown>(`${tablePath(id)}/rebuy`, { method: "POST", headers: auth(p) });
    return parseResponse(tableViewSchema, data);
  },
  /** Stop sitting out after missed turns. */
  async back(p: Player, id: string) {
    const data = await request<unknown>(`${tablePath(id)}/back`, { method: "POST", headers: auth(p) });
    return parseResponse(tableViewSchema, data);
  },
  /** The host removes the player in a seat; they cannot rejoin with the invite. */
  async kick(p: Player, id: string, seat: number) {
    const data = await request<unknown>(`${tablePath(id)}/kick`, {
      method: "POST",
      headers: auth(p),
      body: json({ seat } satisfies Schemas["KickRequest"]),
    });
    return parseResponse(tableViewSchema, data);
  },
  /** The host ends the game for everyone. */
  async close(p: Player, id: string) {
    const data = await request<unknown>(`${tablePath(id)}/close`, { method: "POST", headers: auth(p) });
    return parseResponse(tableViewSchema, data);
  },
  async leave(p: Player, id: string): Promise<void> {
    await request<void>(`${tablePath(id)}/leave`, { method: "POST", headers: auth(p) });
  },
};

// ---- invite links ----

export interface InviteEnv {
  /** `NEXT_PUBLIC_TELEGRAM_APP_URL`, for example `https://t.me/mybot/app`. */
  telegramAppUrl?: string | null;
  /** The site address, such as `https://example.com`. */
  origin: string;
}

/** The link a friend opens: the Telegram Mini App when one is configured, the website otherwise. */
export function inviteLink(code: string, env: InviteEnv): string {
  const app = env.telegramAppUrl?.trim().replace(/[/?#]+$/, "");
  if (app) return `${app}?startapp=${encodeURIComponent(code)}`;
  return `${env.origin.replace(/\/+$/, "")}/tables?join=${encodeURIComponent(code)}`;
}

/** Telegram's share sheet for a link. */
export function telegramShareUrl(link: string, text = "Join my poker table (play money)"): string {
  return `https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(text)}`;
}

/** Pulls an invite code out of what someone pasted: a bare code or either kind of invite link. */
export function extractInviteCode(input: string): string | null {
  const text = input.trim();
  if (!text) return null;
  const fromQuery = /[?&](?:join|startapp)=([^&#\s]+)/.exec(text);
  const code = fromQuery?.[1] ?? text;
  let decoded = code;
  try {
    decoded = decodeURIComponent(code);
  } catch {
    /* keep the raw text */
  }
  return /^[A-Za-z0-9_-]{4,32}$/.test(decoded) ? decoded : null;
}

// ---- seats ----

/** Seat numbers in the order they are drawn: other players first, you last (at the bottom). */
export function seatOrder(you: number | null, count = MAX_SEATS): { others: number[]; you: number | null } {
  const start = you ?? -1;
  const seats = Array.from({ length: count }, (_, i) => i);
  if (you === null) return { others: seats, you: null };
  // Clockwise from the seat after yours, so the player to your left is drawn first.
  const others = Array.from({ length: count - 1 }, (_, i) => (start + 1 + i) % count);
  return { others, you };
}

/** A seat's name, or "You". */
export function seatName(view: TableView, seat: number): string {
  if (seat === view.you) return "You";
  return view.hand?.players[seat]?.name ?? view.seats[seat]?.name ?? `Seat ${seat + 1}`;
}

const n = (v: number) => v.toLocaleString("en-US");

function verb(who: string, plural: string, singular: string): string {
  return `${who} ${who === "You" ? plural : singular}`;
}

export function describeTableEvent(e: TableEvent, view: TableView): string {
  const who = seatName(view, e.seat);
  switch (e.action) {
    case "small_blind":
      return `${verb(who, "post", "posts")} the small blind, ${n(e.amount)}`;
    case "big_blind":
      return `${verb(who, "post", "posts")} the big blind, ${n(e.amount)}`;
    case "fold":
      return verb(who, "fold", "folds");
    case "check":
      return verb(who, "check", "checks");
    case "call":
      return `${verb(who, "call", "calls")} ${n(e.amount)}`;
    case "bet":
      return `${verb(who, "bet", "bets")} ${n(e.to)}`;
    case "raise":
      return `${verb(who, "raise", "raises")} to ${n(e.to)}`;
    default:
      return `${who}: ${e.action}`;
  }
}

function joinNames(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** One line per pot (the main pot first, then side pots), plus who won what overall. */
export function describeTableResult(view: TableView): string[] {
  const result = view.hand?.result;
  if (!result) return [];
  const lines: string[] = [];
  result.pots.forEach((pot, i) => {
    const label = result.pots.length === 1 ? "Pot" : i === 0 ? "Main pot" : `Side pot ${i}`;
    const names = pot.winners.map((s) => seatName(view, s));
    const wins = names.length === 1 ? verb(names[0]!, "win", "wins") : `${joinNames(names.map((x) => (x === "You" ? "you" : x)))} split it`;
    let how = "";
    if (!result.showdown) how = " because everyone else folded";
    else {
      const hands = [...new Set(pot.winners.map((s) => result.hand_names[s]).filter((h): h is string => !!h))];
      if (hands.length === 1) how = ` with ${hands[0]}`;
      else if (hands.length > 1) how = ` (${hands.join(", ")})`;
    }
    lines.push(`${label} of ${n(pot.amount)}: ${wins}${how}.`);
  });
  return lines;
}

/** Net chips for each seat in a finished hand: what it won minus what it put in. */
export function netResults(view: TableView): { seat: number; name: string; net: number }[] {
  const hand = view.hand;
  if (!hand?.result) return [];
  const out: { seat: number; name: string; net: number }[] = [];
  hand.players.forEach((p, seat) => {
    if (!p?.dealt) return;
    out.push({ seat, name: seatName(view, seat), net: (hand.result!.payouts[seat] ?? 0) - p.total_in });
  });
  return out;
}

// ---- timing ----

/** Whole seconds until a deadline, never below 0; null when there is no deadline. */
export function secondsUntil(deadline: string | null, now: number): number | null {
  if (!deadline) return null;
  // The API sends UTC with a "Z"; treat a missing offset as UTC too.
  const iso = /(Z|[+-]\d\d:?\d\d)$/.test(deadline) ? deadline : `${deadline}Z`;
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return null;
  return Math.max(0, Math.ceil((t - now) / 1000));
}

/** The status line above the table: what is happening and what happens next. */
export function tableStatus(view: TableView, now: number): string {
  const hand = view.hand;
  const seated = view.seats.filter(Boolean).length;
  if (view.closed) return "The host closed this table. No more hands will be dealt.";
  if (hand && !hand.result) {
    if (hand.actor === null) return "Dealing the rest of the cards.";
    const left = secondsUntil(hand.turn_deadline, now);
    const who = seatName(view, hand.actor);
    const clock = left === null ? "" : ` ${left}s left.`;
    return hand.actor === view.you ? `Your turn.${clock}` : `Waiting for ${who}.${clock}`;
  }
  const wait = secondsUntil(view.next_hand_at, now);
  if (seated < 2) return "Waiting for a friend to join. Share the invite link below.";
  const you = view.you === null ? null : view.seats[view.you];
  if (you?.away) return "You are sitting out. Press I'm back to be dealt in.";
  if (!view.can_deal) {
    const away = view.seats.some((s) => s?.away);
    return away
      ? "Waiting for at least two players who are here and have chips. Players who are sitting out are not dealt in."
      : "Waiting for at least two players with chips.";
  }
  if (wait !== null && wait > 0) return `Next hand in ${wait}s.`;
  return "Dealing the next hand.";
}
