namespace SpaceBooking.Core.Domain;

public class Payment
{
    public int Id { get; set; }
    public int BookingId { get; set; }
    public Booking? Booking { get; set; }
    public long AmountCents { get; set; }
    public long CapturedCents { get; set; }
    public long RefundedCents { get; set; }
    public PaymentStatus Status { get; set; }
    public string? ProviderReference { get; set; }
}

public enum PaymentStatus
{
    Pending = 0,
    Captured = 1,
    Failed = 2,
    PartiallyRefunded = 3,
    Refunded = 4,
}
