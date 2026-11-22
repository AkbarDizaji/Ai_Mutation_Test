using OpenQA.Selenium;
using OpenQA.Selenium.Chrome;
using OpenQA.Selenium.Support.UI;

namespace SpaceBooking.UiTests;

[Trait("Category", "UI")]
public sealed class BookingPageTests : IDisposable
{
    private static readonly string BaseUrl =
        Environment.GetEnvironmentVariable("UI_BASE_URL") ?? "http://localhost:5173";

    private readonly IWebDriver _driver;

    public BookingPageTests()
    {
        UiTestRun.Mark(nameof(BookingPageTests));

        var options = new ChromeOptions();
        options.AddArgument("--headless=new");
        _driver = new ChromeDriver(options);
        _driver.Manage().Timeouts().PageLoad = TimeSpan.FromSeconds(30);
    }

    [Fact]
    public void Booking_card_shows_the_time_range()
    {
        _driver.Navigate().GoToUrl(BaseUrl);
        var wait = new WebDriverWait(_driver, TimeSpan.FromSeconds(20));
        var range = wait.Until(d => d.FindElement(By.CssSelector("[data-test=booking-time]")));

        Assert.Contains("09:00", range.Text);
    }

    [Fact]
    public void Cancel_button_is_visible_for_active_bookings()
    {
        _driver.Navigate().GoToUrl(BaseUrl);
        var wait = new WebDriverWait(_driver, TimeSpan.FromSeconds(20));
        var button = wait.Until(d => d.FindElement(By.CssSelector("[data-test=cancel-booking]")));

        Assert.True(button.Displayed);
    }

    public void Dispose() => _driver.Quit();
}
