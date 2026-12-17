# Energy screen

A screen on the dashboard that shows the energy use and door openings of the last 24
hours, per freezer and for the whole store.

> **Status: planned.** This describes the interface agreed for version 0.2.0. The
> service does not serve `/api/energy` or `/energy` yet on this branch. Until the
> feature lands, the store API call it needs (`GET /energy`, see
> `docs/store-api.md#energy`) is implemented only in the client (`storeapi.py`) and
> the fake store.

## What the screen shows

- **Per freezer:** energy use (kWh) and door openings for the last 24 hours.
- **Whole store:** energy use over the day, hour by hour, as a chart.
- **Outlier:** the freezer with the highest energy use is highlighted, so it is easy
  to spot.

The screen follows the look of the existing dashboard (`docs/architecture.md`,
`static/index.html`): same colours, type, cards and tables.

## How it gets its data

The browser never calls the store API. The service reads `GET /energy?hours=24` from
the store API through `StoreApi.energy` and computes the figures, so the page only
reads the service's own API.

## Service endpoint

`GET /api/energy`

Returns the figures for the last 24 hours. Planned shape (illustrative; the exact
field names are fixed when the feature is built):

```json
{
  "hours": 24,
  "freezers": [
    {"freezer_id": "frys-03", "energy_kwh": 34.1, "door_openings": 412}
  ],
  "store_hourly": [
    {"hour": "2026-11-20T08:00:00Z", "energy_kwh": 14.2, "door_openings": 170}
  ],
  "outlier_freezer_id": "frys-03"
}
```

- `freezers`: one entry per freezer, totals over the window.
- `store_hourly`: the whole-store series, oldest first, one entry per hour.
- `outlier_freezer_id`: the freezer with the highest `energy_kwh`, or `null` when there
  are no readings.

## UI page

`GET /energy` serves the screen. The dashboard (`GET /`) links to it from its
navigation.

## Limits

- The window is fixed at 24 hours on this screen. The API's `hours` parameter is
  not exposed to the page.
- Figures come from the store API's hourly data.

## Open questions

- Behaviour when a freezer has no energy data in the window is not decided. The brief
  does not say whether it is listed with zero values or left out.
- The field names and the response shape of `/api/energy` are proposed here, not yet
  agreed with the backend.
