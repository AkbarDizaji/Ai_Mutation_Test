using Microsoft.Extensions.Logging.Abstractions;
using SpaceBooking.Core.Features;
using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

/// <summary>Wires the services against an in-memory database, a fake gateway and a fixed clock.</summary>
public sealed class TestServices : IDisposable
{
    public static readonly DateTime Now = new(2030, 1, 1, 9, 0, 0, DateTimeKind.Utc);

    public TestServices(params string[] enabledFlags)
    {
        Spaces = new SpaceService(Database.Context);
        Payments = new PaymentService(Database.Context, Gateway);
        Bookings = new BookingService(
            Database.Context,
            Gateway,
            new RefundPolicy(new StaticFeatureFlags(enabledFlags)),
            Clock,
            NullLogger<BookingService>.Instance);
    }

    public TestDatabase Database { get; } = new();
    public FakePaymentGateway Gateway { get; } = new();
    public FixedClock Clock { get; } = new(Now);
    public SpaceService Spaces { get; }
    public BookingService Bookings { get; }
    public PaymentService Payments { get; }

    public void Dispose() => Database.Dispose();
}
