namespace SpaceBooking.Core.Domain;

public class AuditEntry
{
    public long Id { get; set; }
    public required string Action { get; set; }
    public int BookingId { get; set; }
    public long AmountCents { get; set; }
    public DateTime At { get; set; }
}

public static class AuditActions
{
    public const string BookingCancelled = "booking.cancelled";
}
