using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

public class SpaceServiceTests : IDisposable
{
    private static readonly DateTime Monday9 = new(2030, 1, 7, 9, 0, 0);

    private readonly TestServices _services = new();

    [Fact]
    public void Create_stores_the_space()
    {
        var space = _services.Spaces.Create("Studio A", 12, hourlyRateCents: 2500, timeZoneId: "Europe/Amsterdam");

        using var context = _services.Database.CreateContext();
        var stored = context.Spaces.Single(s => s.Id == space.Id);
        Assert.Equal("Studio A", stored.Name);
        Assert.Equal(12, stored.Capacity);
        Assert.Equal(2500, stored.HourlyRateCents);
        Assert.Equal("Europe/Amsterdam", stored.TimeZoneId);
    }

    [Fact]
    public void Create_rejects_a_duplicate_name()
    {
        _services.Spaces.Create("Studio A", 12);

        Assert.Throws<DuplicateSpaceNameException>(() => _services.Spaces.Create("Studio A", 4));
    }

    [Fact]
    public void Delete_removes_the_space_and_its_bookings()
    {
        var space = _services.Spaces.Create("Studio A", 12);
        _services.Bookings.Create(space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(1));

        _services.Spaces.Delete(space.Id);

        using var context = _services.Database.CreateContext();
        Assert.Empty(context.Spaces);
        Assert.Empty(context.Bookings);
    }

    [Fact]
    public void Delete_is_rejected_while_the_space_has_an_active_paid_booking()
    {
        var paid = _services.Spaces.Create("Studio A", 12, hourlyRateCents: 1500);
        var free = _services.Spaces.Create("Studio B", 4);
        _services.Bookings.Create(paid.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
        _services.Bookings.Create(free.Id, "Bo", "bo@example.com", Monday9, Monday9.AddHours(2));

        Assert.Throws<SpaceHasPaidBookingsException>(() => _services.Spaces.Delete(paid.Id));

        using var context = _services.Database.CreateContext();
        Assert.Contains(context.Spaces, s => s.Id == paid.Id);
    }

    [Fact]
    public void Delete_is_allowed_once_paid_bookings_are_cancelled()
    {
        var space = _services.Spaces.Create("Studio A", 12, hourlyRateCents: 1500);
        var booking = _services.Bookings.Create(space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
        _services.Bookings.Cancel(booking.Id);

        _services.Spaces.Delete(space.Id);

        using var context = _services.Database.CreateContext();
        Assert.Empty(context.Spaces);
    }

    public void Dispose() => _services.Dispose();
}
