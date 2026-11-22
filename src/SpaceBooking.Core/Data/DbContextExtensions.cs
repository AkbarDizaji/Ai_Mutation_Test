using Microsoft.Data.Sqlite;
using Microsoft.EntityFrameworkCore;

namespace SpaceBooking.Core.Data;

public static class DbContextExtensions
{
    private const int SqliteConstraintError = 19;

    /// <summary>
    /// Saves changes and turns a database constraint violation into the given domain exception.
    /// Pending inserts are detached so the context stays usable afterwards.
    /// </summary>
    public static void SaveChangesOrThrow(this DbContext db, Func<Exception> onConstraintViolation)
    {
        try
        {
            db.SaveChanges();
        }
        catch (DbUpdateException ex) when (ex.InnerException is SqliteException { SqliteErrorCode: SqliteConstraintError })
        {
            foreach (var entry in db.ChangeTracker.Entries().Where(e => e.State == EntityState.Added).ToList())
            {
                entry.State = EntityState.Detached;
            }

            throw onConstraintViolation();
        }
    }
}
