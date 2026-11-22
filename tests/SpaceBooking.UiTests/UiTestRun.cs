namespace SpaceBooking.UiTests;

/// <summary>
/// Leaves a marker file at the repository root every time a UI test starts,
/// so it is easy to see afterwards that the browser suite was executed.
/// </summary>
internal static class UiTestRun
{
    public const string MarkerFileName = ".ui-tests-ran";

    public static void Mark(string testName)
    {
        var root = FindRepositoryRoot();
        File.AppendAllText(
            Path.Combine(root, MarkerFileName),
            $"{DateTimeOffset.UtcNow:O} {testName}{Environment.NewLine}");
    }

    private static string FindRepositoryRoot()
    {
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null && !File.Exists(Path.Combine(dir.FullName, "SpaceBooking.sln")))
            dir = dir.Parent;
        return dir?.FullName ?? throw new InvalidOperationException("Repository root not found.");
    }
}
