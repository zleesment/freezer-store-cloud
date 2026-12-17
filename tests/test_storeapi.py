"""The store API client against the fake store."""
import pytest

from storecloud.fakestore.app import in_process_api
from storecloud.storeapi import StoreApiError


def test_reads_store_freezers_and_software(api):
    assert api.store().id == "ica-teststad"
    assert len(api.freezers()) == 10
    assert api.freezer("frys-02").software_version == "1.4.2"
    assert [s.version for s in api.software()] == ["1.4.2", "2.0.0"]
    assert api.technician_pass_key().algorithm == "EdDSA"
    assert len(api.energy(hours=2)) == 20


def test_install_and_installs(api):
    install = api.install("frys-01", "2.0.0")
    assert install.state == "downloading"
    assert [i.id for i in api.installs()] == [install.id]


def test_refusal_carries_the_code(api):
    with pytest.raises(StoreApiError) as error:
        api.install("frys-01", "1.4.2")
    assert (error.value.status, error.value.code) == (409, "already_installed")


def test_wrong_token_and_wrong_store(store):
    with pytest.raises(StoreApiError) as error:
        in_process_api(store, token="nope").freezers()
    assert error.value.status == 401
    with pytest.raises(StoreApiError) as error:
        in_process_api(store, store_id="ica-annanstad").freezers()
    assert error.value.status == 403


def test_maintenance_request_round_trip(api, store):
    request = store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -20.0})
    (pending,) = api.maintenance_requests("pending")
    assert pending.id == request.id and pending.technician_pass == request.technician_pass
    assert api.decide(request.id, "reject", "test").status == "rejected"
    with pytest.raises(StoreApiError) as error:
        api.decide(request.id, "approve")
    assert error.value.code == "already_decided"


def test_unreachable_store_api_is_a_store_api_error():
    import socket

    from storecloud.storeapi import StoreApi, http_client

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]   # nothing listens on it once the socket is closed
    api = StoreApi(http_client(f"http://127.0.0.1:{port}/api/v1/stores/x", "token"))
    with pytest.raises(StoreApiError) as error:
        api.freezers()
    assert (error.value.status, error.value.code) == (0, "unreachable")
