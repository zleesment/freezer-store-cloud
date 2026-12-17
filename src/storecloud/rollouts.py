"""Software rollouts: one version brought to a set of freezers, carried out in the background.

A rollout lives in memory (docs/features/remote-software-installation.md#rollout-state). The HTTP
API starts rollouts and reads them; the worker calls `advance` once per pass to send the install
commands and follow them in the store API.
"""
import copy
import threading
from collections.abc import Callable
from dataclasses import dataclass

from storecloud.storeapi import StoreApi, StoreApiError

# freezer states, in order: pending -> sent -> downloading -> installing -> installed
PENDING, SENT, DOWNLOADING, INSTALLING, INSTALLED, FAILED = (
    "pending", "sent", "downloading", "installing", "installed", "failed")
FINISHED_FREEZER_STATES = (INSTALLED, FAILED)

# rollout states
RUNNING, COMPLETED, FAILED_ROLLOUT = "running", "completed", "failed"


class RolloutBusy(Exception):
    """Another rollout is still running."""


@dataclass
class FreezerProgress:
    freezer_id: str
    state: str = PENDING
    install_id: str | None = None   # the store API's id of the install we sent


@dataclass
class Rollout:
    id: int
    version: str
    created_at: float
    freezers: list[FreezerProgress]
    state: str = RUNNING
    finished_at: float | None = None


class Rollouts:
    """Keeps the rollouts of this process. All methods are safe to call from several threads."""

    def __init__(self, clock: Callable[[], float]):
        self.clock = clock
        self._lock = threading.RLock()
        self._rollouts: dict[int, Rollout] = {}
        self._next_id = 1

    def start(self, version: str, freezer_ids: list[str]) -> Rollout:
        """Starts a rollout. Raises `RolloutBusy` while another one is running."""
        with self._lock:
            if any(r.state == RUNNING for r in self._rollouts.values()):
                raise RolloutBusy("another rollout is running")
            rollout = Rollout(id=self._next_id, version=version, created_at=self.clock(),
                              freezers=[FreezerProgress(freezer_id) for freezer_id in freezer_ids])
            self._next_id += 1
            self._rollouts[rollout.id] = rollout
            self._finish_if_done(rollout)
            return copy.deepcopy(rollout)

    def get(self, rollout_id: int) -> Rollout | None:
        with self._lock:
            rollout = self._rollouts.get(rollout_id)
            return copy.deepcopy(rollout) if rollout else None

    def all(self) -> list[Rollout]:
        """Newest first."""
        with self._lock:
            return [copy.deepcopy(self._rollouts[i]) for i in sorted(self._rollouts, reverse=True)]

    def advance(self, api: StoreApi) -> None:
        """One pass over the running rollouts: send the pending installs, follow the sent ones.

        A store call refused as busy leaves the freezer pending for the next pass; any other
        refusal marks the freezer failed. A failed read of the store API raises to the caller.
        """
        with self._lock:
            running = [r for r in self._rollouts.values() if r.state == RUNNING]
            if not running:
                return
            freezers = {f.id: f for f in api.freezers()}
            for rollout in running:
                for progress in rollout.freezers:
                    if progress.state == PENDING:
                        self._send(api, rollout, progress)
                    elif progress.state not in FINISHED_FREEZER_STATES:
                        self._follow(progress, freezers.get(progress.freezer_id))
                self._finish_if_done(rollout)

    def _send(self, api: StoreApi, rollout: Rollout, progress: FreezerProgress) -> None:
        try:
            install = api.install(progress.freezer_id, rollout.version)
        except StoreApiError as error:
            if error.code in ("install_in_progress", "unreachable"):
                return                                   # busy or store unreachable: try again next pass
            if error.code == "already_installed":
                progress.state = INSTALLED                # it runs the version already
            else:
                progress.state = FAILED
            return
        progress.install_id, progress.state = install.id, SENT

    @staticmethod
    def _follow(progress: FreezerProgress, freezer) -> None:
        install = freezer.install if freezer else None
        if install is None or install.id != progress.install_id:
            return                                       # the store has not reported our install yet
        progress.state = install.state

    def _finish_if_done(self, rollout: Rollout) -> None:
        if rollout.state != RUNNING:
            return
        if all(f.state in FINISHED_FREEZER_STATES for f in rollout.freezers):
            failed = any(f.state == FAILED for f in rollout.freezers)
            rollout.state = FAILED_ROLLOUT if failed else COMPLETED
            rollout.finished_at = self.clock()
