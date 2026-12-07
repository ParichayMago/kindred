"""The research database: one SQLite file, kept wherever the user chooses."""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from kindred.dates import Date, parse_date

_SCHEMA_V1 = """
CREATE TABLE person (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL
);

CREATE TABLE event (
    id        INTEGER PRIMARY KEY,
    person_id INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
    kind      TEXT NOT NULL,
    date      TEXT,
    date_sort INTEGER,
    place     TEXT,
    CHECK (date IS NOT NULL OR place IS NOT NULL)
);

CREATE INDEX event_person ON event(person_id);
"""

# Each entry upgrades the database by one format version, in order.
_UPGRADES = [
    """
    CREATE TABLE parent (
        child_id  INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        role      TEXT NOT NULL,
        parent_id INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        PRIMARY KEY (child_id, role),
        CHECK (child_id != parent_id)
    );

    CREATE INDEX parent_parent ON parent(parent_id);
    """,
    """
    CREATE TABLE marriage (
        id         INTEGER PRIMARY KEY,
        husband_id INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        wife_id    INTEGER NOT NULL REFERENCES person(id) ON DELETE CASCADE,
        date       TEXT,
        date_sort  INTEGER,
        place      TEXT,
        UNIQUE (husband_id, wife_id),
        CHECK (husband_id != wife_id)
    );

    CREATE INDEX marriage_wife ON marriage(wife_id);
    """,
]

SCHEMA_VERSION = 1 + len(_UPGRADES)

ROLES = ("father", "mother")
SPOUSE_ROLES = ("husband", "wife")

_MALE_ROLES = {"father", "husband"}
_FEMALE_ROLES = {"mother", "wife"}


class DatabaseError(Exception):
    pass


@dataclass
class Event:
    kind: str
    date: Date | None = None
    place: str | None = None


@dataclass
class Marriage:
    spouse: "Person"
    spouse_role: str  # "husband" or "wife"
    date: Date | None = None
    place: str | None = None


@dataclass
class Person:
    id: int
    name: str
    events: list[Event] = field(default_factory=list)
    parents: dict[str, "Person"] = field(default_factory=dict, repr=False)
    children: list["Person"] = field(default_factory=list, repr=False)
    marriages: list[Marriage] = field(default_factory=list, repr=False)

    def event(self, kind):
        return next((e for e in self.events if e.kind == kind), None)

    def __str__(self):
        return f"{self.name} ({self.id})"


def create(path):
    path = Path(path)
    if path.exists():
        raise DatabaseError(f"{path} already exists; I won't overwrite it.")
    if not path.parent.is_dir():
        raise DatabaseError(f"The folder {path.parent} doesn't exist.")
    conn = _connect(path)
    _run_script(conn, _SCHEMA_V1 + "PRAGMA user_version = 1;")
    _upgrade(conn, 1)
    return conn


def open_existing(path):
    path = Path(path)
    if not path.is_file():
        raise DatabaseError(
            f"There is no database at {path}.\n"
            f"To start a new one there, run: kindred init --db {path}")
    conn = _connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.DatabaseError:
        conn.close()
        raise DatabaseError(f"{path} is not a Kindred database.") from None
    if version == 0 or version > SCHEMA_VERSION:
        conn.close()
        if version == 0:
            raise DatabaseError(f"{path} is not a Kindred database.")
        raise DatabaseError(
            f"{path} was made by a newer version of Kindred "
            f"(format {version}); this one reads format {SCHEMA_VERSION}.")
    _upgrade(conn, version)
    return conn


def _upgrade(conn, version):
    for number, script in enumerate(_UPGRADES[version - 1:], version + 1):
        _run_script(conn, f"{script}\nPRAGMA user_version = {number};")


def _run_script(conn, script):
    """Run a schema script as one transaction: all of it or none."""
    try:
        conn.executescript(f"BEGIN;\n{script}\nCOMMIT;")
    except BaseException:
        if conn.in_transaction:
            conn.rollback()
        conn.close()
        raise


