"""Rollouts: the engine on the fake store with a controlled clock, and the HTTP endpoints."""
import pytest

from storecloud.fakestore.world import Timings
from storecloud.rollouts import COMPLETED, FAILED_ROLLOUT, INSTALLED, PENDING, RUNNING, RolloutBusy, Rollouts
from storecloud.storeapi import StoreApiError


@pytest.fixture
def timed_store(store):
    # Installs take 3 seconds on the controlled clock: download 2 s, install 1 s.
    store.timings = Timings(download=2.0, install=1.0, reading_interval=5.0)
    return store


@pytest.fixture
def rollouts(clock):
    return Rollouts(clock)


def states(rollout):
    return {f.freezer_id: f.state for f in rollout.freezers}


def test_start_lists_all_freezers_pending(rollouts, clock):
    rollout = rollouts.start("2.0.0", ["frys-02", "frys-01"])
    assert (rollout.state, rollout.version, rollout.finished_at) == (RUNNING, "2.0.0", None)
    assert [f.freezer_id for f in rollout.freezers] == ["frys-02", "frys-01"]
    assert set(states(rollout).values()) == {PENDING}


def test_one_running_rollout_at_a_time(rollouts):
    rollouts.start("2.0.0", ["frys-01"])
    with pytest.raises(RolloutBusy):
        rollouts.start("2.0.0", ["frys-02"])


def test_advance_sends_then_follows_every_state_until_installed(rollouts, api, timed_store, clock):
    rollout = rollouts.start("2.0.0", ["frys-01"])
    rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": "sent"}
    seen = []
    for _ in range(40):
        clock.advance(0.5)
        rollouts.advance(api)
        current = rollouts.get(rollout.id)
        seen.append(states(current)["frys-01"])
        if current.state != RUNNING:
            break
    assert seen[0] in ("sent", "downloading")
    assert "downloading" in seen and "installing" in seen
    assert seen[-1] == INSTALLED
    assert current.state == COMPLETED and current.finished_at == clock.now
    assert timed_store.freezers["frys-01"].software_version == "2.0.0"


def test_pending_freezer_is_left_for_next_pass_when_store_is_busy(rollouts, api, timed_store, store):
    store.freezers["frys-01"].install = None
    rollout = rollouts.start("2.0.0", ["frys-01"])
    store.start_install("frys-01", "2.0.0")   # something else is installing: 409 install_in_progress
    rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": PENDING}


def test_unreachable_store_leaves_freezer_pending_for_next_pass(rollouts, api, timed_store, monkeypatch):
    def unreachable(freezer_id, version):
        raise StoreApiError(0, "unreachable", "store API cannot be reached")
    monkeypatch.setattr(api, "install", unreachable)
    rollout = rollouts.start("2.0.0", ["frys-01"])
    rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": PENDING}
    assert rollouts.get(rollout.id).state == RUNNING


def test_already_installed_counts_as_installed(rollouts, api, timed_store):
    rollout = rollouts.start("1.4.2", ["frys-01"])
    rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": INSTALLED}
    assert rollouts.get(rollout.id).state == COMPLETED


def test_refused_install_marks_freezer_failed_and_finishes_rollout(rollouts, api, timed_store, monkeypatch):
    def refuse(freezer_id, version):
        raise StoreApiError(500, "boom", "no")
    monkeypatch.setattr(api, "install", refuse)
    rollout = rollouts.start("2.0.0", ["frys-01"])
    rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": "failed"}
    assert rollouts.get(rollout.id).state == FAILED_ROLLOUT


def test_failed_store_read_raises_and_keeps_state(rollouts, api, timed_store, monkeypatch, clock):
    rollout = rollouts.start("2.0.0", ["frys-01"])

    def broken():
        raise ConnectionError("store down")
    monkeypatch.setattr(api, "freezers", broken)
    with pytest.raises(ConnectionError):
        rollouts.advance(api)
    assert states(rollouts.get(rollout.id)) == {"frys-01": PENDING}


def test_all_returns_newest_first_and_copies(rollouts, api, timed_store, clock):
    first = rollouts.start("2.0.0", ["frys-01"])
    for _ in range(20):
        if rollouts.get(first.id).state != RUNNING:
            break
        clock.advance(1.0)
        rollouts.advance(api)
    assert rollouts.get(first.id).state == COMPLETED
    second = rollouts.start("2.0.0", ["frys-02"])
    assert [r.id for r in rollouts.all()] == [second.id, first.id]
    copy = rollouts.get(second.id)
    copy.freezers[0].state = "tampered"
    assert rollouts.get(second.id).freezers[0].state == PENDING


def test_unknown_rollout_is_none(rollouts):
    assert rollouts.get(99) is None


# -- HTTP ---------------------------------------------------------------------------------


def test_endpoints_refuse_bad_requests(client):
    assert client.post("/rollouts", json={"version": "9.9.9"}).status_code == 404
    assert client.post("/rollouts", json={"version": "2.0.0", "freezer_ids": ["frys-99"]}).status_code == 422
    assert client.post("/rollouts", json={"version": "2.0.0", "freezer_ids": ["frys-01", "frys-01"]}).status_code == 422
    assert client.post("/rollouts", json={}).status_code == 422
    assert client.get("/rollouts/5").status_code == 404
    assert client.get("/rollouts").json() == []


def test_start_defaults_to_freezers_not_on_the_version(client, worker, store):
    worker.run_once()
    store.freezers["frys-01"].software_version = "2.0.0"
    response = client.post("/rollouts", json={"version": "2.0.0"})
    assert response.status_code == 201
    body = response.json()
    assert body["state"] == RUNNING
    assert [f["freezer_id"] for f in body["freezers"]] == [f"frys-{n:02d}" for n in range(2, 11)]
    assert client.get(f"/rollouts/{body['id']}").json()["id"] == body["id"]
    assert client.post("/rollouts", json={"version": "2.0.0"}).status_code == 409


def test_worker_pass_moves_rollout(client, worker, store, clock):
    worker.run_once()
    rollout_id = client.post("/rollouts", json={"version": "2.0.0", "freezer_ids": ["frys-03"]}).json()["id"]
    store.timings = Timings(download=0.0, install=0.0)
    worker.run_once()
    worker.run_once()
    body = client.get(f"/rollouts/{rollout_id}").json()
    assert body["state"] == COMPLETED
    assert body["freezers"] == [{"freezer_id": "frys-03", "state": INSTALLED}]
    assert client.get("/freezers/frys-03").json()["software_version"] == "2.0.0"
