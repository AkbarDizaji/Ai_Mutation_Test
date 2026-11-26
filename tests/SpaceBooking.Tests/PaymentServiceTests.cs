using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Services;

namespace SpaceBooking.Tests;

public class PaymentServiceTests : IDisposable
{
    private static readonly DateTime Monday9 = new(2030, 1, 7, 9, 0, 0);

    private readonly TestServices _services = new();
    private readonly Booking _booking;

    public PaymentServiceTests()
    {
        var space = _services.Spaces.Create("Studio A", 12, hourlyRateCents: 2000);
        _booking = _services.Bookings.Create(space.Id, "Ana", "ana@example.com", Monday9, Monday9.AddHours(2));
    }

    [Fact]
    public void Charge_captures_the_booking_amount()
    {
        var payment = _services.Payments.Charge(_booking.Id);

        Assert.Equal([("ana@example.com", 4000L)], _services.Gateway.Charges);
        using var context = _services.Database.CreateContext();
        var stored = context.Payments.Single(p => p.Id == payment.Id);
        Assert.Equal(_booking.Id, stored.BookingId);
        Assert.Equal(4000, stored.AmountCents);
        Assert.Equal(4000, stored.CapturedCents);
        Assert.Equal(PaymentStatus.Captured, stored.Status);
        Assert.Equal("ch_1", stored.ProviderReference);
    }

    [Fact]
    public void Charge_with_a_deposit_captures_only_the_deposit()
    {
        var payment = _services.Payments.Charge(_booking.Id, depositCents: 1000);

        Assert.Equal([("ana@example.com", 1000L)], _services.Gateway.Charges);
        using var context = _services.Database.CreateContext();
        var stored = context.Payments.Single(p => p.Id == payment.Id);
        Assert.Equal(4000, stored.AmountCents);
        Assert.Equal(1000, stored.CapturedCents);
    }

    [Fact]
    public void Charge_waits_until_the_gateway_settles()
    {
        _services.Gateway.PendingChecks = 2;

        var payment = _services.Payments.Charge(_booking.Id);

        Assert.Equal(PaymentStatus.Captured, payment.Status);
    }

    [Fact]
    public void Charge_declined_by_the_gateway_marks_the_payment_failed()
    {
        _services.Gateway.DeclineCharges = true;

        Assert.Throws<PaymentDeclinedException>(() => _services.Payments.Charge(_booking.Id));

        using var context = _services.Database.CreateContext();
        Assert.Equal(PaymentStatus.Failed, context.Payments.Single(p => p.BookingId == _booking.Id).Status);
    }

    [Fact]
    public void Charge_twice_is_rejected_without_charging_again()
    {
        _services.Payments.Charge(_booking.Id);

        Assert.Throws<BookingAlreadyPaidException>(() => _services.Payments.Charge(_booking.Id));
        Assert.Single(_services.Gateway.Charges);
    }

    [Fact]
    public void Each_booking_is_charged_separately()
    {
        var space = _services.Spaces.Create("Studio B", 4, hourlyRateCents: 500);
        var other = _services.Bookings.Create(space.Id, "Bo", "bo@example.com", Monday9, Monday9.AddHours(1));

        _services.Payments.Charge(_booking.Id);
        var second = _services.Payments.Charge(other.Id);

        Assert.Equal(PaymentStatus.Captured, second.Status);
        Assert.Equal(500, second.AmountCents);
    }

    public void Dispose() => _services.Dispose();
}
