"""Energy: the summary of the store's hourly rows and GET /api/energy."""
from datetime import UTC, datetime

from storecloud.energy import summarise
from storecloud.storeapi import EnergyHour, StoreApiError

H1 = datetime(2026, 11, 20, 8, tzinfo=UTC)
H2 = datetime(2026, 11, 20, 9, tzinfo=UTC)


def row(freezer, hour, kwh=1.0, openings=5, temp=-18.0):
    return EnergyHour(freezer_id=freezer, hour=hour, energy_kwh=kwh, door_openings=openings,
                      avg_temperature_c=temp)


def test_totals_per_freezer_are_summed_and_sorted_by_id():
    rows = [row("frys-02", H1, 1.5, 4, -18.0), row("frys-01", H1, 1.0, 2, -17.0),
            row("frys-02", H2, 2.5, 6, -19.0), row("frys-01", H2, 1.0, 3, -17.0)]
    report = summarise(rows, 2)
    assert [f.freezer_id for f in report.freezers] == ["frys-01", "frys-02"]
    first, second = report.freezers
    assert (first.energy_kwh, first.door_openings, first.avg_temperature_c) == (2.0, 5, -17.0)
    assert (second.energy_kwh, second.door_openings, second.avg_temperature_c) == (4.0, 10, -18.5)


def test_store_series_is_per_hour_oldest_first():
    rows = [row("frys-02", H2, 2.5, 6), row("frys-01", H1, 1.0, 2), row("frys-01", H2, 1.0, 3),
            row("frys-02", H1, 1.5, 4)]
    series = summarise(rows, 2).store_series
    assert [s.hour for s in series] == [H1, H2]
    assert (series[0].energy_kwh, series[0].door_openings) == (2.5, 6)
    assert (series[1].energy_kwh, series[1].door_openings) == (3.5, 9)


def test_outlier_is_the_freezer_with_most_door_openings():
    rows = [row("frys-01", H1, openings=5), row("frys-09", H1, openings=20), row("frys-09", H2, openings=1)]
    assert summarise(rows, 2).outlier == "frys-09"


def test_outlier_tie_goes_to_the_lower_id():
    rows = [row("frys-04", H1, openings=7), row("frys-02", H1, openings=7)]
    assert summarise(rows, 1).outlier == "frys-02"


def test_no_outlier_without_door_openings_or_data():
    assert summarise([], 24).outlier is None
    assert summarise([row("frys-01", H1, openings=0)], 1).outlier is None


def test_endpoint_answers_for_the_fake_store(client):
    body = client.get("/api/energy", params={"hours": 24}).json()
    assert body["hours"] == 24
    assert len(body["freezers"]) == 10
    assert len(body["store_series"]) == 24
    assert body["outlier"] == "frys-09"
    assert body["store_series"][0]["hour"] < body["store_series"][-1]["hour"]


def test_endpoint_default_is_24_hours(client):
    assert client.get("/api/energy").json()["hours"] == 24


def test_endpoint_rejects_hours_out_of_range(client):
    assert client.get("/api/energy", params={"hours": 0}).status_code == 422
    assert client.get("/api/energy", params={"hours": 169}).status_code == 422


def test_endpoint_reports_store_api_failure_as_502(clock):
    from fastapi.testclient import TestClient

    from storecloud.app import create_app
    from storecloud.config import Settings
    from storecloud.fakestore.app import in_process_api
    from storecloud.fakestore.world import FakeStore

    class Down:
        def __init__(self, api):
            self.api = api

        def __getattr__(self, name):
            return getattr(self.api, name)

        def energy(self, hours=24):
            raise StoreApiError(503, "down", "store API is down")

    store = FakeStore(clock=clock)
    app = create_app(Settings(_env_file=None, database_url="sqlite://"),
                     store_api=Down(in_process_api(store)), clock=clock, background=False)
    with TestClient(app) as client:
        assert client.get("/api/energy").status_code == 502


def test_version_is_0_2_0(app):
    assert app.version == "0.2.0"   # read from the installed package metadata


def test_freezer_without_rows_is_listed_with_no_values():
    report = summarise([row("frys-01", H1, 1.0, 2)], 1, freezer_ids=["frys-01", "frys-02"])
    silent = report.freezers[1]
    assert (silent.freezer_id, silent.energy_kwh, silent.door_openings, silent.avg_temperature_c) == (
        "frys-02", None, None, None)
    assert report.outlier == "frys-01"


def test_freezer_without_data_is_never_the_outlier():
    assert summarise([], 1, freezer_ids=["frys-01"]).outlier is None


def test_endpoint_lists_a_freezer_without_energy_rows(clock, store):
    from fastapi.testclient import TestClient

    from storecloud.app import create_app
    from storecloud.config import Settings
    from storecloud.fakestore.app import in_process_api

    class Silent:
        """The store API with no energy rows for frys-02."""

        def __init__(self, api):
            self.api = api

        def __getattr__(self, name):
            return getattr(self.api, name)

        def energy(self, hours=24):
            return [r for r in self.api.energy(hours) if r.freezer_id != "frys-02"]

    app = create_app(Settings(_env_file=None, database_url="sqlite://"),
                     store_api=Silent(in_process_api(store)), clock=clock, background=False)
    with TestClient(app) as client:
        client.app.state.worker.run_once()
        freezers = {f["freezer_id"]: f for f in client.get("/api/energy").json()["freezers"]}
    assert len(freezers) == 10
    assert freezers["frys-02"]["energy_kwh"] is None
    assert freezers["frys-02"]["door_openings"] is None
    assert freezers["frys-09"]["energy_kwh"] is not None


def test_energy_page_is_served(client):
    response = client.get("/energy")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "energy" in response.text


def test_dashboard_links_to_energy_page(client):
    assert 'href="/energy"' in client.get("/").text


def test_endpoint_reports_unreachable_store_api_as_502(clock):
    import socket

    from fastapi.testclient import TestClient

    from storecloud.app import create_app
    from storecloud.config import Settings
    from storecloud.storeapi import StoreApi, http_client

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    api = StoreApi(http_client(f"http://127.0.0.1:{port}/api/v1/stores/x", "token"))
    app = create_app(Settings(_env_file=None, database_url="sqlite://"),
                     store_api=api, clock=clock, background=False)
    with TestClient(app) as client:
        response = client.get("/api/energy")
    assert response.status_code == 502
