using Microsoft.EntityFrameworkCore;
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

        var activeBookings = db.Database
            .SqlQuery<int>($"""SELECT COUNT(*) AS "Value" FROM "Bookings" WHERE "CustomerEmail" = {customerEmail} AND "Status" = 0""")
            .Single();
        if (activeBookings >= BookingPolicy.MaxActiveBookingsPerCustomer)
            throw new BookingLimitReachedException(customerEmail, BookingPolicy.MaxActiveBookingsPerCustomer);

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
        var booking = db.Bookings.Include(b => b.Space).Single(b => b.Id == bookingId);
        if (booking.Status != BookingStatus.Active)
            throw new BookingNotActiveException(bookingId);

        var now = clock.GetUtcNow().UtcDateTime;
        var payment = db.Payments.SingleOrDefault(p => p.BookingId == bookingId && p.Status == PaymentStatus.Captured);
        var refund = payment is null ? 0 : refundPolicy.CalculateRefund(booking, payment, now);

        booking.Status = BookingStatus.Cancelled;
        booking.CancelledAt = now;
        db.AuditEntries.Add(new AuditEntry
        {
            Action = AuditActions.BookingCancelled,
            BookingId = bookingId,
            AmountCents = refund,
            At = now,
        });
        db.SaveChanges();

        if (refund > 0)
        {
            var result = gateway.Refund(payment!.ProviderReference!, refund);
            if (!result.Succeeded)
                throw new RefundFailedException(bookingId);

            payment.RefundedCents = refund;
            payment.Status = refund == payment.CapturedCents ? PaymentStatus.Refunded : PaymentStatus.PartiallyRefunded;
            logger.LogInformation("Refunded {AmountCents} cents for booking {BookingId}", refund, bookingId);
            db.SaveChanges();
        }
    }

    private static long CalculateAmount(long hourlyRateCents, DateTime start, DateTime end)
    {
        var hours = (long)Math.Ceiling((end - start).TotalHours);
        if (hours <= 0)
            return 0;

        return hours * hourlyRateCents;
    }
}
