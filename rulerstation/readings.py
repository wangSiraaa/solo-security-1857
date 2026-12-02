"""Actual measurements (实录), original-measurement identity, and rounds.

Identity rules that the leave-one-out check depends on:

* Two distinct repeats that happen to read the same number (the two ``4``
  records in ``[4, 4, 8]``) are two *actual records* and count twice.
* A re-import of the *same original measurement* (same ``source_id``, even
  under a fresh import row / record id) is the same observation and can
  never increase the sample count.
* A certifiable round needs at least three **individually verifiable**
  readings; an unverifiable row is excluded and cannot be padded by imports.

Values are kept as ``fractions.Fraction`` so closed-range comparisons at
boundaries (mean exactly ``4`` or ``6``) are exact -- no float edge cases.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Iterable, List, Optional, Tuple

from probestation.crypto import mac, verify_mac

MIN_READINGS_PER_ROUND = 3


class RoundGateError(ValueError):
    """A round cannot be certified (too few unique verifiable readings)."""


def as_fraction(value) -> Fraction:
    """Convert int/str/Fraction (and clean decimal strings) exactly."""
    if isinstance(value, Fraction):
        return value
    if isinstance(value, int):
        return Fraction(value)
    if isinstance(value, float):
        # Go through the shortest decimal spelling so 4.5 is exact.
        return Fraction(str(value))
    return Fraction(str(value).strip())


def fmt_fraction(f: Fraction) -> str:
    """Human label: ``4``, ``2.5``, ``4.8``, or ``26/3`` when non-terminating."""
    if f.denominator == 1:
        return str(f.numerator)
    # Terminating decimal?
    from decimal import Decimal

    dec = Decimal(f.numerator) / Decimal(f.denominator)
    text = format(dec, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if "/" in text or len(text) > 12:
        return f"{f.numerator}/{f.denominator} (~{float(f):.4g})"
    return text


def frac_pair(f: Fraction) -> List[int]:
    return [f.numerator, f.denominator]


@dataclass(frozen=True)
class Reading:
    """One actual recorded measurement (一份实录).

    ``record_id`` names the concrete entry that an endpoint exclusion refers
    to; ``source_id`` names the original measurement for import dedup and
    defaults to ``record_id``.  ``tag`` (when present) is a per-record
    verification tag under the measuring line's key.
    """

    record_id: str
    value: Fraction
    source_id: str
    seq: int = 0
    taken_at: str = ""
    tag: str = ""

    @staticmethod
    def make(record_id: str, value, source_id: Optional[str] = None, seq: int = 0,
             taken_at: str = "") -> "Reading":
        return Reading(
            record_id=record_id,
            value=as_fraction(value),
            source_id=source_id or record_id,
            seq=seq,
            taken_at=taken_at,
        )

    def value_text(self) -> str:
        return fmt_fraction(self.value)

    def verification_body(self) -> dict:
        return {
            "record_id": self.record_id,
            "source_id": self.source_id,
            "value": frac_pair(self.value),
            "seq": self.seq,
            "taken_at": self.taken_at,
        }

    def as_dict(self) -> dict:
        return {
            "seq": self.seq,
            "record_id": self.record_id,
            "source_id": self.source_id,
            "value_num": self.value.numerator,
            "value_den": self.value.denominator,
            "value_text": self.value_text(),
            "taken_at": self.taken_at,
            "tag_present": bool(self.tag),
        }


class ReadingSeal:
    """Per-record verifiability: the measuring line signs each 实录."""

    def __init__(self, key: Optional[bytes] = None, material_id: str = "READING-LINE"):
        import secrets

        self.key = key or secrets.token_bytes(32)
        self.material_id = material_id

    def sign(self, record_id: str, value, source_id: Optional[str] = None,
             seq: int = 0, taken_at: str = "") -> Reading:
        r = Reading.make(record_id, value, source_id, seq, taken_at)
        tag = mac(self.key, r.verification_body())
        return Reading(
            record_id=r.record_id,
            value=r.value,
            source_id=r.source_id,
            seq=r.seq,
            taken_at=r.taken_at,
            tag=tag,
        )

    def verify(self, reading: Reading) -> bool:
        if not reading.tag:
            return False
        return verify_mac(self.key, reading.verification_body(), reading.tag)


def dedupe_readings(readings: Iterable[Reading]) -> Tuple[List[Reading], List[Reading]]:
    """Collapse repeated imports of the same ``source_id``.

    Returns ``(unique_in_first_seen_order, duplicates)``.  Equal values with
    different source ids stay as separate actual records.
    """
    seen: dict = {}
    unique: List[Reading] = []
    duplicates: List[Reading] = []
    for r in readings:
        if r.source_id in seen:
            duplicates.append(r)
        else:
            seen[r.source_id] = r
            unique.append(r)
    return unique, duplicates


def merge_imports(existing: Iterable[Reading], incoming: Iterable[Reading]
                  ) -> Tuple[List[Reading], List[Reading]]:
    """Merge an import batch into an existing round by original-measurement id."""
    merged = list(existing) + list(incoming)
    return dedupe_readings(merged)


@dataclass
class RoundEvent:
    at: str
    kind: str
    by: str = ""
    detail: dict = field(default_factory=dict)


@dataclass
class Round:
    """One same-fixture retest round for one named ruler."""

    round_id: str
    ruler_id: str
    fixture_id: str
    readings: List[Reading] = field(default_factory=list)
    status: str = "open"  # open | closed | reopened
    revision: int = 1
    events: List[RoundEvent] = field(default_factory=list)

    def add_reading(self, reading: Reading) -> Tuple[List[Reading], List[Reading]]:
        if self.status == "closed":
            raise RoundGateError(f"round {self.round_id} is closed; reopen it by issued order first")
        self.readings.append(reading)
        return dedupe_readings(self.readings)

    def unique_readings(self) -> List[Reading]:
        unique, _dups = dedupe_readings(self.readings)
        return sorted(unique, key=lambda r: (r.seq, r.record_id))

    def log(self, at: str, kind: str, by: str = "", **detail) -> RoundEvent:
        ev = RoundEvent(at=at, kind=kind, by=by, detail=detail)
        self.events.append(ev)
        return ev


def certified_readings(
    round_: Round,
    guard: Optional[ReadingSeal] = None,
    min_n: int = MIN_READINGS_PER_ROUND,
) -> Tuple[List[Reading], List[str]]:
    """Return the ordered, unique, individually verifiable readings.

    Unverifiable records are reported by id and excluded; the round is only
    certifiable when at least ``min_n`` remain.
    """
    unique = round_.unique_readings()
    bad: List[str] = []
    good: List[Reading] = []
    for r in unique:
        if guard is not None and not guard.verify(r):
            bad.append(r.record_id)
            continue
        good.append(r)
    if len(good) < min_n:
        raise RoundGateError(
            f"round {round_.round_id} has {len(good)} unique verifiable reading(s) "
            f"(need >= {min_n}); unverifiable={bad}"
        )
    return good, bad
