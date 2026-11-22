using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;
using SpaceBooking.Core.Data;

namespace SpaceBooking.Tests;

public sealed class TestDatabase : IDisposable
{
    private readonly SqliteConnection _connection;

    public TestDatabase()
    {
        _connection = new SqliteConnection("Data Source=:memory:");
        _connection.Open();
        Context = CreateContext();
        Context.Database.EnsureCreated();
    }

    public BookingDbContext Context { get; }

    public BookingDbContext CreateContext() =>
        new(new DbContextOptionsBuilder<BookingDbContext>().UseSqlite(_connection).Options);

    public void Dispose()
    {
        Context.Dispose();
        _connection.Dispose();
    }
}
