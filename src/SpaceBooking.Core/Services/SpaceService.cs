using SpaceBooking.Core.Data;
using SpaceBooking.Core.Domain;

namespace SpaceBooking.Core.Services;

public sealed class SpaceService(BookingDbContext db)
{
    public Space Create(string name, int capacity, long hourlyRateCents = 0, string timeZoneId = "UTC")
    {
        if (hourlyRateCents < 0)
            throw new ArgumentOutOfRangeException(nameof(hourlyRateCents));
        if (db.Spaces.Any(s => s.Name == name))
            throw new DuplicateSpaceNameException(name);

        var space = new Space
        {
            Name = name,
            Capacity = capacity,
            HourlyRateCents = hourlyRateCents,
            TimeZoneId = timeZoneId,
        };
        db.Spaces.Add(space);
        db.SaveChangesOrThrow(() => new DuplicateSpaceNameException(name));
        return space;
    }

    public void Delete(int spaceId)
    {
        var space = db.Spaces.Single(s => s.Id == spaceId);
        var hasPaidBookings = db.Bookings.Any(b =>
            b.SpaceId == spaceId && b.Status == BookingStatus.Active && b.AmountCents > 0);
        if (hasPaidBookings)
            throw new SpaceHasPaidBookingsException(spaceId);

        db.Spaces.Remove(space);
        db.SaveChanges();
    }
}
