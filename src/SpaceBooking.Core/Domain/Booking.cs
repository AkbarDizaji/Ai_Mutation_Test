namespace SpaceBooking.Core.Domain;

public class Booking
{
    public int Id { get; set; }
    public int SpaceId { get; set; }
    public Space? Space { get; set; }
    public required string CustomerName { get; set; }
    public required string CustomerEmail { get; set; }
    public DateTime Start { get; set; }
    public DateTime End { get; set; }
    public BookingStatus Status { get; set; }
    public long AmountCents { get; set; }
    public DateTime? CancelledAt { get; set; }
}

public enum BookingStatus
{
    Active = 0,
    Cancelled = 1,
}
