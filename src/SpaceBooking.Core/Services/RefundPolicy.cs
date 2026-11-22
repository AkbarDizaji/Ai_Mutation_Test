using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Features;

namespace SpaceBooking.Core.Services;

public sealed class RefundPolicy(IFeatureFlags features)
{
    public long CalculateRefund(Booking booking, Payment payment, DateTime now)
    {
        if (booking.Start - now >= BookingPolicy.FreeCancellationWindow)
            return payment.AmountCents;

        if (features.IsEnabled(FeatureFlags.PartialLateRefunds))
            return payment.AmountCents * BookingPolicy.LateCancellationRefundPercent / 100;

        return 0;
    }
}
