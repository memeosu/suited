import { describe, expect, it } from "vitest";
import { parseResponse, sizePresets } from "./game";
import { parsePlayer } from "./player";
import {
  describeTableEvent,
  describeTableResult,
  extractInviteCode,
  inviteLink,
  netResults,
  secondsUntil,
  seatName,
  seatOrder,
  tablePreviewSchema,
  tableStatus,
  tableViewSchema,
  telegramShareUrl,
  type TableView,
} from "./tables";

const player = (seat: number, name: string, over: Partial<NonNullable<NonNullable<TableView["hand"]>["players"][number]>> = {}) => ({
  seat,
  dealt: true,
  stack: 1000,
  committed: 0,
  total_in: 0,
  folded: false,
  all_in: false,
  hole: null,
  name,
  ...over,
});

const base: TableView = {
  id: "t1",
  code: "abc123XYZ",
  name: "Friday night",
  small_blind: 50,
  big_blind: 100,
  starting_stack: 5000,
  turn_seconds: 30,
  you: 1,
  host: 0,
  closed: false,
  seats: [
    { seat: 0, player_id: "p0", name: "Ana", stack: 4800, leaving: false, away: false },
    { seat: 1, player_id: "p1", name: "Ben", stack: 5200, leaving: false, away: false },
    null,
    null,
  ],
  hand: null,
  next_hand_at: null,
  can_deal: true,
  can_rebuy: false,
};

const withHand = (hand: Partial<NonNullable<TableView["hand"]>>): TableView => ({
  ...base,
  hand: {
    number: 3,
    button: 0,
    street: "river",
    board: ["2c", "7d", "9h", "Js", "Kd"],
    hole: ["As", "Ah"],
    pot: 400,
    actor: null,
    sequence: 9,
    legal: null,
    players: [player(0, "Ana"), player(1, "Ben"), null, null],
    events: [],
    result: null,
    turn_deadline: null,
    ...hand,
  },
});

describe("inviteLink", () => {
  it("uses the website when no Telegram app is configured", () => {
    expect(inviteLink("abc", { origin: "https://poker.example/" })).toBe("https://poker.example/tables?join=abc");
    expect(inviteLink("abc", { origin: "https://poker.example", telegramAppUrl: "  " })).toBe(
      "https://poker.example/tables?join=abc",
    );
  });

  it("uses the Telegram Mini App link when one is configured", () => {
    expect(inviteLink("abc", { origin: "https://x", telegramAppUrl: "https://t.me/mybot/app" })).toBe(
      "https://t.me/mybot/app?startapp=abc",
    );
    expect(inviteLink("abc", { origin: "https://x", telegramAppUrl: "https://t.me/mybot/app/" })).toBe(
      "https://t.me/mybot/app?startapp=abc",
    );
  });

  it("escapes the code", () => {
    expect(inviteLink("a b&c", { origin: "https://x" })).toBe("https://x/tables?join=a%20b%26c");
  });

  it("builds a Telegram share link that carries the invite", () => {
    const url = telegramShareUrl("https://t.me/mybot/app?startapp=abc");
    expect(url.startsWith("https://t.me/share/url?url=")).toBe(true);
    expect(url).toContain(encodeURIComponent("https://t.me/mybot/app?startapp=abc"));
  });
});

describe("extractInviteCode", () => {
  it("accepts a bare code", () => {
    expect(extractInviteCode("  Ab-_12cd  ")).toBe("Ab-_12cd");
  });

  it("reads website and Telegram links", () => {
    expect(extractInviteCode("https://poker.example/tables?join=Ab-_12cd")).toBe("Ab-_12cd");
    expect(extractInviteCode("https://t.me/mybot/app?startapp=Ab-_12cd")).toBe("Ab-_12cd");
    expect(extractInviteCode("https://poker.example/tables?x=1&join=Ab-_12cd#top")).toBe("Ab-_12cd");
  });

  it("rejects text that is not a code", () => {
    expect(extractInviteCode("")).toBeNull();
    expect(extractInviteCode("hi")).toBeNull();
    expect(extractInviteCode("two words")).toBeNull();
    expect(extractInviteCode("https://poker.example/tables")).toBeNull();
  });
});

describe("seatOrder", () => {
  it("draws the other seats clockwise from yours, with you last", () => {
    expect(seatOrder(0)).toEqual({ others: [1, 2, 3], you: 0 });
    expect(seatOrder(2)).toEqual({ others: [3, 0, 1], you: 2 });
    expect(seatOrder(3)).toEqual({ others: [0, 1, 2], you: 3 });
  });

  it("draws every seat when you are not seated", () => {
    expect(seatOrder(null)).toEqual({ others: [0, 1, 2, 3], you: null });
  });
});

