using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Features;
using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

public class CancellationTests : IDisposable
{
    private readonly TestServices _services = new(FeatureFlags.PartialLateRefunds);
    private readonly Space _space;

    public CancellationTests()
    {
        _space = _services.Spaces.Create("Studio A", 12, hourlyRateCents: 2000);

        // Another customer's paid booking, so refunds have to pick the right payment.
        var other = Book(TestServices.Now.AddDays(10), "bo@example.com");
        _services.Payments.Charge(other.Id);
    }

    [Fact]
    public void Cancel_well_before_the_start_refunds_the_full_amount()
    {
        var booking = Book(TestServices.Now.AddDays(3));
        var payment = _services.Payments.Charge(booking.Id);

        _services.Bookings.Cancel(booking.Id);

        Assert.Equal([(payment.ProviderReference!, 4000L)], _services.Gateway.Refunds);
        using var context = _services.Database.CreateContext();
        Assert.Equal(4000, context.Payments.Single(p => p.Id == payment.Id).RefundedCents);
        var stored = context.Bookings.Single(b => b.Id == booking.Id);
        Assert.Equal(BookingStatus.Cancelled, stored.Status);
        Assert.Equal(TestServices.Now, stored.CancelledAt);
    }

    [Fact]
    public void Cancel_exactly_one_day_before_the_start_still_refunds_in_full()
    {
        var booking = Book(TestServices.Now.AddHours(24));
        _services.Payments.Charge(booking.Id);

        _services.Bookings.Cancel(booking.Id);

        Assert.Equal(4000, Assert.Single(_services.Gateway.Refunds).AmountCents);
    }

    [Fact]
    public void Cancel_less_than_a_day_before_the_start_refunds_half()
    {
        var booking = Book(TestServices.Now.AddHours(23));
        var payment = _services.Payments.Charge(booking.Id);

        _services.Bookings.Cancel(booking.Id);

        Assert.Equal([(payment.ProviderReference!, 2000L)], _services.Gateway.Refunds);
        using var context = _services.Database.CreateContext();
        Assert.Equal(2000, context.Payments.Single(p => p.Id == payment.Id).RefundedCents);
        Assert.Equal(BookingStatus.Cancelled, context.Bookings.Single(b => b.Id == booking.Id).Status);
    }

    [Fact]
    public void Cancel_after_a_declined_payment_refunds_nothing()
    {
        var booking = Book(TestServices.Now.AddDays(3));
        _services.Gateway.DeclineCharges = true;
        Assert.Throws<PaymentDeclinedException>(() => _services.Payments.Charge(booking.Id));

        _services.Bookings.Cancel(booking.Id);

        Assert.Empty(_services.Gateway.Refunds);
    }

    private Booking Book(DateTime start, string email = "ana@example.com") =>
        _services.Bookings.Create(_space.Id, "Customer", email, start, start.AddHours(2));

    public void Dispose() => _services.Dispose();
}
