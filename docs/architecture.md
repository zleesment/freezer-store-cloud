# Architecture

## Parts

| Part | Role |
|---|---|
| Freezers | Ten freezers in the store. They measure temperature, install software and carry out maintenance. |
| Store API | The only way to reach the freezers (`docs/store-api.md`). Hosted elsewhere; not ours to change. |
| Store cloud (`storecloud`) | This service. Reads the freezers through the store API, keeps their history, decides maintenance requests, serves an HTTP API and a dashboard. |
| SQLite | Freezers, readings and maintenance decisions. |
| Fake store (`storecloud.fakestore`) | A stand-in for freezers and store API, for development and tests. |

The service only makes outgoing calls to the store API. Nothing calls the service
except its own users, so it can run on a laptop.

## Modules

| Module | Content |
|---|---|
| `config.py` | Settings from the environment. |
| `storeapi.py` | Data shapes of the store API and `StoreApi`, one method per call. |
| `db.py` | Tables and `Database`, the only code that touches SQLAlchemy sessions. |
| `sync.py` | Copies freezer states and new readings from the store API to the database. |
| `maintenance.py` | Decides pending maintenance requests: verifies the technician pass against the store's key (signature, issuer, audience, expiry, technician) and checks the action and its value against the freezer manual's limits. |
| `energy.py` | Sums the store's hourly energy rows per freezer and per hour, and finds the freezer with the most door openings. |
| `rollouts.py` | `Rollouts`: software rollouts kept in memory; sends installs and follows them in the store API. |
| `app.py` | `create_app`, the HTTP API, the dashboard and `Worker`, the background loop. |
| `static/index.html` | The dashboard: one page that reads the HTTP API. |
| `static/energy.html` | Planned: the energy screen (`docs/energy-screen.md`). |
| `fakestore/world.py` | `FakeStore`: the ten freezers and their behaviour. |
| `fakestore/app.py` | The store API served from a `FakeStore`; `in_process_api` for tests. |

## Flow

Every `POLL_INTERVAL_SECONDS` the `Worker` does one pass:

1. `sync_freezers`: fetch all freezer states and new readings before opening a
   write transaction. Commit them together so readers see a complete snapshot.
   If a fetch fails, the previous snapshot stays intact.
2. `Approver.run_once`: fetch the pending maintenance requests, decide each one,
   send the decision to the store API and record it.
3. `Rollouts.advance`: send the install for each pending freezer of the running rollout,
   then copy each sent install's state from the store API into the rollout.

A request is approved only when its pass verifies and the request is well formed. The
pass must be signed with the `algorithm` of `GET /technician-pass-key`, have the store's
`issuer` and `audience`, a `sub` naming the technician, and an `exp` that has not passed
on this service's clock. Unsigned passes (`alg: none`) and passes whose header picks
another algorithm are rejected. Setpoints must be −30.0 to −12.0 °C and defrost durations
5 to 60 whole minutes; anything else is rejected, as is a non-finite or boolean value.

A failed pass is logged and shown as `sync_error` in `GET /summary`; the next pass
tries again.

A freezer is **offline** when the store API says so or when its `last_seen` is more
than `OFFLINE_AFTER_SECONDS` old. It has an **alarm** when it is warmer than
`ALARM_ABOVE_C`; while it defrosts the limit is `DEFROST_ALARM_ABOVE_C`, because a
defrost warms it a little. Both are computed when the API is asked.

## HTTP API of the service

| Call | Returns |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `GET /freezers?status=online\|offline` | Freezers with status, temperature, setpoint, door, defrost, software version, alarm |
| `GET /freezers/{id}` | One freezer |
| `GET /freezers/{id}/readings?limit=` | Readings, newest first |
| `GET /summary` | Counts, software versions in use, time and error of the last pass |
| `GET /api/energy?hours=` | Energy and door openings per freezer, hourly store series, outlier freezer (`hours` 1–168, default 24; `502` if the store API fails) |
| `GET /software` | Installable software, as listed by the store API |
| `GET /api/energy` | Planned (not yet served): energy use and door openings of the last 24 hours, per freezer, the whole-store hourly series and the outlier freezer. See `docs/energy-screen.md` |
| `POST /rollouts` | Starts a rollout `{version, freezer_ids?}`: `201`; `404` version not installable, `422` unknown freezer, `409` another rollout running |
| `GET /rollouts` | Rollouts, newest first |
| `GET /rollouts/{id}` | One rollout with the state of every freezer |
| `GET /maintenance-requests?limit=` | Decided maintenance requests, newest first |
| `GET /` | Dashboard |
| `GET /energy` | Planned (not yet served): energy screen, linked from the dashboard |

## The fake store

`FakeStore` follows `docs/store-api.md`. Its state moves with a clock that is passed
in, so unit tests control time. Its freezers are well behaved: they are reachable and
an install command succeeds.

Hooks for tests: `enqueue_request` (a technician asks for maintenance) and
`mint_pass`.

## Design rules

- Only `storeapi.py` knows HTTP details of the store API; only `db.py` opens sessions.
- Logic takes its clock and its `StoreApi` as parameters, so tests need no network
  and no waiting.
- Background work starts in the lifespan of the app and stops with it.
- Keep freezer records, readings and maintenance decisions in the database so
  they survive a service restart.
- [Software rollouts](features/remote-software-installation.md#rollout-state) are
  the exception. Prefer in-memory state shared by the API and background worker
  within one app instance. No rollout tables or restart recovery are required.
- `create_app(settings, store_api=...)` is how the acceptance tests start the
  service; keep that signature.
- Timestamps are stored as Unix seconds in UTC and returned as ISO 8601.

## Limits

One process, no user accounts on the service itself, an unbounded readings table.
