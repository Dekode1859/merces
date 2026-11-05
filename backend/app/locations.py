"""Versioned India address reference data, independent of account storage."""

import json
from functools import cache
from pathlib import Path

from pydantic import BaseModel


class IndianState(BaseModel):
    name: str
    cities: list[str]


@cache
def india_locations() -> list[IndianState]:
    source = Path(__file__).with_name("data") / "india-locations.json"
    data = json.loads(source.read_text(encoding="utf-8"))
    return [IndianState.model_validate(state) for state in data["states"]]
