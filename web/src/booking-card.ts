import { formatTimeRange } from "./format";

export interface BookingView {
  id: number;
  spaceName: string;
  start: Date;
  end: Date;
  status: "active" | "cancelled";
}

export function renderBookingCard(booking: BookingView): string {
  const cancel =
    booking.status === "active"
      ? `<button data-test="cancel-booking" data-id="${booking.id}">Cancel</button>`
      : "";
  return `<article class="booking">
  <h2>${booking.spaceName}</h2>
  <p data-test="booking-time">${formatTimeRange(booking.start, booking.end)}</p>
  ${cancel}
</article>`;
}