describe("wording", () => {
  it("names players and uses You for yourself", () => {
    const v = withHand({});
    expect(seatName(v, 1)).toBe("You");
    expect(seatName(v, 0)).toBe("Ana");
    expect(describeTableEvent({ street: "preflop", seat: 0, action: "raise", amount: 300, to: 300 }, v)).toBe("Ana raises to 300");
    expect(describeTableEvent({ street: "preflop", seat: 1, action: "call", amount: 250, to: 300 }, v)).toBe("You call 250");
    expect(describeTableEvent({ street: "preflop", seat: 0, action: "small_blind", amount: 50, to: 50 }, v)).toBe(
      "Ana posts the small blind, 50",
    );
    expect(describeTableEvent({ street: "flop", seat: 1, action: "fold", amount: 0, to: 0 }, v)).toBe("You fold");
  });

  it("describes a pot won because everyone folded", () => {
    const v = withHand({
      result: { pots: [{ amount: 150, winners: [0] }], payouts: [150, 0, 0, 0], showdown: false, hand_names: [null, null, null, null] },
    });
    expect(describeTableResult(v)).toEqual(["Pot of 150: Ana wins because everyone else folded."]);
  });

  it("describes main and side pots with hand names and splits", () => {
    const v = withHand({
      players: [player(0, "Ana", { total_in: 500 }), player(1, "Ben", { total_in: 500 }), player(2, "Cy", { total_in: 200 }), null],
      result: {
        pots: [
          { amount: 600, winners: [2] },
          { amount: 600, winners: [0, 1] },
        ],
        payouts: [300, 300, 600, 0],
        showdown: true,
        hand_names: ["Two pair", "Two pair", "Flush", null],
      },
    });
    expect(describeTableResult(v)).toEqual([
      "Main pot of 600: Cy wins with Flush.",
      "Side pot 1 of 600: Ana and you split it with Two pair.",
    ]);
    expect(netResults(v)).toEqual([
      { seat: 0, name: "Ana", net: -200 },
      { seat: 1, name: "You", net: -200 },
      { seat: 2, name: "Cy", net: 400 },
    ]);
  });

  it("says You win when you take the pot", () => {
    const v = withHand({
      result: { pots: [{ amount: 200, winners: [1] }], payouts: [0, 200, 0, 0], showdown: true, hand_names: [null, "Pair of Aces", null, null] },
    });
    expect(describeTableResult(v)).toEqual(["Pot of 200: You win with Pair of Aces."]);
  });
});

describe("timing and status", () => {
  it("counts down to a deadline and never goes below zero", () => {
    const now = Date.parse("2026-01-01T00:00:00Z");
    expect(secondsUntil("2026-01-01T00:00:10Z", now)).toBe(10);
    expect(secondsUntil("2026-01-01T00:00:09.2Z", now)).toBe(10);
    expect(secondsUntil("2025-12-31T23:59:00Z", now)).toBe(0);
    expect(secondsUntil("2026-01-01T00:00:10", now)).toBe(10);
    expect(secondsUntil(null, now)).toBeNull();
    expect(secondsUntil("nonsense", now)).toBeNull();
  });

  it("explains what is happening", () => {
    const now = Date.parse("2026-01-01T00:00:00Z");
    const alone: TableView = { ...base, seats: [base.seats[0] ?? null, null, null, null], you: 0, can_deal: false };
    expect(tableStatus(alone, now)).toMatch(/Waiting for a friend/);
    const soon: TableView = { ...base, next_hand_at: "2026-01-01T00:00:03Z" };
    expect(tableStatus(soon, now)).toBe("Next hand in 3s.");
    const mine = withHand({ actor: 1, turn_deadline: "2026-01-01T00:00:20Z" });
    expect(tableStatus(mine, now)).toBe("Your turn. 20s left.");
    const theirs = withHand({ actor: 0, turn_deadline: "2026-01-01T00:00:20Z" });
    expect(tableStatus(theirs, now)).toBe("Waiting for Ana. 20s left.");
  });

  it("explains a closed table and players sitting out", () => {
    const now = Date.parse("2026-01-01T00:00:00Z");
    expect(tableStatus({ ...base, closed: true, can_deal: false }, now)).toMatch(/host closed this table/);
    const [ana, ben] = [base.seats[0]!, base.seats[1]!];
    const meAway: TableView = { ...base, can_deal: false, seats: [ana, { ...ben, away: true }, null, null] };
    expect(tableStatus(meAway, now)).toMatch(/You are sitting out/);
    const anaAway: TableView = { ...base, can_deal: false, seats: [{ ...ana, away: true }, ben, null, null] };
    expect(tableStatus(anaAway, now)).toMatch(/who are here/);
  });
});

describe("bet presets for tables", () => {
  it("keeps sizes inside the legal range without duplicates", () => {
    const presets = sizePresets({
      committed: [100, 0, 0],
      pot: 150,
      legal: { call_amount: 100, min_to: 200, max_to: 1000 },
    });
    expect(presets.map((p) => p.label)).toEqual(["Minimum", "Half pot", "Pot", "All-in"]);
    expect(presets.every((p) => p.to >= 200 && p.to <= 1000)).toBe(true);
    const short = sizePresets({ committed: [100, 0], pot: 150, legal: { call_amount: 100, min_to: 200, max_to: 200 } });
    expect(short).toEqual([{ label: "All-in", to: 200 }]);
  });
});

describe("schemas", () => {
  it("accepts a well-formed table view", () => {
    expect(parseResponse(tableViewSchema, withHand({}))).toEqual(withHand({}));
  });

  it("rejects a view with a missing field", () => {
    const { id: _id, ...rest } = base;
    void _id;
    expect(() => parseResponse(tableViewSchema, rest)).toThrow(/unexpected reply/);
  });

  it("accepts a preview", () => {
    expect(parseResponse(tablePreviewSchema, { code: "abc", name: "T", seats: ["Ana", null, null, null] }).seats[0]).toBe("Ana");
  });
});

describe("parsePlayer", () => {
  it("reads a saved player and ignores junk", () => {
    expect(parsePlayer(JSON.stringify({ token: "t", id: "i", name: "Ana" }))).toEqual({ token: "t", id: "i", name: "Ana" });
    expect(parsePlayer(JSON.stringify({ token: "t" }))).toBeNull();
    expect(parsePlayer("not json")).toBeNull();
    expect(parsePlayer(null)).toBeNull();
  });
});
