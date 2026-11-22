namespace SpaceBooking.Core.Domain;

public class Space
{
    public int Id { get; set; }
    public required string Name { get; set; }
    public int Capacity { get; set; }
    public long HourlyRateCents { get; set; }
    public List<Booking> Bookings { get; set; } = [];
}
