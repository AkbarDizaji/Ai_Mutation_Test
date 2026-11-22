import { renderBookingCard } from "./booking-card";

const app = document.getElementById("app");
if (app) {
  app.innerHTML = renderBookingCard({
    id: 1,
    spaceName: "Studio A",
    start: new Date(2030, 0, 7, 9, 0),
    end: new Date(2030, 0, 7, 11, 0),
    status: "active",
    amountCents: 3000,
  });
}
