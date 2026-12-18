import { describe, expect, it } from "vitest";
import { ApiError } from "./api";
import {
  answerParts,
  betPresets,
  coachErrorMessage,
  coachResponseSchema,
  coachToolLabel,
  describeDecision,
  describeEvent,
  describeResult,
  percent,
  gameViewSchema,
  parseResponse,
  readCoachStream,
  sourceTarget,
  type CoachCitation,
  type CoachResponse,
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

/** A cited passage with the given ref, as the server sends it. */
function source(ref: string, title = "Rules: short all-in", section = "Why a short all-in does not reopen the betting"): CoachCitation {
  return { ref, title, section, url: `https://poker-equity-engine.vercel.app/about#${ref}`, snippet: "A short all-in..." };
}

describe("coachResponseSchema", () => {
  const reply: CoachResponse = {
    hand_number: 3,
    answer: "Calling was close, so the decision was reasonable.",
    refused: false,
    model: "test-model",
    tool_calls: [{ name: "equity", input: { players: ["AsKs", "??"] }, output: { equity: [0.52, 0.48] }, is_error: false }],
    unverified_numbers: ["55%"],
    citations: [],
  };

  it("accepts a well-formed reply", () => {
    expect(parseResponse(coachResponseSchema, reply)).toEqual(reply);
  });
  it("accepts a polite refusal with no tool calls", () => {
    const refusal = { ...reply, answer: "I can only talk about this hand.", refused: true, tool_calls: [], unverified_numbers: [] };
    expect(parseResponse(coachResponseSchema, refusal)).toEqual(refusal);
  });
  it("reads citations and gives an older reply with none an empty list", () => {
    const cited = { ...reply, citations: [source("S1")] };
    expect(parseResponse(coachResponseSchema, cited).citations).toEqual([source("S1")]);
    const older = { ...reply, citations: undefined };
    expect(parseResponse(coachResponseSchema, older).citations).toEqual([]);
  });
  it("rejects a citation that is missing a field", () => {
    const partial = { ...source("S1"), snippet: undefined };
    expect(() => parseResponse(coachResponseSchema, { ...reply, citations: [partial] })).toThrow(/unexpected reply/);
  });
  it("rejects a reply with a missing or wrong field", () => {
    expect(() => parseResponse(coachResponseSchema, { ...reply, answer: undefined })).toThrow(/unexpected reply/);
    expect(() => parseResponse(coachResponseSchema, { ...reply, refused: "no" })).toThrow(/unexpected reply/);
    expect(() => parseResponse(coachResponseSchema, { ...reply, unverified_numbers: undefined })).toThrow(/unexpected reply/);
  });
  it("rejects a tool call that is missing a field or has a non-object input", () => {
    const [call] = reply.tool_calls;
    expect(() =>
      parseResponse(coachResponseSchema, { ...reply, tool_calls: [{ name: call!.name, input: {}, output: {} }] }),
    ).toThrow(/unexpected reply/);
    expect(() => parseResponse(coachResponseSchema, { ...reply, tool_calls: [{ ...call!, input: [] }] })).toThrow(
      /unexpected reply/,
    );
  });
});

describe("coachToolLabel", () => {
  it("gives the engine tools plain names", () => {
    expect(["review_hand", "equity", "parse_range", "pushfold_chart"].map(coachToolLabel)).toEqual([
      "Hand review",
      "Equity",
      "Range size",
      "Push/fold chart",
    ]);
  });
  it("shows an unknown tool as it was named", () => {
    expect(coachToolLabel("constructor")).toBe("constructor");
  });
});

describe("coachErrorMessage", () => {
  it("explains each coach failure in plain words", () => {
    const message = (status: number) => coachErrorMessage(new ApiError("unused", status));
    expect(message(503)).toBe("The coach is not switched on for this site.");
    expect(message(429)).toBe("That's a lot of questions at once. Wait a few seconds and ask again.");
    expect(message(502)).toBe("The coach couldn't answer just now. Try again in a moment.");
    expect(message(409)).toBe("The coach can only answer once this hand is over.");
  });
  it("shows the server's own words for a limit or a busy coach", () => {
    const quota = "you have asked the most coach questions allowed today";
    expect(coachErrorMessage(new ApiError("Too many requests.", 429, quota))).toBe(quota);
    expect(coachErrorMessage(new ApiError("x", 503, "the coach is busy, try again shortly"))).toBe(
      "the coach is busy, try again shortly",
    );
    expect(coachErrorMessage(new ApiError("x", 429))).toBe("That's a lot of questions at once. Wait a few seconds and ask again.");
  });
  it("keeps its own wording for other failures even when the server sent details", () => {
    expect(coachErrorMessage(new ApiError("Server error (502).", 502, "the coach is unavailable, try again later"))).toBe(
      "The coach couldn't answer just now. Try again in a moment.",
    );
  });
  it("falls back to the general message for anything else", () => {
    expect(coachErrorMessage(new ApiError("Server error (500).", 500))).toBe("Server error (500).");
    expect(coachErrorMessage(new Error("boom"))).toBe("boom");
    expect(coachErrorMessage("nope")).toBe("Unexpected error.");
  });
});

describe("answerParts", () => {
  const first = source("S1", "Glossary", "Equity");
  const second = source("S2", "Rules", "Pot odds");

  it("leaves an answer with no markers as one text part", () => {
    expect(answerParts("Plain answer.", [first])).toEqual([{ kind: "text", text: "Plain answer." }]);
    expect(answerParts("", [])).toEqual([]);
  });
  it("turns a known ref into a numbered source, keeping the space before it", () => {
    expect(answerParts("Odds rise. [S1]", [first])).toEqual([
      { kind: "text", text: "Odds rise. " },
      { kind: "cite", number: 1, source: first },
    ]);
  });
  it("numbers sources by their place in the list, not by ref", () => {
    // The server lists sources in the order the answer first uses them, so S2 can come first.
    expect(answerParts("Odds rise.[S2][S1] Then more.", [second, first])).toEqual([
      { kind: "text", text: "Odds rise." },
      { kind: "cite", number: 1, source: second },
      { kind: "cite", number: 2, source: first },
      { kind: "text", text: " Then more." },
    ]);
  });
  it("keeps a marker with no matching source as text", () => {
    expect(answerParts("Odds [S9] rise.", [first])).toEqual([{ kind: "text", text: "Odds [S9] rise." }]);
    expect(answerParts("Odds [S9] rise. [S1]", [first])).toEqual([
      { kind: "text", text: "Odds [S9] rise. " },
      { kind: "cite", number: 1, source: first },
    ]);
  });
  it("keeps other bracket text as text", () => {
    expect(answerParts("See [note] and [S1x].", [first])).toEqual([{ kind: "text", text: "See [note] and [S1x]." }]);
  });
});

describe("sourceTarget", () => {
  it("turns links to this site into paths on the current origin", () => {
    expect(sourceTarget("https://poker-equity-engine.vercel.app/about#term-equity")).toEqual({
      kind: "internal",
      path: "/about#term-equity",
    });
  });
  it("keeps any other web address as it is", () => {
    expect(sourceTarget("https://github.com/memeosu/poker-equity-engine/blob/main/docs/RULES.md#x")).toEqual({
      kind: "external",
      href: "https://github.com/memeosu/poker-equity-engine/blob/main/docs/RULES.md#x",
    });
  });
  it("makes no link of anything that is not a web address", () => {
    expect(sourceTarget("javascript:alert(1)")).toBeNull();
    expect(sourceTarget("not a url")).toBeNull();
  });
});

describe("readCoachStream", () => {
  const answer = {
    hand_number: 1,
    answer: "Fold the river.",
    refused: false,
    model: "m",
    tool_calls: [],
    unverified_numbers: [],
    citations: [],
  };
  const streamOf = (...pieces: string[]) =>
    new ReadableStream<Uint8Array>({
      start(controller) {
        const enc = new TextEncoder();
        for (const p of pieces) controller.enqueue(enc.encode(p));
        controller.close();
      },
    });

  it("passes progress on and returns the checked answer, even when events are split", async () => {
    const seen: string[] = [];
    const text =
      'event: tool\ndata: {"type":"tool","name":"read_opponent"}\n\n' +
      ": still working\n\n" +
      'event: text\ndata: {"type":"text","delta":"Fold "}\n\n' +
      'event: reset\ndata: {"type":"reset"}\n\n' +
      `event: done\ndata: ${JSON.stringify({ type: "done", answer })}\n\n`;
    const cut = text.length / 3;
    const reply = await readCoachStream(streamOf(text.slice(0, cut), text.slice(cut)), (e) =>
      seen.push(e.type === "tool" ? `tool:${e.name}` : e.type === "text" ? `text:${e.delta}` : e.type),
    );
    expect(seen).toEqual(["tool:read_opponent", "text:Fold ", "reset"]);
    expect(reply.answer).toBe("Fold the river.");
  });

  it("turns an error event into an ApiError with its status", async () => {
    const body = 'data: {"type":"error","status":502,"detail":"the coach is unavailable, try again later"}\n\n';
    await expect(readCoachStream(streamOf(body), () => {})).rejects.toMatchObject({ status: 502 });
  });

  it("fails when the stream ends without an answer", async () => {
    await expect(readCoachStream(streamOf('data: {"type":"text","delta":"x"}\n\n'), () => {})).rejects.toThrow(
      /stopped before it finished/,
    );
  });
});
