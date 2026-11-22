namespace SpaceBooking.Core.Payments;

public interface IPaymentGateway
{
    /// <summary>Starts a charge and returns the provider reference used to track it.</summary>
    string Charge(string customerEmail, long amountCents);

    GatewayStatus GetStatus(string reference);

    RefundResult Refund(string reference, long amountCents);
}

public enum GatewayStatus
{
    Pending,
    Succeeded,
    Declined,
}

public sealed record RefundResult(bool Succeeded, string? ErrorCode = null);
