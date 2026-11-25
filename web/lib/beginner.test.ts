import { describe, expect, it } from "vitest";
import { HAND_CLASSES, RANGE_PRESETS, describeHand } from "./hands";
import { outOf100, verdict } from "./verdict";

describe("describeHand", () => {
  it("names pairs, suited and offsuit hands in plain English", () => {
    expect(describeHand("AA")).toBe("Pocket Aces");
    expect(describeHand("66")).toBe("Pocket Sixes");
    expect(describeHand("AKs")).toBe("Ace-King suited");
    expect(describeHand("T9o")).toBe("Ten-Nine offsuit");
  });
  it("describes every one of the 169 classes without leaking raw codes", () => {
    for (const l of HAND_CLASSES) expect(describeHand(l)).toMatch(/^[A-Z][a-z]/);
  });
});

describe("range presets", () => {
  it("have unique ids and non-empty text", () => {
    expect(new Set(RANGE_PRESETS.map((p) => p.id)).size).toBe(RANGE_PRESETS.length);
    for (const p of RANGE_PRESETS) expect(p.text.length).toBeGreaterThan(0);
  });
  it("the 'any two cards' preset lists all 169 classes", () => {
    const any = RANGE_PRESETS.find((p) => p.id === "any");
    expect(any?.text.split(", ")).toHaveLength(169);
  });
});

describe("verdict", () => {
  it("rates heads-up equities sensibly", () => {
    expect(verdict(0.82, 2).headline).toBe("Huge favorite");
    expect(verdict(0.7, 2).headline).toBe("Favorite");
    expect(verdict(0.56, 2).headline).toBe("Slight favorite");
    expect(verdict(0.5, 2).headline).toBe("About a coin flip");
    expect(verdict(0.44, 2).headline).toBe("Slight underdog");
    expect(verdict(0.25, 2).headline).toBe("Underdog");
    expect(verdict(0.05, 2).headline).toBe("Long shot");
  });
  it("judges multiway pots against a fair share", () => {
    expect(verdict(0.33, 3).tone).toBe("even");
    expect(verdict(0.6, 3).tone).toBe("good");
    expect(verdict(0.1, 3).tone).toBe("bad");
  });
  it("tones match", () => {
    expect(verdict(0.9, 2).tone).toBe("good");
    expect(verdict(0.1, 2).tone).toBe("bad");
  });
});

describe("outOf100", () => {
  it("rounds to whole numbers", () => {
    expect(outOf100(0.8206)).toBe("82 out of every 100");
  });
});
