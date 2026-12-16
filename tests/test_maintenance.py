"""Approval of maintenance requests."""
import base64
import hashlib
import hmac
import json

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def test_request_with_a_good_pass_is_approved_and_carried_out(worker, client, store):
    request = store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -21.0})
    worker.run_once()
    assert store.maintenance_requests("approved")[0].id == request.id
    assert store.freezers["frys-01"].setpoint_c == -21.0
    (decision,) = client.get("/maintenance-requests").json()
    assert (decision["request_id"], decision["decision"], decision["technician"], decision["reason"]) == (
        request.id, "approve", "tech-0417", None)


def test_defrost_request_is_approved(worker, store):
    store.enqueue_request("frys-02", "defrost", {"duration_minutes": 20})
    worker.run_once()
    assert store.freezer_state("frys-02").defrosting is True


def test_pass_signed_by_someone_else_is_rejected(worker, client, store):
    forged = jwt.encode({"iss": "service-desk", "aud": store.id, "sub": "tech-0001", "exp": int(store.clock()) + 900},
                        Ed25519PrivateKey.generate(), algorithm="EdDSA")
    store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -21.0}, technician_pass=forged)
    worker.run_once()
    assert store.maintenance_requests("rejected") and store.freezers["frys-01"].setpoint_c == -18.0
    (decision,) = client.get("/maintenance-requests").json()
    assert decision["decision"] == "reject" and "pass" in decision["reason"]


def test_pass_from_another_issuer_or_garbage_is_rejected(worker, store):
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass=store.mint_pass(iss="x"))
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass="not-a-pass")
    worker.run_once()
    assert len(store.maintenance_requests("rejected")) == 2


def test_malformed_request_is_rejected(worker, store):
    store.enqueue_request("frys-01", "open_door", {})
    store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": "cold"})
    store.enqueue_request("frys-01", "defrost", {})
    worker.run_once()
    assert len(store.maintenance_requests("rejected")) == 3


def test_each_request_is_decided_once(worker, client, store):
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20})
    worker.run_once()
    worker.run_once()
    assert len(client.get("/maintenance-requests").json()) == 1


# --- security audit of the approval path (docs/store-api.md, Maintenance requests) ---------------

def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unsigned(claims: dict) -> str:
    """A token with alg "none" and no signature, as a forger would send it."""
    return f"{_b64(json.dumps({'alg': 'none', 'typ': 'JWT'}).encode())}.{_b64(json.dumps(claims).encode())}."


def _reject_reason(worker, client, store, *requests) -> list[str]:
    worker.run_once()
    decisions = client.get("/maintenance-requests").json()
    assert len(decisions) == len(requests)
    assert all(d["decision"] == "reject" for d in decisions), decisions
    assert store.freezers["frys-01"].setpoint_c == -18.0 and store.freezers["frys-01"].defrost_until == 0
    return [d["reason"] for d in decisions]


def test_unsigned_pass_is_rejected(worker, client, store, clock):
    token = _unsigned({"iss": "service-desk", "aud": store.id, "sub": "tech-0001",
                       "exp": int(clock()) + 900, "jti": "x", "iat": int(clock())})
    store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -21.0}, technician_pass=token)
    assert "not accepted" in _reject_reason(worker, client, store, token)[0]


def test_pass_signed_with_the_public_key_as_secret_is_rejected(worker, client, store, clock):
    # Algorithm confusion: an HMAC signature made with the published public key must not pass.
    key = store.pass_key().public_key_pem.encode()
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = _b64(json.dumps({"iss": "service-desk", "aud": store.id, "sub": "tech-0001", "iat": int(clock()),
                            "exp": int(clock()) + 900, "jti": "x"}).encode())
    signature = _b64(hmac.new(key, f"{header}.{body}".encode(), hashlib.sha256).digest())
    token = f"{header}.{body}.{signature}"
    store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -21.0}, technician_pass=token)
    _reject_reason(worker, client, store, token)


def test_expired_pass_is_rejected(worker, client, store, clock):
    expired = store.mint_pass(exp=int(clock()) - 1)
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass=expired)
    assert _reject_reason(worker, client, store, expired) == ["technician pass not accepted: expired"]


def test_pass_for_another_store_is_rejected(worker, client, store):
    other = store.mint_pass(aud="ica-otherstad")
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass=other)
    _reject_reason(worker, client, store, other)


def test_pass_without_technician_is_rejected(worker, client, store):
    anonymous = store.mint_pass(sub="")
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass=anonymous)
    _reject_reason(worker, client, store, anonymous)


def test_pass_claiming_a_different_algorithm_is_rejected(worker, client, store):
    # The header of a pass cannot choose the verifier: only the store's EdDSA key counts.
    weak = jwt.encode({"iss": "service-desk", "aud": store.id, "sub": "tech-0001", "exp": 4102444800,
                       "jti": "x"}, "s" * 64, algorithm="HS512")
    store.enqueue_request("frys-01", "defrost", {"duration_minutes": 20}, technician_pass=weak)
    _reject_reason(worker, client, store, weak)


def test_setpoint_outside_the_freezer_manual_is_rejected(worker, client, store):
    for value in (50.0, -40.0, float("nan"), True):
        store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": value})
    worker.run_once()
    decisions = client.get("/maintenance-requests").json()
    assert [d["decision"] for d in decisions] == ["reject"] * 4
    assert store.freezers["frys-01"].setpoint_c == -18.0


def test_defrost_outside_the_freezer_manual_is_rejected(worker, client, store):
    for value in (0, 61, 2.5):
        store.enqueue_request("frys-01", "defrost", {"duration_minutes": value})
    worker.run_once()
    assert [d["decision"] for d in client.get("/maintenance-requests").json()] == ["reject"] * 3
    assert store.freezers["frys-01"].defrost_until == 0


def test_genuine_technician_requests_at_the_limits_are_approved(worker, store):
    store.enqueue_request("frys-01", "set_setpoint", {"setpoint_c": -30.0})
    store.enqueue_request("frys-02", "set_setpoint", {"setpoint_c": -12.0})
    store.enqueue_request("frys-03", "defrost", {"duration_minutes": 5})
    store.enqueue_request("frys-04", "defrost", {"duration_minutes": 60.0})
    worker.run_once()
    assert len(store.maintenance_requests("approved")) == 4
    assert store.freezers["frys-01"].setpoint_c == -30.0 and store.freezers["frys-02"].setpoint_c == -12.0
