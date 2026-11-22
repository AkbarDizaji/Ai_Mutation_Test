import { describe, expect, it } from "vitest";
import { formatPrice } from "../src/price";

describe("formatPrice", () => {
  it("shows free bookings as Free", () => {
    expect(formatPrice(0)).toBe("Free");
  });

  it("formats cents as euros by default", () => {
    expect(formatPrice(1999)).toBe("€19.99");
    expect(formatPrice(150000)).toBe("€1,500.00");
  });

  it("uses the given currency", () => {
    expect(formatPrice(500, "USD")).toBe("$5.00");
  });
});
