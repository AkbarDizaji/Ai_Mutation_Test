using Microsoft.Extensions.Logging;
using SpaceBooking.Core.Data;
using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Payments;

namespace SpaceBooking.Core.Services;

public sealed class BookingService(
    BookingDbContext db,
    IPaymentGateway gateway,
    RefundPolicy refundPolicy,
    TimeProvider clock,
    ILogger<BookingService> logger)
{
    public Booking Create(int spaceId, string customerName, string customerEmail, DateTime start, DateTime end)
    {
        if (end <= start)
            throw new InvalidBookingPeriodException();

        var space = db.Spaces.Single(s => s.Id == spaceId);
        var overlaps = db.Bookings.Any(b =>
            b.SpaceId == spaceId && b.Status == BookingStatus.Active && b.Start < end && start < b.End);
        if (overlaps)
            throw new BookingOverlapException(spaceId);

        var booking = new Booking
        {
            SpaceId = spaceId,
            CustomerName = customerName,
            CustomerEmail = customerEmail,
            Start = start,
            End = end,
            Status = BookingStatus.Active,
            AmountCents = CalculateAmount(space.HourlyRateCents, start, end),
        };
        db.Bookings.Add(booking);
        db.SaveChanges();
        return booking;
    }

    public void Cancel(int bookingId)
    {
        var booking = db.Bookings.Single(b => b.Id == bookingId);
        if (booking.Status != BookingStatus.Active)
            throw new BookingNotActiveException(bookingId);

        var now = clock.GetUtcNow().UtcDateTime;
        var payment = db.Payments.SingleOrDefault(p => p.BookingId == bookingId && p.Status == PaymentStatus.Captured);
        long refunded = 0;
        if (payment is not null)
        {
            refunded = refundPolicy.CalculateRefund(booking, payment, now);
            if (refunded > 0)
            {
                var result = gateway.Refund(payment.ProviderReference!, refunded);
                if (!result.Succeeded)
                    throw new RefundFailedException(bookingId);

                payment.RefundedCents = refunded;
                payment.Status = refunded == payment.AmountCents ? PaymentStatus.Refunded : PaymentStatus.PartiallyRefunded;
                logger.LogInformation("Refunded {AmountCents} cents for booking {BookingId}", refunded, bookingId);
            }
        }

        booking.Status = BookingStatus.Cancelled;
        booking.CancelledAt = now;
        db.AuditEntries.Add(new AuditEntry
        {
            Action = AuditActions.BookingCancelled,
            BookingId = bookingId,
            AmountCents = refunded,
            At = now,
        });
        db.SaveChanges();
    }

    private static long CalculateAmount(long hourlyRateCents, DateTime start, DateTime end)
    {
        var hours = (long)Math.Ceiling((end - start).TotalHours);
        if (hours <= 0)
            return 0;

        return hours * hourlyRateCents;
    }
}
