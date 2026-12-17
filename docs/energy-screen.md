# Energy screen

A screen on the dashboard that shows the energy use and door openings of the last 24
hours, per freezer and for the whole store.

> **Status: live in version 0.2.0.** The service serves `GET /api/energy` and the
> page `GET /energy`. The store API call it uses (`GET /energy`, see
> `docs/store-api.md#energy`) is in the client (`storeapi.py`) and the fake store.

## What the screen shows

- **Per freezer:** energy use (kWh) and door openings for the last 24 hours.
- **Whole store:** energy use over the day, hour by hour, as a chart.
- **Outlier:** the freezer with the most door openings is highlighted, so it is easy
  to spot. Ties go to the lower freezer id.

The screen follows the look of the existing dashboard (`docs/architecture.md`,
`static/index.html`): same colours, type, cards and tables.

## How it gets its data

The browser never calls the store API. The service reads `GET /energy?hours=24` from
the store API through `StoreApi.energy` and computes the figures, so the page only
reads the service's own API.

## Service endpoint

`GET /api/energy`

Returns the figures for the window (`hours`, default 24, 1 to 168; the page asks for 24):

```json
{
  "hours": 24,
  "freezers": [
    {"freezer_id": "frys-03", "energy_kwh": 34.1, "door_openings": 412, "avg_temperature_c": -18.0},
    {"freezer_id": "frys-07", "energy_kwh": null, "door_openings": null, "avg_temperature_c": null}
  ],
  "store_series": [
    {"hour": "2026-11-20T08:00:00Z", "energy_kwh": 14.2, "door_openings": 170}
  ],
  "outlier": "frys-03"
}
```

- `freezers`: one entry per freezer of the store, sorted by id, totals over the window.
- `store_series`: the whole-store series, oldest first, one entry per hour.
- `outlier`: the freezer with the most door openings, or `null` when no freezer had any.
  This is `outlier`, not `outlier_freezer_id`.
- A freezer with no energy rows in the window is listed with `null` in `energy_kwh`,
  `door_openings` and `avg_temperature_c`. It is never the outlier. The page shows an
  em dash (—) for these values.
- `502` when the store API fails, whether it answers with an error or cannot be reached at all.

## UI page

Both the dashboard and this page show the service version (`version` of `GET /summary`) in a footer.

`GET /energy` serves the screen (`static/energy.html`). The dashboard (`GET /`) links to
it from its navigation. The page shows the store's 24-hour energy as a chart, a table per
freezer with the outlier highlighted, and an em dash for a freezer without data.

## Limits

- The window is fixed at 24 hours on this screen. The API's `hours` parameter is
  not exposed to the page.
- Figures come from the store API's hourly data.

## Open questions

- None open. Decided for 0.2.0: a freezer without energy data is listed with `null`
  values, shown as an em dash, and is never the outlier.
