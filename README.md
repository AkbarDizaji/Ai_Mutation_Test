# Space Booking

## Requirements

- .NET SDK 10
- Node.js 20 or newer

## Install

```sh
dotnet restore tests/SpaceBooking.Tests
cd web && npm ci
```

## Run the unit tests

Backend:

```sh
dotnet test tests/SpaceBooking.Tests
```

Frontend:

```sh
cd web
npm run build
npm test
```
