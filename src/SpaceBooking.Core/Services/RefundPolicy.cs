using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Features;

namespace SpaceBooking.Core.Services;

public sealed class RefundPolicy(IFeatureFlags features)
{
    public long CalculateRefund(Booking booking, Payment payment, DateTime now)
    {
        var timeZone = TimeZoneInfo.FindSystemTimeZoneById(booking.Space!.TimeZoneId);
        var startUtc = TimeZoneInfo.ConvertTimeToUtc(DateTime.SpecifyKind(booking.Start, DateTimeKind.Unspecified), timeZone);
        if (startUtc - now >= BookingPolicy.FreeCancellationWindow)
            return payment.CapturedCents;

        if (features.IsEnabled(FeatureFlags.PartialLateRefunds))
            return (long)Math.Round(
                payment.CapturedCents * BookingPolicy.LateCancellationRefundPercent / 100m,
                MidpointRounding.AwayFromZero);

        return 0;
    }
}
