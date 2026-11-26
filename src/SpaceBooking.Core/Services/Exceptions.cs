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

public sealed class SpaceHasPaidBookingsException(int spaceId)
    : BookingDomainException(string.Format(Strings.SpaceHasPaidBookings, spaceId));

public sealed class BookingAlreadyPaidException(int bookingId)
    : BookingDomainException(string.Format(Strings.BookingAlreadyPaid, bookingId));

public sealed class PaymentDeclinedException(int bookingId, string maskedEmail)
    : BookingDomainException(string.Format(Strings.PaymentDeclined, bookingId, maskedEmail));

public sealed class BookingLimitReachedException(string customerEmail, int limit)
    : BookingDomainException(string.Format(Strings.BookingLimitReached, EmailMasking.Mask(customerEmail), limit))
{
    public string Code => "booking_limit_reached";
}

public sealed class RefundFailedException(int bookingId)
    : BookingDomainException(string.Format(Strings.RefundFailed, bookingId));
