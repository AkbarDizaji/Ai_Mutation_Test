using Microsoft.EntityFrameworkCore.Migrations;

#nullable disable

namespace SpaceBooking.Core.Data.Migrations
{
    /// <inheritdoc />
    public partial class AddDepositsAndSpaceTimeZones : Migration
    {
        /// <inheritdoc />
        protected override void Up(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.AddColumn<string>(
                name: "TimeZoneId",
                table: "Spaces",
                type: "TEXT",
                maxLength: 64,
                nullable: false,
                defaultValue: "UTC");

            migrationBuilder.AddColumn<long>(
                name: "CapturedCents",
                table: "Payments",
                type: "INTEGER",
                nullable: false,
                defaultValue: 0L);

            // Payments captured before deposits existed were always for the full amount.
            migrationBuilder.Sql("UPDATE Payments SET CapturedCents = AmountCents WHERE Status IN (1, 3, 4);");
        }

        /// <inheritdoc />
        protected override void Down(MigrationBuilder migrationBuilder)
        {
            migrationBuilder.DropColumn(
                name: "TimeZoneId",
                table: "Spaces");

            migrationBuilder.DropColumn(
                name: "CapturedCents",
                table: "Payments");
        }
    }
}
