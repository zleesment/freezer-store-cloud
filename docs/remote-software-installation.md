# Remote software installation

The service brings a set of freezers to one software version. An operator starts a
**rollout** from the dashboard or the HTTP API. The service then sends the install to each
freezer and follows it in the store API until every freezer has finished.

The requirements are in [`features/remote-software-installation.md`](features/remote-software-installation.md).
This page describes what is built.

## Using it

1. The **Software versions** list on the dashboard shows the installable versions
   (`GET /software`). Each freezer row and detail shows its `software_version`.
2. Under **Start a rollout**, choose a version. Tick the freezers to include, or leave
   them all unticked to include every freezer that does not run the version yet. Start it.
3. The **Rollouts** list shows each rollout with `installed / total`. Select one to see
   every freezer and its state.

The same can be done over HTTP:

```bash
curl -X POST http://localhost:8000/rollouts \
  -H 'Content-Type: application/json' \
  -d '{"version": "2.0.0", "freezer_ids": ["frys-01", "frys-02"]}'
```

Omit `freezer_ids` to roll out to all freezers not on the version.

## Rollout states

Each freezer in a rollout moves through these states:

| State | Meaning |
|---|---|
| `pending` | Not sent yet. Also kept while the store API reports that another install is in progress; the next pass tries again. |
| `sent` | The store API accepted the install command. |
| `downloading` | The freezer reports it is downloading the software. |
| `installing` | The freezer reports it is installing. |
| `installed` | The freezer runs the version. |
| `failed` | The store API refused the install, or the install failed. |

A rollout has one of these states:

| State | Meaning |
|---|---|
| `running` | At least one freezer has not finished (`installed` or `failed`). |
| `completed` | Every freezer is `installed`. |
| `failed` | Every freezer has finished and at least one is `failed`. |

A freezer already running the requested version is marked `installed` without an
install command. A rollout with no freezers is finished at once.

Only one rollout can be `running` at a time. Starting another returns `409`.

## HTTP API

| Call | Returns |
|---|---|
| `GET /software` | Installable software: `[{"version", "released", "notes"}]` |
| `POST /rollouts` | Body `{"version": "2.0.0", "freezer_ids": [...]}`; only `version` is required. `201` with the rollout. `404` version not installable. `422` unknown or repeated freezer id. `409` another rollout is running. |
| `GET /rollouts` | Rollouts, newest first |
| `GET /rollouts/{id}` | One rollout. `404` when unknown. |

A rollout as returned by the API:

```json
{
  "id": 1,
  "version": "2.0.0",
  "state": "running",
  "created_at": "2026-11-20T09:16:00Z",
  "finished_at": null,
  "freezers": [
    {"freezer_id": "frys-01", "state": "installed"},
    {"freezer_id": "frys-03", "state": "pending"}
  ]
}
```

`GET /freezers` and `GET /freezers/{id}` include `software_version`.

## How it runs

The `Worker` calls `Rollouts.advance` once per pass (see [`architecture.md`](architecture.md#flow)).
In each pass the service:

1. Reads the freezers from the store API once.
2. For each `pending` freezer of a running rollout, calls the store API to install the
   rollout's version. On success the freezer becomes `sent` and keeps the install id
   the store API returned.
3. For each `sent`, `downloading` or `installing` freezer, copies the state of the install
   with that id from the freezer's record in the store API. Until the store API reports
   that install, the state does not change.

A store API refusal `install_in_progress` leaves the freezer `pending`. `already_installed`
marks it `installed`. Any other refusal marks it `failed`. If the store API cannot be read,
the pass fails and is retried on the next pass; the rollout is not changed.

## State is in memory

Rollouts live in the `Rollouts` object of the running process (`storecloud/rollouts.py`).
There are no database tables for them. Consequences:

- Rollouts are shared by the HTTP API and the worker within one app instance.
- After a restart the rollout list is empty. Interrupted rollouts are not resumed.
- A restart does not undo software already installed on a freezer.

## Code

| Part | Where |
|---|---|
| Rollout state and the pass | `src/storecloud/rollouts.py` |
| HTTP routes, pass in the worker | `src/storecloud/app.py` |
| Dashboard | `src/storecloud/static/index.html` |
| Unit tests | `tests/test_rollouts.py` |
| Acceptance test | `acceptance/test_rollout.py` |
