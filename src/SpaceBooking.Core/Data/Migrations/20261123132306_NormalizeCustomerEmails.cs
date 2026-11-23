using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace SpaceBooking.Core.Data.Migrations
{
    /// <inheritdoc />
    public partial class NormalizeCustomerEmails : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.Sql("UPDATE Bookings SET CustomerEmail = lower(trim(CustomerEmail));");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            // Original casing is not recoverable.
        }
    }
}
