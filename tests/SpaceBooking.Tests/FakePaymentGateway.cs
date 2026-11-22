using SpaceBooking.Core.Payments;

namespace SpaceBooking.Tests;

public sealed class FakePaymentGateway : IPaymentGateway
{
    private readonly Dictionary<string, Queue<GatewayStatus>> _statuses = new();

    public List<(string CustomerEmail, long AmountCents)> Charges { get; } = [];
    public List<(string Reference, long AmountCents)> Refunds { get; } = [];

    /// <summary>When set, new charges end up declined.</summary>
    public bool DeclineCharges { get; set; }

    /// <summary>How many status checks report a new charge as pending before it settles.</summary>
    public int PendingChecks { get; set; }

    public string Charge(string customerEmail, long amountCents)
    {
        Charges.Add((customerEmail, amountCents));
        var reference = $"ch_{Charges.Count}";
        var statuses = new Queue<GatewayStatus>(Enumerable.Repeat(GatewayStatus.Pending, PendingChecks));
        statuses.Enqueue(DeclineCharges ? GatewayStatus.Declined : GatewayStatus.Succeeded);
        _statuses[reference] = statuses;
        return reference;
    }

    public GatewayStatus GetStatus(string reference)
    {
        var statuses = _statuses[reference];
        return statuses.Count > 1 ? statuses.Dequeue() : statuses.Peek();
    }

    public RefundResult Refund(string reference, long amountCents)
    {
        Refunds.Add((reference, amountCents));
        return new RefundResult(true);
    }
}