def _connect(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def add_person(conn, name, events=()):
    with conn:
        person_id = conn.execute(
            "INSERT INTO person (name) VALUES (?)", (name,)).lastrowid
        for event in events:
            conn.execute(
                "INSERT INTO event (person_id, kind, date, date_sort, place)"
                " VALUES (?, ?, ?, ?, ?)",
                (person_id, event.kind,
                 str(event.date) if event.date else None,
                 event.date.sort_key if event.date else None,
                 event.place))
    return person_id


def get_person(conn, person_id):
    """A person with their events, parents, marriages and children.

    Each child comes with both of their recorded parents, so the children can
    be told apart by their other parent. Children and marriages are in no set
    order.
    """
    person = _load(conn, [person_id]).get(person_id)
    if person is None:
        return None
    parent_ids = dict(conn.execute(
        "SELECT role, parent_id FROM parent WHERE child_id = ?", (person_id,)))
    child_ids = [row[0] for row in conn.execute(
        "SELECT child_id FROM parent WHERE parent_id = ?", (person_id,))]
    marks = ", ".join("?" * len(child_ids))
    childrens_parents = conn.execute(
        f"SELECT child_id, role, parent_id FROM parent"
        f" WHERE child_id IN ({marks})", child_ids).fetchall()
    marriages = conn.execute(
        "SELECT husband_id, wife_id, date, place FROM marriage"
        " WHERE husband_id = ? OR wife_id = ?",
        (person_id, person_id)).fetchall()

    wanted = set(parent_ids.values()) | set(child_ids)
    wanted |= {row[2] for row in childrens_parents}
    wanted |= {row[0] for row in marriages} | {row[1] for row in marriages}
    wanted.discard(person_id)
    people = _load(conn, list(wanted))
    people[person_id] = person

    person.parents = {role: people[parent_ids[role]]
                      for role in ROLES if role in parent_ids}
    person.children = [people[i] for i in child_ids]
    for child_id, role, parent_id in childrens_parents:
        people[child_id].parents[role] = people[parent_id]
    for husband_id, wife_id, date, place in marriages:
        if husband_id == person_id:
            spouse, role = people[wife_id], "wife"
        else:
            spouse, role = people[husband_id], "husband"
        person.marriages.append(
            Marriage(spouse, role, parse_date(date) if date else None, place))
    return person


def list_people(conn):
    """Everyone, with their events, in the order they were added."""
    people = {row[0]: Person(*row) for row in conn.execute(
        "SELECT id, name FROM person ORDER BY id")}
    _add_events(conn, people)
    return list(people.values())


def set_parents(conn, child_id, parents):
    """Record a child's parents, given as {"father": id, "mother": id}.

    Either role can be left out. Returns {role: previous parent} for each
    role that already had a different parent recorded, which is replaced.
    Nothing is changed if any of it would be impossible.
    """
    with conn:
        child = _require(conn, child_id)
        given = {role: _require(conn, parents[role])
                 for role in ROLES if role in parents}
        if len(given) == 2 and given["father"].id == given["mother"].id:
            raise DatabaseError(
                f"{given['father']} can't be both father and mother.")

        current = dict(conn.execute(
            "SELECT role, parent_id FROM parent WHERE child_id = ?",
            (child_id,)))
        replaced = {}
        for role, parent in given.items():
            if parent.id == child.id:
                raise DatabaseError(f"{child} can't be their own {role}.")
            previous = current.get(role)
            if previous == parent.id:
                continue
            if previous is not None:
                replaced[role] = _require(conn, previous)
            conn.execute(
                "INSERT INTO parent (child_id, role, parent_id) VALUES (?, ?, ?)"
                " ON CONFLICT (child_id, role)"
                " DO UPDATE SET parent_id = excluded.parent_id",
                (child_id, role, parent.id))

        # Checked against the result, so that swapping a father and mother
        # entered the wrong way round works in one go. Raising rolls back.
        for role, parent in given.items():
            _check_parent(conn, child, role, parent)
        return replaced


def _check_parent(conn, child, role, parent):
    _check_consistent(conn, parent, role)

    is_descendant = conn.execute(
        "WITH RECURSIVE descendant(id) AS ("
        "  SELECT child_id FROM parent WHERE parent_id = ?"
        "  UNION"
        "  SELECT parent.child_id FROM parent"
        "  JOIN descendant ON parent.parent_id = descendant.id)"
        " SELECT 1 FROM descendant WHERE id = ?",
        (child.id, parent.id)).fetchone()
    if is_descendant:
        raise DatabaseError(
            f"{parent} is a descendant of {child}, so can't be their {role}.")


def set_marriage(conn, husband_id, wife_id, date=None, place=None):
    """Record a marriage, or update the date and place of one recorded.

    Returns None for a new marriage, otherwise a list of
    (what, old value, new value) for each detail that changed. A date or place
    left as None is kept as it is.
    """
    with conn:
        husband = _require(conn, husband_id)
        wife = _require(conn, wife_id)
        if husband.id == wife.id:
            raise DatabaseError(f"{husband} can't marry themselves.")

        current = conn.execute(
            "SELECT date, place FROM marriage"
            " WHERE husband_id = ? AND wife_id = ?",
            (husband.id, wife.id)).fetchone()
        if current is None:
            conn.execute(
                "INSERT INTO marriage (husband_id, wife_id, date, date_sort,"
                " place) VALUES (?, ?, ?, ?, ?)",
                (husband.id, wife.id, str(date) if date else None,
                 date.sort_key if date else None, place))
            changes = None
        else:
            old_date, old_place = current
            changes = []
            if date is not None and str(date) != old_date:
                changes.append(("date", old_date, str(date)))
                conn.execute(
                    "UPDATE marriage SET date = ?, date_sort = ?"
                    " WHERE husband_id = ? AND wife_id = ?",
                    (str(date), date.sort_key, husband.id, wife.id))
            if place is not None and place != old_place:
                changes.append(("place", old_place, place))
                conn.execute(
                    "UPDATE marriage SET place = ?"
                    " WHERE husband_id = ? AND wife_id = ?",
                    (place, husband.id, wife.id))

        _check_consistent(conn, husband, "husband")
        _check_consistent(conn, wife, "wife")
        return changes


def _check_consistent(conn, person, role):
    """Refuse a role that clashes with one recorded, like a father as a wife.

    Called after a change is made, so that raising rolls it back.
    """
    clashing = _FEMALE_ROLES if role in _MALE_ROLES else _MALE_ROLES
    for other_role in sorted(clashing):
        if other_role in ROLES:
            row = conn.execute(
                "SELECT child_id FROM parent WHERE parent_id = ? AND role = ?"
                " ORDER BY child_id LIMIT 1",
                (person.id, other_role)).fetchone()
        else:
            spouse_column = "wife_id" if other_role == "husband" else "husband_id"
            row = conn.execute(
                f"SELECT {spouse_column} FROM marriage"
                f" WHERE {other_role}_id = ? ORDER BY id LIMIT 1",
                (person.id,)).fetchone()
        if row:
            raise DatabaseError(
                f"{person} is recorded as the {other_role} of "
                f"{_require(conn, row[0])}, so can't be a {role}.")


def _require(conn, person_id):
    person = _load(conn, [person_id]).get(person_id)
    if person is None:
        raise DatabaseError(f"There is no person {person_id}.")
    return person


def _load(conn, ids):
    """People by id, with their events; ids that don't exist are left out."""
    if not ids:
        return {}
    marks = ", ".join("?" * len(ids))
    people = {row[0]: Person(*row) for row in conn.execute(
        f"SELECT id, name FROM person WHERE id IN ({marks})", ids)}
    _add_events(conn, people, f"WHERE person_id IN ({marks})", ids)
    return people


def _add_events(conn, people, where="", params=()):
    for person_id, kind, date, place in conn.execute(
            f"SELECT person_id, kind, date, place FROM event {where}"
            f" ORDER BY date_sort IS NULL, date_sort, id", params):
        people[person_id].events.append(
            Event(kind, parse_date(date) if date else None, place))
