using SpaceBooking.Core.Data;
using SpaceBooking.Core.Domain;

namespace SpaceBooking.Core.Services;

public sealed class BookingService(BookingDbContext db)
{
    public Booking Create(int spaceId, string customerName, string customerEmail, DateTime start, DateTime end)
    {
        if (end <= start)
            throw new InvalidBookingPeriodException();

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

        booking.Status = BookingStatus.Cancelled;
        db.SaveChanges();
    }
}
