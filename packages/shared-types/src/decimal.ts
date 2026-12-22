import Decimal from "decimal.js";

/**
 * Exact decimal transported as a JSON string (API standards §5.1).
 * Quantities and money must never be converted with Number().
 */
export type DecimalString = string & { readonly __brand: "DecimalString" };

const DECIMAL_PATTERN = /^-?\d{1,16}(\.\d{1,6})?$/;

export function isDecimalString(value: string): value is DecimalString {
  return DECIMAL_PATTERN.test(value);
}

export function toDecimalString(value: string): DecimalString {
  if (!isDecimalString(value)) {
    throw new Error(`Not a valid decimal string: ${value}`);
  }
  return value;
}

/** Format for display only. Never feed the result back into calculations or API calls. */
export function formatDecimal(
  value: DecimalString,
  fractionDigits: number,
  locale = "en-US",
): string {
  const fixed = new Decimal(value).toFixed(fractionDigits, Decimal.ROUND_HALF_UP);
  const [intPart = "0", fracPart] = fixed.replace("-", "").split(".");
  const grouped = new Intl.NumberFormat(locale, { useGrouping: true }).format(BigInt(intPart));
  const sign = fixed.startsWith("-") ? "-" : "";
  const decimalSep =
    new Intl.NumberFormat(locale).formatToParts(1.1).find((p) => p.type === "decimal")?.value ??
    ".";
  return fracPart ? `${sign}${grouped}${decimalSep}${fracPart}` : `${sign}${grouped}`;
}
