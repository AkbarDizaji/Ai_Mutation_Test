using SpaceBooking.Core.Data;
using SpaceBooking.Core.Domain;

namespace SpaceBooking.Core.Services;

public sealed class SpaceService(BookingDbContext db)
{
    public Space Create(string name, int capacity)
    {
        name = name.Trim();
        if (db.Spaces.Any(s => s.Name == name))
            throw new DuplicateSpaceNameException(name);

        var space = new Space { Name = name, Capacity = capacity };
        db.Spaces.Add(space);
        db.SaveChangesOrThrow(() => new DuplicateSpaceNameException(name));
        return space;
    }

    public void Delete(int spaceId)
    {
        var space = db.Spaces.Single(s => s.Id == spaceId);
        db.Spaces.Remove(space);
        db.SaveChanges();
    }
}
