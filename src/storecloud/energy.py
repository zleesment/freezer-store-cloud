"""Energy of the store over the last hours: per freezer, per hour and the freezer that stands out.

Works on the hourly rows of the store API (`GET /energy`, docs/store-api.md)."""
from collections.abc import Iterable
from datetime import datetime

from pydantic import BaseModel

from storecloud.storeapi import EnergyHour


class FreezerEnergy(BaseModel):
    freezer_id: str
    energy_kwh: float | None          # total over the period; None when the freezer has no data
    door_openings: int | None         # total over the period; None when the freezer has no data
    avg_temperature_c: float | None   # mean of the hourly averages; None when the freezer has no data


class StoreHour(BaseModel):
    hour: datetime
    energy_kwh: float          # all freezers together
    door_openings: int


class EnergyReport(BaseModel):
    hours: int
    freezers: list[FreezerEnergy]          # sorted by freezer id, including freezers without data
    store_series: list[StoreHour]          # oldest first
    outlier: str | None                    # freezer with the most door openings; None without data


def summarise(rows: list[EnergyHour], hours: int, freezer_ids: Iterable[str] = ()) -> EnergyReport:
    """Totals per freezer and per hour of the store. Every id in `freezer_ids` is listed, with None
    values when it has no rows in the period. The outlier is the freezer with the most door
    openings, or None when no freezer had any; ties go to the freezer with the lower id."""
    per_freezer: dict[str, list[EnergyHour]] = {}
    per_hour: dict[datetime, list[EnergyHour]] = {}
    for row in rows:
        per_freezer.setdefault(row.freezer_id, []).append(row)
        per_hour.setdefault(row.hour, []).append(row)

    def freezer(freezer_id: str) -> FreezerEnergy:
        items = per_freezer.get(freezer_id)
        if not items:
            return FreezerEnergy(freezer_id=freezer_id, energy_kwh=None, door_openings=None,
                                 avg_temperature_c=None)
        return FreezerEnergy(
            freezer_id=freezer_id,
            energy_kwh=round(sum(r.energy_kwh for r in items), 2),
            door_openings=sum(r.door_openings for r in items),
            avg_temperature_c=round(sum(r.avg_temperature_c for r in items) / len(items), 1),
        )

    freezers = [freezer(fid) for fid in sorted(set(per_freezer) | set(freezer_ids))]
    series = [
        StoreHour(hour=hour, energy_kwh=round(sum(r.energy_kwh for r in items), 2),
                  door_openings=sum(r.door_openings for r in items))
        for hour, items in sorted(per_hour.items())
    ]
    outlier = None
    counted = [f for f in freezers if f.door_openings]   # None (no data) and 0 never stand out
    if counted:
        outlier = max(counted, key=lambda f: f.door_openings).freezer_id   # first of equals: lower id
    return EnergyReport(hours=hours, freezers=freezers, store_series=series, outlier=outlier)
