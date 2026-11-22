import { describe, expect, it } from "vitest";
import { renderBookingCard } from "../src/booking-card";

const base = {
  id: 7,
  spaceName: "Studio A",
  start: new Date(2030, 0, 7, 9, 0),
  end: new Date(2030, 0, 7, 11, 0),
  amountCents: 3000,
};

describe("renderBookingCard", () => {
  it("shows a cancel button for active bookings", () => {
    const html = renderBookingCard({ ...base, status: "active" });
    expect(html).toContain('data-test="cancel-booking" data-id="7"');
    expect(html).toContain("09:00–11:00");
  });

  it("shows the booking price", () => {
    expect(renderBookingCard({ ...base, status: "active" })).toContain('<p data-test="booking-price">€30.00</p>');
  });

  it("hides the cancel button for cancelled bookings", () => {
    expect(renderBookingCard({ ...base, status: "cancelled" })).not.toContain("cancel-booking");
  });
});
