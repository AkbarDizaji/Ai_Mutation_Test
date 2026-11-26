namespace SpaceBooking.Core.Domain;

public static class BookingPolicy
{
    /// <summary>Cancelling at least this long before the start refunds the full amount.</summary>
    public static readonly TimeSpan FreeCancellationWindow = TimeSpan.FromHours(24);

    /// <summary>Share of the amount refunded for a late cancellation, when partial refunds are enabled.</summary>
    public const int LateCancellationRefundPercent = 50;

    /// <summary>How many active bookings one customer may hold at the same time.</summary>
    public const int MaxActiveBookingsPerCustomer = 3;
}
