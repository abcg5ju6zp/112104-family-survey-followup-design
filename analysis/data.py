"""读取 data/ 下的交换表并转换为带类型的记录。只使用标准库。"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def read_table(name: str) -> list[dict[str, str]]:
    """读取一张交换表，空字段保留为空字符串。"""
    with (DATA_DIR / f"{name}.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


@dataclass(frozen=True)
class Round:
    round_id: str
    frame_date: str
    contact_until: str
    instrument: str


@dataclass(frozen=True)
class CrosswalkItem:
    instrument: str
    item: str
    dimension: str
    unit: str          # caregiver 或 relationship
    mode: str
    scale: float
    direction: str
    comparable: bool


@dataclass(frozen=True)
class CareLink:
    link: str
    caregiver: str
    household: str
    resident: str
    group: str
    valid_from: str
    valid_to: str


@dataclass(frozen=True)
class ConsentRecord:
    caregiver: str
    effective: str
    scope: str         # all / contact / publication
    status: str        # granted / withdrawn


@dataclass(frozen=True)
class Draw:
    sample: str
    round_id: str
    link: str
    station: str
    probability: float
    drawn: bool


@dataclass(frozen=True)
class Contact:
    sample: str
    day: str
    status: str        # responded/no_contact/refused/ineligible/unclosed


@dataclass(frozen=True)
class Answer:
    sample: str
    item: str
    value: float
    answered_by: str   # self / proxy


@dataclass(frozen=True)
class DuplicateProof:
    left: str
    right: str


@dataclass(frozen=True)
class SensitivityBound:
    dimension: str
    group: str
    low: float
    high: float


@dataclass(frozen=True)
class FollowupResource:
    round_id: str
    mode: str
    slots: int
    max_tries_per_household: int


@dataclass(frozen=True)
class Communication:
    household: str
    mode: str
    existing_appointments: int


def _rows(name: str) -> list[dict[str, str]]:
    return read_table(name)


def load_rounds() -> dict[str, Round]:
    return {
        r["round"]: Round(r["round"], r["frame_date"], r["contact_until"], r["instrument"])
        for r in _rows("survey_rounds")
    }


def load_crosswalk() -> dict[tuple[str, str], CrosswalkItem]:
    out = {}
    for r in _rows("item_crosswalk"):
        key = (r["instrument"], r["item"])
        out[key] = CrosswalkItem(
            r["instrument"], r["item"], r["dimension"], r["unit"], r["mode"],
            float(r["scale"]), r["direction"], r["comparable"] == "1",
        )
    return out


def load_links() -> dict[str, CareLink]:
    return {
        r["link"]: CareLink(
            r["link"], r["caregiver"], r["household"], r["resident"], r["group"],
            r["from"], r["to"],
        )
        for r in _rows("care_links")
    }


def load_consents() -> list[ConsentRecord]:
    return [
        ConsentRecord(r["caregiver"], r["effective"], r["scope"], r["status"])
        for r in _rows("consent")
    ]


def load_draws() -> list[Draw]:
    return [
        Draw(r["sample"], r["round"], r["link"], r["station"],
             float(r["probability"]), r["drawn"] == "1")
        for r in _rows("draws")
    ]


def load_contacts() -> list[Contact]:
    return [Contact(r["sample"], r["day"], r["status"]) for r in _rows("contacts")]


def load_answers() -> list[Answer]:
    return [
        Answer(r["sample"], r["item"], float(r["value"]), r["answered_by"])
        for r in _rows("answers")
    ]


def load_duplicates() -> list[DuplicateProof]:
    return [DuplicateProof(r["left"], r["right"]) for r in _rows("duplicate_proofs")]


def load_sensitivity() -> dict[tuple[str, str], SensitivityBound]:
    return {
        (r["dimension"], r["group"]): SensitivityBound(
            r["dimension"], r["group"], float(r["low"]), float(r["high"]))
        for r in _rows("sensitivity")
    }


def load_resources() -> dict[tuple[str, str], FollowupResource]:
    return {
        (r["round"], r["mode"]): FollowupResource(
            r["round"], r["mode"], int(r["slots"]), int(r["max_tries_per_household"]))
        for r in _rows("followup_resources")
    }


def load_communication() -> dict[str, Communication]:
    return {
        r["household"]: Communication(
            r["household"], r["mode"], int(r["existing_appointments"]))
        for r in _rows("communication")
    }
