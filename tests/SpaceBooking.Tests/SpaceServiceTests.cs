using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

public class SpaceServiceTests : IDisposable
{
    private readonly TestDatabase _database = new();
    private readonly SpaceService _spaces;

    public SpaceServiceTests()
    {
        _spaces = new SpaceService(_database.Context);
    }

    [Fact]
    public void Create_stores_the_space()
    {
        var space = _spaces.Create("Studio A", 12);

        using var context = _database.CreateContext();
        var stored = context.Spaces.Single(s => s.Id == space.Id);
        Assert.Equal("Studio A", stored.Name);
        Assert.Equal(12, stored.Capacity);
    }

    [Fact]
    public void Create_rejects_a_duplicate_name()
    {
        _spaces.Create("Studio A", 12);

        Assert.Throws<DuplicateSpaceNameException>(() => _spaces.Create("Studio A", 4));
    }

    [Fact]
    public void Create_trims_the_name()
    {
        var space = _spaces.Create("  Studio A ", 12);

        Assert.Equal("Studio A", space.Name);
    }

    [Fact]
    public void Create_rejects_a_name_that_differs_only_in_case()
    {
        _spaces.Create("Studio A", 12);

        Assert.Throws<DuplicateSpaceNameException>(() => _spaces.Create("studio a", 4));
    }

    [Fact]
    public void Delete_removes_the_space_and_its_bookings()
    {
        var space = _spaces.Create("Studio A", 12);
        var bookings = new BookingService(_database.Context);
        bookings.Create(space.Id, "Ana", "ana@example.com", new DateTime(2030, 1, 1, 9, 0, 0), new DateTime(2030, 1, 1, 10, 0, 0));

        _spaces.Delete(space.Id);

        using var context = _database.CreateContext();
        Assert.Empty(context.Spaces);
        Assert.Empty(context.Bookings);
    }

    public void Dispose() => _database.Dispose();
}
