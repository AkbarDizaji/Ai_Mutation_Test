namespace SpaceBooking.Core.Features;

public static class FeatureFlags
{
    public const string PartialLateRefunds = "partial-late-refunds";
}

public interface IFeatureFlags
{
    bool IsEnabled(string flag);
}

public sealed class StaticFeatureFlags(IEnumerable<string> enabledFlags) : IFeatureFlags
{
    private readonly HashSet<string> _enabled = new(enabledFlags, StringComparer.OrdinalIgnoreCase);

    public bool IsEnabled(string flag) => _enabled.Contains(flag);
}
