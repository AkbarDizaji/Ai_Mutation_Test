using SpaceBooking.Core.Resources;

namespace SpaceBooking.Core.Services;

public abstract class BookingDomainException(string message) : Exception(message);

public sealed class DuplicateSpaceNameException(string name)
    : BookingDomainException(string.Format(Strings.DuplicateSpaceName, name));

public sealed class InvalidBookingPeriodException()
    : BookingDomainException(Strings.InvalidBookingPeriod);

public sealed class BookingOverlapException(int spaceId)
    : BookingDomainException(string.Format(Strings.BookingOverlap, spaceId));

public sealed class BookingNotActiveException(int bookingId)
    : BookingDomainException(string.Format(Strings.BookingNotActive, bookingId));
