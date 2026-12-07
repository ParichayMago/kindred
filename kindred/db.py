"""The research database: one SQLite file, kept wherever the user chooses."""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from kindred.dates import Date, parse_date

SCHEMA_VERSION = 1

_SCHEMA = """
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


class DatabaseError(Exception):
    pass


@dataclass
class Event:
    kind: str
    date: Date | None = None
    place: str | None = None


@dataclass
class Person:
    id: int
    name: str
    events: list[Event] = field(default_factory=list)

    def event(self, kind):
        return next((e for e in self.events if e.kind == kind), None)


def create(path):
    path = Path(path)
    if path.exists():
        raise DatabaseError(f"{path} already exists; I won't overwrite it.")
    if not path.parent.is_dir():
        raise DatabaseError(f"The folder {path.parent} doesn't exist.")
    conn = _connect(path)
    with conn:
        conn.executescript(_SCHEMA)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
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
    if version != SCHEMA_VERSION:
        conn.close()
        if version == 0:
            raise DatabaseError(f"{path} is not a Kindred database.")
        raise DatabaseError(
            f"{path} was made by a newer version of Kindred "
            f"(format {version}); this one reads format {SCHEMA_VERSION}.")
    return conn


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
    row = conn.execute(
        "SELECT id, name FROM person WHERE id = ?", (person_id,)).fetchone()
    if row is None:
        return None
    person = Person(*row)
    _add_events(conn, {person.id: person}, "WHERE person_id = ?", (person_id,))
    return person


def list_people(conn):
    """Everyone, with their events, in the order they were added."""
    people = {row[0]: Person(*row) for row in conn.execute(
        "SELECT id, name FROM person ORDER BY id")}
    _add_events(conn, people)
    return list(people.values())


def _add_events(conn, people, where="", params=()):
    for person_id, kind, date, place in conn.execute(
            f"SELECT person_id, kind, date, place FROM event {where}"
            f" ORDER BY date_sort IS NULL, date_sort, id", params):
        people[person_id].events.append(
            Event(kind, parse_date(date) if date else None, place))
