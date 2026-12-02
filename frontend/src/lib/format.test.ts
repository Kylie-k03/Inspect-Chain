import { describe, expect, it } from "vitest";
import { fractionToPercent, groupFingerprint, percentToFraction, toSixDecimals } from "./format";

describe("percentToFraction (exact, no floats)", () => {
  it.each([
    ["5", "0.050000"], ["100", "1.000000"], ["0", "0.000000"], ["2.5", "0.025000"],
    ["0.1", "0.001000"], ["33.3333", "0.333333"], [" 7 ", "0.070000"],
  ])("%s%% -> %s", (input, out) => expect(percentToFraction(input)).toBe(out));

  it.each(["", "abc", "-5", "100.0001", "101", "5%", "1e2", "0.12345", "1,5"])("rejects %s", (bad) =>
    expect(percentToFraction(bad)).toBeNull());

  it("avoids float drift that 0.1 + 0.2 style math would cause", () => {
    expect(percentToFraction("0.3")).toBe("0.003000");
    expect(percentToFraction("29.0001")).toBe("0.290001");
  });
});

describe("toSixDecimals", () => {
  it.each([["2", "2.000000"], ["2.5", "2.500000"], ["0.000001", "0.000001"], ["10", "10.000000"]])(
    "%s -> %s", (i, o) => expect(toSixDecimals(i)).toBe(o));
  it.each(["2.0000001", "x", "-1", ""])("rejects %s", (bad) => expect(toSixDecimals(bad)).toBeNull());
});

describe("fractionToPercent", () => {
  it.each([
    ["0.050000", "5.0%"], ["0.066667", "6.7%"], ["1.000000", "100.0%"], ["0.000000", "0.0%"],
    ["0.000500", "0.0%"], ["0.001500", "0.2%"], ["0.333333", "33.3%"],
  ])("%s -> %s", (i, o) => expect(fractionToPercent(i)).toBe(o));
  it("shows a dash for missing values", () => {
    expect(fractionToPercent(null)).toBe("–");
    expect(fractionToPercent("0.05")).toBe("–");
  });
});

it("groups fingerprints in fours", () => {
  expect(groupFingerprint("B4789E9C48E73079")).toBe("B478 9E9C 48E7 3079");
});
