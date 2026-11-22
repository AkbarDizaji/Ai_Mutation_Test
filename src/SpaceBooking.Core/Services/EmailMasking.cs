namespace SpaceBooking.Core.Services;

public static class EmailMasking
{
    public static string Mask(string email) => email[..1] + "***" + email[email.IndexOf('@')..];
}
