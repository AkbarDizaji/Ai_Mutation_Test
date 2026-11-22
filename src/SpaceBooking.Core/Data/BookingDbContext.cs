using Microsoft.EntityFrameworkCore;
using SpaceBooking.Core.Domain;

namespace SpaceBooking.Core.Data;

public class BookingDbContext(DbContextOptions<BookingDbContext> options) : DbContext(options)
{
    public DbSet<Space> Spaces => Set<Space>();
    public DbSet<Booking> Bookings => Set<Booking>();

    protected override void OnModelCreating(ModelBuilder modelBuilder)
    {
        modelBuilder.Entity<Space>(space =>
        {
            space.Property(s => s.Name).HasMaxLength(120);
            space.HasIndex(s => s.Name).IsUnique();
        });

        modelBuilder.Entity<Booking>(booking =>
        {
            booking.Property(b => b.CustomerName).HasMaxLength(200);
            booking.Property(b => b.CustomerEmail).HasMaxLength(320);
            booking.HasIndex(b => new { b.SpaceId, b.Start });
            booking
                .HasOne(b => b.Space)
                .WithMany(s => s.Bookings)
                .HasForeignKey(b => b.SpaceId)
                .OnDelete(DeleteBehavior.Cascade);
        });
    }
}
