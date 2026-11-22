using SpaceBooking.Core.Data;
using SpaceBooking.Core.Domain;
using SpaceBooking.Core.Payments;

namespace SpaceBooking.Core.Services;

public sealed class PaymentService(BookingDbContext db, IPaymentGateway gateway)
{
    public Payment Charge(int bookingId)
    {
        var booking = db.Bookings.Single(b => b.Id == bookingId);
        if (db.Payments.Any(p => p.BookingId == bookingId))
            throw new BookingAlreadyPaidException(bookingId);

        var payment = new Payment { BookingId = bookingId, AmountCents = booking.AmountCents, Status = PaymentStatus.Pending };
        db.Payments.Add(payment);
        db.SaveChangesOrThrow(() => new BookingAlreadyPaidException(bookingId));

        payment.ProviderReference = gateway.Charge(booking.CustomerEmail, booking.AmountCents);
        GatewayStatus status;
        do
        {
            status = gateway.GetStatus(payment.ProviderReference);
        }
        while (status == GatewayStatus.Pending);

        if (status != GatewayStatus.Succeeded)
        {
            payment.Status = PaymentStatus.Failed;
            db.SaveChanges();
            throw new PaymentDeclinedException(bookingId, EmailMasking.Mask(booking.CustomerEmail));
        }

        payment.Status = PaymentStatus.Captured;
        db.SaveChanges();
        return payment;
    }
}
