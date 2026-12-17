"""Approval of maintenance requests from service technicians (docs/store-api.md).

A freezer forwards every request to this service. The request is approved when its
technician pass holds and the request itself is well formed and within the freezer
manual's limits; otherwise it is rejected.
"""
import logging
import math
from collections.abc import Callable
from typing import Any

import jwt

from storecloud.db import Database, MaintenanceDecision
from storecloud.storeapi import MaintenanceRequest, PassKey, StoreApi, StoreApiError

log = logging.getLogger(__name__)

# action -> (the parameter it needs, whether it is an integer, lowest and highest allowed value)
ACTIONS: dict[str, tuple[str, bool, float, float]] = {
    "set_setpoint": ("setpoint_c", False, -30.0, -12.0),
    "defrost": ("duration_minutes", True, 5, 60),
}


class Rejected(Exception):
    """The request must not be carried out; the message is the reason given to the store."""


class PassChecker:
    """Checks technician passes: JSON Web Tokens signed by the service desk with the store's key.

    Only the key from the store API decides the algorithm, issuer and audience. The token
    cannot choose them, and an unsigned token is never accepted.
    """

    def __init__(self, key: PassKey, clock: Callable[[], float]):
        self.key, self.clock = key, clock

    def claims(self, token: str) -> dict[str, Any]:
        """The verified claims of the pass. Raises `Rejected` when it is not good."""
        try:
            claims = jwt.decode(
                token, self.key.public_key_pem,
                algorithms=[self.key.algorithm],
                issuer=self.key.issuer,
                audience=self.key.audience,
                options={"require": ["iss", "aud", "sub", "iat", "exp", "jti"],
                         # Expiry is checked below against this service's clock, not the
                         # clock of the technician's device.
                         "verify_exp": False},
            )
        except jwt.PyJWTError as error:
            raise Rejected(f"technician pass not accepted: {error}") from error
        if claims["exp"] <= self.clock():
            raise Rejected("technician pass not accepted: expired")
        if not isinstance(claims["sub"], str) or not claims["sub"]:
            raise Rejected("technician pass not accepted: no technician")
        return claims


def check_action(request: MaintenanceRequest) -> None:
    """The request names a known action and carries the parameter that action needs, in range."""
    spec = ACTIONS.get(request.action)
    if spec is None:
        raise Rejected(f"unknown action {request.action!r}")
    parameter, integer, low, high = spec
    value = request.params.get(parameter)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise Rejected(f"{request.action} needs a number in {parameter!r}")
    if integer and value != int(value):
        raise Rejected(f"{request.action} needs a whole number in {parameter!r}")
    if not low <= value <= high:
        raise Rejected(f"{parameter} {value} is outside {low:g} to {high:g}")


class Approver:
    """Decides the pending maintenance requests of the store."""

    def __init__(self, api: StoreApi, db: Database, clock: Callable[[], float]):
        self.api, self.db, self.clock = api, db, clock
        self._checker: PassChecker | None = None

    def checker(self) -> PassChecker:
        if self._checker is None:
            self._checker = PassChecker(self.api.technician_pass_key(), self.clock)
        return self._checker

    def decide(self, request: MaintenanceRequest) -> MaintenanceDecision:
        technician, decision, reason = None, "approve", None
        try:
            technician = self.checker().claims(request.technician_pass)["sub"]
            check_action(request)
        except Rejected as rejected:
            decision, reason = "reject", str(rejected)[:200]
        return MaintenanceDecision(
            request_id=request.id, freezer_id=request.freezer_id, action=request.action, params=request.params,
            technician=technician, decision=decision, reason=reason, decided_at=self.clock(),
        )

    def run_once(self) -> int:
        """Decides every pending request. Returns how many were decided."""
        decided = 0
        for request in self.api.maintenance_requests("pending"):
            decision = self.decide(request)
            try:
                self.api.decide(request.id, decision.decision, decision.reason)
            except StoreApiError as error:
                if error.code == "already_decided":   # expired or decided meanwhile
                    continue
                raise
            self.db.save_decision(decision)
            log.info("maintenance request %s on %s: %s %s", request.id, request.freezer_id,
                     decision.decision, decision.reason or "")
            decided += 1
        return decided
