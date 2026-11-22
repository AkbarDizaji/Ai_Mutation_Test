import { describe, expect, it } from "vitest";
import { formatTime, formatTimeRange } from "../src/format";

describe("formatTime", () => {
  it("pads hours and minutes", () => {
    expect(formatTime(new Date(2030, 0, 7, 9, 5))).toBe("09:05");
  });

  it("formats a range with an en dash", () => {
    expect(formatTimeRange(new Date(2030, 0, 7, 9, 0), new Date(2030, 0, 7, 17, 30))).toBe("09:00–17:30");
  });
});
