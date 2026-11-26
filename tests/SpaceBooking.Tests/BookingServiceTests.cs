using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

public class BookingServiceTests : IDisposable
{
    private static readonly DateTime Monday9 = new(2030, 1, 7, 9, 0, 0);

    private readonly TestServices _services = new();
    private readonly BookingService _bookings;
    private readonly Space _space;

    public BookingServiceTests()
    {
        _space = _services.Spaces.Create("Studio A", 12);
        _bookings = _services.Bookings;
    }

    [Fact]
    public void Create_stores_an_active_booking()
    {
        var booking = _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));

        using var context = _services.Database.CreateContext();
        var stored = context.Bookings.Single(b => b.Id == booking.Id);
        Assert.Equal(BookingStatus.Active, stored.Status);
        Assert.Equal(Monday9, stored.Start);
        Assert.Equal(Monday9.AddHours(2), stored.End);
        Assert.Equal("ana@example.com", stored.CustomerEmail);
        Assert.Equal(0, stored.AmountCents);
    }

    [Fact]
    public void Create_charges_the_hourly_rate_per_started_hour()
    {
        var studio = _services.Spaces.Create("Studio P", 6, hourlyRateCents: 1500);

        var twoHours = _bookings.Create(studio.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
        var ninetyMinutes = _bookings.Create(studio.Id, "Bo", "bo@example.com", Monday9.AddHours(3), Monday9.AddHours(4.5));

        Assert.Equal(3000, twoHours.AmountCents);
        Assert.Equal(3000, ninetyMinutes.AmountCents);
    }

    [Fact]
    public void Create_rejects_a_booking_that_ends_before_it_starts()
    {
        Assert.Throws<InvalidBookingPeriodException>(
            () => _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9));
    }

    [Fact]
    public void Create_rejects_an_overlapping_booking()
    {
        _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));

        Assert.Throws<BookingOverlapException>(
            () => _bookings.Create(_space.Id, "Bo", "bo@example.com", Monday9.AddHours(1), Monday9.AddHours(3)));
    }

    [Fact]
    public void Create_allows_back_to_back_bookings()
    {
        _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));

        var next = _bookings.Create(_space.Id, "Bo", "bo@example.com", Monday9.AddHours(2), Monday9.AddHours(3));

        Assert.Equal(BookingStatus.Active, next.Status);
    }

    [Fact]
    public void Create_ignores_cancelled_bookings_when_checking_overlap()
    {
        var first = _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
        _bookings.Cancel(first.Id);

        var second = _bookings.Create(_space.Id, "Bo", "bo@example.com", Monday9, Monday9.AddHours(2));

        Assert.Equal(BookingStatus.Active, second.Status);
    }

    [Fact]
    public void Create_limits_how_many_active_bookings_a_customer_holds()
    {
        _bookings.Create(_space.Id, "Bo", "bo@example.com", Monday9, Monday9.AddHours(1));
        for (var day = 1; day <= 3; day++)
            _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9.AddDays(day), Monday9.AddDays(day).AddHours(1));

        var error = Assert.Throws<BookingLimitReachedException>(
            () => _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9.AddDays(4), Monday9.AddDays(4).AddHours(1)));

        Assert.Equal("booking_limit_reached", error.Code);
    }

    [Fact]
    public void Cancel_marks_the_booking_cancelled()
    {
        var booking = _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));

        _bookings.Cancel(booking.Id);

        using var context = _services.Database.CreateContext();
        var stored = context.Bookings.Single(b => b.Id == booking.Id);
        Assert.Equal(BookingStatus.Cancelled, stored.Status);
        Assert.Equal(TestServices.Now, stored.CancelledAt);
        Assert.Empty(_services.Gateway.Refunds);
    }

    [Fact]
    public void Cancel_twice_is_rejected()
    {
        var booking = _bookings.Create(_space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
        _bookings.Cancel(booking.Id);

        Assert.Throws<BookingNotActiveException>(() => _bookings.Cancel(booking.Id));
    }

    public void Dispose() => _services.Dispose();
}
