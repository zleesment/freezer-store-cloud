"""Energy of the store over the last hours: per freezer, per hour and the freezer that stands out.

Works on the hourly rows of the store API (`GET /energy`, docs/store-api.md)."""
from datetime import datetime

from pydantic import BaseModel

from storecloud.storeapi import EnergyHour


class FreezerEnergy(BaseModel):
    freezer_id: str
    energy_kwh: float          # total over the period
    door_openings: int         # total over the period
    avg_temperature_c: float   # mean of the hourly averages


class StoreHour(BaseModel):
    hour: datetime
    energy_kwh: float          # all freezers together
    door_openings: int


class EnergyReport(BaseModel):
    hours: int
    freezers: list[FreezerEnergy]          # sorted by freezer id
    store_series: list[StoreHour]          # oldest first
    outlier: str | None                    # freezer with the most door openings; None without data


def summarise(rows: list[EnergyHour], hours: int) -> EnergyReport:
    """Totals per freezer and per hour of the store. The outlier is the freezer with the most door
    openings, or None when no freezer had any; ties go to the freezer with the lower id."""
    per_freezer: dict[str, list[EnergyHour]] = {}
    per_hour: dict[datetime, list[EnergyHour]] = {}
    for row in rows:
        per_freezer.setdefault(row.freezer_id, []).append(row)
        per_hour.setdefault(row.hour, []).append(row)

    freezers = [
        FreezerEnergy(
            freezer_id=freezer_id,
            energy_kwh=round(sum(r.energy_kwh for r in items), 2),
            door_openings=sum(r.door_openings for r in items),
            avg_temperature_c=round(sum(r.avg_temperature_c for r in items) / len(items), 1),
        )
        for freezer_id, items in sorted(per_freezer.items())
    ]
    series = [
        StoreHour(hour=hour, energy_kwh=round(sum(r.energy_kwh for r in items), 2),
                  door_openings=sum(r.door_openings for r in items))
        for hour, items in sorted(per_hour.items())
    ]
    outlier = None
    if freezers and max(f.door_openings for f in freezers) > 0:
        outlier = max(freezers, key=lambda f: f.door_openings).freezer_id   # first of equals: lower id
    return EnergyReport(hours=hours, freezers=freezers, store_series=series, outlier=outlier)
