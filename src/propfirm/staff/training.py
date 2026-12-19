"""The training gate [staff spec 5c]: one course per section
(`config/staff/courses.toml`); a level of T1 or above in a section, and an
apprentice's graduation, need that section's course passed within
`training_valid_months` (policy, default 12)."""

import tomllib
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from propfirm.staff.model import DAY_MS, ROLES, add_months

COURSES_FILE = Path(__file__).resolve().parents[3] / "config" / "staff" / "courses.toml"


class TrainingError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Course:
    section: str
    course: str
    title: str
    version: int


@dataclass(frozen=True, slots=True)
class Passed:
    sid: str
    section: str
    course: str
    version: int
    passed_at: int
    assessor: str
    note: str


def load_courses(path: Path = COURSES_FILE) -> dict[str, Course]:
    with path.open("rb") as f:
        raw = tomllib.load(f)
    if set(raw) != set(ROLES):
        raise TrainingError(f"one course per section {sorted(ROLES)}; got {sorted(raw)}")
    out = {}
    for section, t in raw.items():
        if not isinstance(t, dict) or set(t) != {"course", "title", "version"}:
            raise TrainingError(f"[{section}]: course, title and version")
        if not all(isinstance(t[k], str) and t[k].strip() for k in ("course", "title")):
            raise TrainingError(f"[{section}]: course and title are text")
        if not isinstance(t["version"], int) or isinstance(t["version"], bool) or t["version"] < 1:
            raise TrainingError(f"[{section}] version: a whole number from 1")
        out[section] = Course(section, t["course"], t["title"], t["version"])
    return out


@cache
def courses() -> dict[str, Course]:
    return load_courses()


def valid_until(p: Passed, valid_months: int) -> int:
    return add_months(p.passed_at, valid_months)


def current(passes: list[Passed], section: str, now: int, valid_months: int) -> Passed | None:
    """The latest pass of the section's course still valid at `now`."""
    found = [p for p in passes if p.section == section and now < valid_until(p, valid_months)]
    return max(found, key=lambda p: p.passed_at, default=None)


EXPIRING_DAYS = 30  # a pass lapsing this soon shows as expiring (as the to-do list)


@dataclass(frozen=True, slots=True)
class SectionTraining:
    """One section's course for one member, as the Office shows it."""

    section: str
    course: str
    title: str
    version: int
    held: bool  # a level or role in this section is in force
    requested: bool  # a level or role in this section waits for approval
    status: str  # valid, expiring or missing
    passed_at: int | None
    valid_until: int | None
    assessor: str | None


def _section_of(grant: str, value: int | str) -> str | None:
    """The section a level (`kyc:1`) or role (`kyc`) grant is in."""
    if grant == "level":
        return str(value).split(":", 1)[0]
    if grant == "role":
        return str(value)
    return None


def member_training(
    passes: list[Passed],
    grants: list[tuple[str, int | str, bool, bool]],
    now: int,
    valid_months: int,
) -> list[SectionTraining]:
    """Every section's course for one member: the pass in force, until when,
    and whether a level there is held or waits for approval. `grants` are
    (grant, value, in force, requested) of the member's grants."""
    held: set[str] = set()
    requested: set[str] = set()
    for grant, value, in_force, waiting in grants:
        section = _section_of(grant, value)
        if section is None:
            continue
        if in_force:
            held.add(section)
        if waiting:
            requested.add(section)
    rows = []
    for section, course in courses().items():
        found = current(passes, section, now, valid_months)
        until = None if found is None else valid_until(found, valid_months)
        if until is None:
            status = "missing"
        elif until - now <= EXPIRING_DAYS * DAY_MS:
            status = "expiring"
        else:
            status = "valid"
        rows.append(
            SectionTraining(
                section=section,
                course=course.course,
                title=course.title,
                version=course.version,
                held=section in held,
                requested=section in requested,
                status=status,
                passed_at=None if found is None else found.passed_at,
                valid_until=until,
                assessor=None if found is None else found.assessor,
            )
        )
    return rows
