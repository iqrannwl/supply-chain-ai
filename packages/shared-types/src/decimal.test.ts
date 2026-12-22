import { describe, expect, it } from "vitest";

import { formatDecimal, isDecimalString, toDecimalString } from "./decimal";

describe("DecimalString", () => {
  it("accepts API decimal strings", () => {
    expect(isDecimalString("12.500000")).toBe(true);
    expect(isDecimalString("-3")).toBe(true);
    expect(isDecimalString("10450.0000")).toBe(true);
  });

  it("rejects numbers in exponent or invalid form", () => {
    expect(isDecimalString("1e5")).toBe(false);
    expect(isDecimalString("1.2345678")).toBe(false);
    expect(isDecimalString("abc")).toBe(false);
    expect(() => toDecimalString("0.1.2")).toThrow();
  });

  it("formats without floating-point error", () => {
    expect(formatDecimal(toDecimalString("0.300000"), 2)).toBe("0.30");
    expect(formatDecimal(toDecimalString("9007199254740993.25"), 2)).toBe(
      "9,007,199,254,740,993.25",
    );
    expect(formatDecimal(toDecimalString("-1234.5"), 2)).toBe("-1,234.50");
    expect(formatDecimal(toDecimalString("2.345"), 2)).toBe("2.35");
  });
});
