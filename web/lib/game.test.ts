import { describe, expect, it } from "vitest";
import {
  betPresets,
  describeDecision,
  describeEvent,
  describeResult,
  percent,
  gameViewSchema,
  parseResponse,
  type GameView,
  type ReviewDecision,
} from "./game";
import { parseSession } from "./session";

const base: GameView = {
  id: "g",
  style: "balanced",
  hand_number: 1,
  seat: 0,
  button: 0,
  small_blind: 50,
  big_blind: 100,
  street: "preflop",
  board: [],
  hole: ["As", "Ah"],
  opponent_hole: null,
  stacks: [9950, 9900],
  committed: [50, 100],
  pot: 150,
  actor: 0,
  sequence: 0,
  legal: { actions: ["fold", "call", "raise"], call_amount: 50, min_to: 200, max_to: 10000 },
  events: [],
  result: null,
  match_winner: null,
};

describe("gameViewSchema", () => {
  it("accepts a well-formed view", () => {
    expect(parseResponse(gameViewSchema, base)).toEqual(base);
  });
  it("rejects a view with a wrong or missing field", () => {
    expect(() => parseResponse(gameViewSchema, { ...base, pot: "150" })).toThrow(/unexpected reply/);
    expect(() => parseResponse(gameViewSchema, { ...base, hole: undefined })).toThrow(/unexpected reply/);
  });
});

describe("betPresets", () => {
  it("sizes raises from the pot after calling", () => {
    expect(betPresets(base)).toEqual([
      { label: "Half pot", to: 200 },
      { label: "Pot", to: 300 },
      { label: "All-in", to: 10000 },
    ]);
  });
  it("shows only all-in when that is the single legal size", () => {
    const short = { ...base, legal: { ...base.legal!, min_to: 450, max_to: 450 } };
    expect(betPresets(short)).toEqual([{ label: "All-in", to: 450 }]);
  });
  it("offers nothing when raising is not allowed", () => {
    expect(betPresets({ ...base, legal: { ...base.legal!, min_to: 0, max_to: 0 } })).toEqual([]);
  });
});

describe("wording", () => {
  it("uses the right verb form for each seat", () => {
    const raise = { street: "preflop", action: "raise", amount: 250, to: 300 } as const;
    expect(describeEvent({ ...raise, seat: 0 })).toBe("You raise to 300");
    expect(describeEvent({ ...raise, seat: 1 })).toBe("Computer raises to 300");
  });
  it("explains folds, showdowns and split pots", () => {
    const result = { winners: [0], pot: 400, payouts: [400, 0], showdown: false, hand_names: null };
    expect(describeResult({ ...base, result })).toBe("The computer folded. You win the pot of 400.");
    const shown = { ...result, winners: [1], showdown: true, hand_names: ["Pair", "Flush"] };
    expect(describeResult({ ...base, result: shown })).toBe("The computer wins the pot of 400. Its Flush beats your Pair.");
    const split = { ...shown, winners: [0, 1], hand_names: ["Straight", "Straight"] };
    expect(describeResult({ ...base, result: split })).toBe("Split pot. You both have Straight.");
  });
});

describe("parseSession", () => {
  it("ignores anything that is not a saved game", () => {
    for (const raw of [null, "", "not json", "null", "[]", '{"id":1,"token":"t"}']) {
      expect(parseSession(raw)).toBeNull();
    }
    expect(parseSession('{"id":"a","token":"b","extra":1}')).toEqual({ id: "a", token: "b" });
  });
});

describe("percent", () => {
  it("never rounds a possible result to 0% or 100%", () => {
    expect([0, 0.002, 0.333, 0.998, 1].map(percent)).toEqual(["0%", "under 1%", "33%", "over 99%", "100%"]);
  });
});

describe("describeDecision", () => {
  const call: ReviewDecision = {
    action: "call",
    amount: 200,
    to: 200,
    call_amount: 200,
    price: 1 / 3,
    verdict: "below",
  };

  it("states the price of calling and how equity compared", () => {
    expect(describeDecision(call)).toEqual({
      did: "You called 200.",
      price: "Calling needed 33% to break even. Your equity was below that against both.",
    });
  });

  it("does not judge a raise as if it were a call", () => {
    const text = describeDecision({ ...call, action: "raise", to: 900, verdict: "depends" });
    expect(text.did).toBe("You raised to 900.");
    expect(text.price).toMatch(/^Just calling needed 33%.*depends on which hands you assume/);
  });

  it("gives no price when there was nothing to call", () => {
    const check: ReviewDecision = { ...call, action: "check", call_amount: 0, price: null, verdict: null };
    expect(describeDecision(check)).toEqual({ did: "You checked.", price: null });
  });
});
