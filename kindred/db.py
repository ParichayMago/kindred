"""The research database: one SQLite file, kept wherever the user chooses."""

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from kindred.dates import Date, parse_date
from kindred.search import fold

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
    # Numbers of removed people are never given out again, so a number in
    # the researcher's notes can't come to mean someone else.
    """
    CREATE TABLE next_person_number (number INTEGER NOT NULL);
    INSERT INTO next_person_number SELECT coalesce(max(id), 0) + 1 FROM person;
    """,
    # AUTOINCREMENT, so a removed source's number is never given out again.
    # A citation rests one fact, an event or a marriage, on a source.
    """
    CREATE TABLE source (
        id    INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL
    );

    CREATE TABLE citation (
        id          INTEGER PRIMARY KEY,
        source_id   INTEGER NOT NULL REFERENCES source(id) ON DELETE CASCADE,
        event_id    INTEGER REFERENCES event(id) ON DELETE CASCADE,
        marriage_id INTEGER REFERENCES marriage(id) ON DELETE CASCADE,
        reference   TEXT,
        CHECK ((event_id IS NULL) != (marriage_id IS NULL))
    );

    CREATE INDEX citation_source ON citation(source_id);
    CREATE INDEX citation_event ON citation(event_id);
    CREATE INDEX citation_marriage ON citation(marriage_id);
    """,
    # What each source gives for the fact, and whether it's the one believed:
    # the fact then has the date and place it gives. At most one per fact.
    """
    ALTER TABLE citation ADD COLUMN date TEXT;
    ALTER TABLE citation ADD COLUMN place TEXT;
    ALTER TABLE citation ADD COLUMN believed INTEGER NOT NULL DEFAULT 0;

    CREATE UNIQUE INDEX citation_believed_event ON citation(event_id)
        WHERE believed AND event_id IS NOT NULL;
    CREATE UNIQUE INDEX citation_believed_marriage ON citation(marriage_id)
        WHERE believed AND marriage_id IS NOT NULL;
    """,
    # A source is believed for a fact's date or place separately, so the
    # date can come from one source and the place from another or from none.
    # The believed column above is no longer used; these take over from it.
    """
    ALTER TABLE citation ADD COLUMN believed_date INTEGER NOT NULL DEFAULT 0;
    ALTER TABLE citation ADD COLUMN believed_place INTEGER NOT NULL DEFAULT 0;
    UPDATE citation SET believed_date = 1 WHERE believed AND date IS NOT NULL;
    UPDATE citation SET believed_place = 1 WHERE believed AND place IS NOT NULL;

    CREATE UNIQUE INDEX citation_believed_date_event ON citation(event_id)
        WHERE believed_date AND event_id IS NOT NULL;
    CREATE UNIQUE INDEX citation_believed_date_marriage
        ON citation(marriage_id) WHERE believed_date AND marriage_id IS NOT NULL;
    CREATE UNIQUE INDEX citation_believed_place_event ON citation(event_id)
        WHERE believed_place AND event_id IS NOT NULL;
    CREATE UNIQUE INDEX citation_believed_place_marriage
        ON citation(marriage_id) WHERE believed_place AND marriage_id IS NOT NULL;
    """,
    # Citations for who a person's father and mother are. Each rests on one
    # link, so it goes when that parent is replaced or removed.
    """
    CREATE UNIQUE INDEX parent_link ON parent(child_id, role, parent_id);

    CREATE TABLE parent_citation (
        id        INTEGER PRIMARY KEY,
        source_id INTEGER NOT NULL REFERENCES source(id) ON DELETE CASCADE,
        child_id  INTEGER NOT NULL,
        role      TEXT NOT NULL,
        parent_id INTEGER NOT NULL,
        reference TEXT,
        FOREIGN KEY (child_id, role, parent_id)
            REFERENCES parent(child_id, role, parent_id) ON DELETE CASCADE
    );

    CREATE INDEX parent_citation_link
        ON parent_citation(child_id, role, parent_id);
    CREATE INDEX parent_citation_source ON parent_citation(source_id);
    """,
    # The exact wording of the entry a citation points to.
    """
    ALTER TABLE citation ADD COLUMN text TEXT;
    ALTER TABLE parent_citation ADD COLUMN text TEXT;
    """,
]

SCHEMA_VERSION = 1 + len(_UPGRADES)

EVENT_KINDS = ("birth", "baptism", "death", "burial")
PARTS = ("date", "place")  # the parts of a fact a source is believed for
FACT_KINDS = EVENT_KINDS + ("marriage",)
ROLES = ("father", "mother")
SPOUSE_ROLES = ("husband", "wife")

_MALE_ROLES = {"father", "husband"}
_FEMALE_ROLES = {"mother", "wife"}


class DatabaseError(Exception):
    pass


@dataclass
class Citation:
    source_id: int
    title: str
    reference: str | None = None
    date: Date | None = None  # what the source gives for the fact
    place: str | None = None
    believed_date: bool = False  # the fact's date follows this source
    believed_place: bool = False
    text: str | None = None  # the exact wording of the entry

    def __str__(self):
        if self.reference:
            return f"{self.title}, {self.reference}"
        return self.title


@dataclass
class Event:
    kind: str
    date: Date | None = None
    place: str | None = None
    id: int | None = None
    citations: list[Citation] = field(default_factory=list)


@dataclass
class Marriage:
    spouse: "Person"
    spouse_role: str  # "husband" or "wife"
    date: Date | None = None
    place: str | None = None
    citations: list[Citation] = field(default_factory=list)


@dataclass
class Source:
    id: int
    title: str
    # (person, fact kind, citation, the parent or None) for each fact resting
    # on the source, where the kind of a parent is "father" or "mother"; a
    # marriage appears once for each spouse.
    citations: list = field(default_factory=list)

    def __str__(self):
        return f"source {self.id} ({self.title})"


@dataclass
class Person:
    id: int
    name: str
    events: list[Event] = field(default_factory=list)
    parents: dict[str, "Person"] = field(default_factory=dict, repr=False)
    # {role: citations for who that parent is}, loaded with the parents
    parent_citations: dict[str, list[Citation]] = field(
        default_factory=dict, repr=False)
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
            "SELECT number FROM next_person_number").fetchone()[0]
        conn.execute("UPDATE next_person_number SET number = number + 1")
        conn.execute(
            "INSERT INTO person (id, name) VALUES (?, ?)", (person_id, name))
        for event in events:
            conn.execute(
                "INSERT INTO event (person_id, kind, date, date_sort, place)"
                " VALUES (?, ?, ?, ?, ?)",
                (person_id, event.kind,
                 str(event.date) if event.date else None,
                 event.date.sort_key if event.date else None,
                 event.place))
    return person_id


def update_person(conn, person_id, name=None, dates=None, places=None,
                  clear=()):
    """Correct a person's name, or the dates and places of their events.

    dates and places map an event kind ("birth", "burial", ...) to the new
    value;
    clear holds (kind, "date") or (kind, "place") pairs to remove. Anything
    not mentioned is kept. Returns a list of (what, old, new) for each change,
    with None for a value that wasn't, or is no longer, recorded, and a
    sentence for each date or place that stops following the source believed
    for it.
    """
    dates, places = dates or {}, places or {}
    with conn:
        person = _require(conn, person_id)
        changes = []
        if name is not None and name != person.name:
            conn.execute("UPDATE person SET name = ? WHERE id = ?",
                         (name, person.id))
            changes.append(("name", person.name, name))

        for kind in EVENT_KINDS:
            row = conn.execute(
                "SELECT id, date, place FROM event"
                " WHERE person_id = ? AND kind = ? ORDER BY id LIMIT 1",
                (person.id, kind)).fetchone()
            event_id, old_date, old_place = row or (None, None, None)
            new_date, new_place = old_date, old_place
            if (kind, "date") in clear:
                new_date = None
            elif kind in dates:
                new_date = str(dates[kind])
            if (kind, "place") in clear:
                new_place = None
            elif kind in places:
                new_place = places[kind]

            if new_date != old_date:
                changes.append((f"{kind} date", old_date, new_date))
            if new_place != old_place:
                changes.append((f"{kind} place", old_place, new_place))
            if (new_date, new_place) == (old_date, old_place):
                continue
            new_sort = parse_date(new_date).sort_key if new_date else None
            if event_id is None:
                conn.execute(
                    "INSERT INTO event (person_id, kind, date, date_sort,"
                    " place) VALUES (?, ?, ?, ?, ?)",
                    (person.id, kind, new_date, new_sort, new_place))
            elif new_date is None and new_place is None:
                for citation in _citations(conn, "event_id", [event_id])[
                        event_id]:
                    changes.append(
                        (f"citation of source {citation.source_id} for the "
                         f"{kind}", str(citation), None))
                conn.execute("DELETE FROM event WHERE id = ?", (event_id,))
            else:
                conn.execute(
                    "UPDATE event SET date = ?, date_sort = ?, place = ?"
                    " WHERE id = ?", (new_date, new_sort, new_place, event_id))
                changes += _drop_disagreeing_belief(
                    conn, "event", event_id, kind)
        return changes


def remove_person(conn, person_id):
    """Remove a person with their events and their links to other people.

    The other people stay. Returns the removed person.
    """
    with conn:
        person = _require(conn, person_id)
        conn.execute("DELETE FROM person WHERE id = ?", (person.id,))
        return person


def get_person(conn, person_id):
    """A person with their events, parents, marriages and children.

    The person's events and marriages come with their citations. Each child comes with both of their recorded parents, so the children can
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
        "SELECT id, husband_id, wife_id, date, place FROM marriage"
        " WHERE husband_id = ? OR wife_id = ?",
        (person_id, person_id)).fetchall()

    wanted = set(parent_ids.values()) | set(child_ids)
    wanted |= {row[2] for row in childrens_parents}
    wanted |= {row[1] for row in marriages} | {row[2] for row in marriages}
    wanted.discard(person_id)
    people = _load(conn, list(wanted))
    people[person_id] = person

    person.parents = {role: people[parent_ids[role]]
                      for role in ROLES if role in parent_ids}
    person.parent_citations = {role: [] for role in person.parents}
    for role, *citation in conn.execute(
            "SELECT parent_citation.role, source.id, source.title,"
            " parent_citation.reference, NULL, NULL, 0, 0,"
            " parent_citation.text FROM parent_citation"
            " JOIN source ON source.id = parent_citation.source_id"
            " WHERE parent_citation.child_id = ? ORDER BY parent_citation.id",
            (person_id,)):
        person.parent_citations[role].append(_citation(*citation))
    person.children = [people[i] for i in child_ids]
    for child_id, role, parent_id in childrens_parents:
        people[child_id].parents[role] = people[parent_id]

    event_citations = _citations(
        conn, "event_id", [event.id for event in person.events])
    for event in person.events:
        event.citations = event_citations[event.id]
    marriage_citations = _citations(
        conn, "marriage_id", [row[0] for row in marriages])
    for marriage_id, husband_id, wife_id, date, place in marriages:
        if husband_id == person_id:
            spouse, role = people[wife_id], "wife"
        else:
            spouse, role = people[husband_id], "husband"
        person.marriages.append(
            Marriage(spouse, role, parse_date(date) if date else None, place,
                     marriage_citations[marriage_id]))
    return person


def _citations(conn, column, ids):
    """{event or marriage id: its citations, in the order they were made}."""
    found = {i: [] for i in ids}
    if not ids:
        return found
    marks = ", ".join("?" * len(ids))
    for owner, *citation in conn.execute(
            f"SELECT citation.{column}, source.id, source.title,"
            f" citation.reference, citation.date, citation.place,"
            f" citation.believed_date, citation.believed_place, citation.text"
            f" FROM citation"
            f" JOIN source ON source.id = citation.source_id"
            f" WHERE citation.{column} IN ({marks}) ORDER BY citation.id",
            ids):
        found[owner].append(_citation(*citation))
    return found


def _citation(source_id, title, reference, date, place, believed_date,
              believed_place, text):
    return Citation(source_id, title, reference,
                    parse_date(date) if date else None, place,
                    bool(believed_date), bool(believed_place), text)


def get_ancestors(conn, person_id):
    """A person with their parents, and their parents' parents, as far back
    as they are recorded, each with their events. Someone descended from by
    more than one line is the same Person each time they appear.
    """
    ancestors = (
        "WITH RECURSIVE ancestor(id) AS ("
        "  SELECT ?"
        "  UNION"
        "  SELECT parent.parent_id FROM parent"
        "  JOIN ancestor ON parent.child_id = ancestor.id)"
        " SELECT id FROM ancestor")
    people = _load(conn, [row[0] for row in conn.execute(ancestors,
                                                          (person_id,))])
    if person_id not in people:
        return None
    for child_id, role, parent_id in conn.execute(
            f"SELECT child_id, role, parent_id FROM parent"
            f" WHERE child_id IN ({ancestors})", (person_id,)):
        people[child_id].parents[role] = people[parent_id]
    return people[person_id]


def get_descendants(conn, person_id):
    """A person with their children, and their children's children, as far
    down as they are recorded, each with their events and marriages and with
    both of their recorded parents. Everyone appears once, as one Person, so
    a child of two descendants is the same Person under each parent.
    Marriages come without their citations, in no set order.
    """
    descendants = (
        "WITH RECURSIVE descendant(id) AS ("
        "  SELECT ?"
        "  UNION"
        "  SELECT parent.child_id FROM parent"
        "  JOIN descendant ON parent.parent_id = descendant.id)"
        " SELECT id FROM descendant")
    parents = conn.execute(
        f"SELECT child_id, role, parent_id FROM parent"
        f" WHERE child_id IN ({descendants}) AND child_id != ?",
        (person_id, person_id)).fetchall()
    marriages = conn.execute(
        f"SELECT husband_id, wife_id, date, place FROM marriage"
        f" WHERE husband_id IN ({descendants})"
        f" OR wife_id IN ({descendants})", (person_id, person_id)).fetchall()
    wanted = {person_id} | {row[0] for row in parents}
    wanted |= {row[2] for row in parents}
    wanted |= {row[0] for row in marriages} | {row[1] for row in marriages}
    people = _load(conn, list(wanted))
    if person_id not in people:
        return None

    for child_id, role, parent_id in parents:
        child, parent = people[child_id], people[parent_id]
        child.parents[role] = parent
        parent.children.append(child)
    for husband_id, wife_id, date, place in marriages:
        husband, wife = people[husband_id], people[wife_id]
        date = parse_date(date) if date else None
        husband.marriages.append(Marriage(wife, "wife", date, place))
        wife.marriages.append(Marriage(husband, "husband", date, place))
    return people[person_id]


def list_people(conn):
    """Everyone, with their events, in the order they were added."""
    people = {row[0]: Person(*row) for row in conn.execute(
        "SELECT id, name FROM person ORDER BY id")}
    _add_events(conn, people)
    return list(people.values())


def list_marriages(conn):
    """Every marriage, as (husband id, wife id, date, place)."""
    return [(husband_id, wife_id, parse_date(date) if date else None, place)
            for husband_id, wife_id, date, place in conn.execute(
                "SELECT husband_id, wife_id, date, place FROM marriage"
                " ORDER BY id")]


@dataclass
class RecordedFact:
    """One fact, with whether any source is cited for it."""

    person: Person  # whose fact it is; for a marriage, the husband
    kind: str  # an event kind, "marriage", "father" or "mother"
    date: Date | None = None
    place: str | None = None
    other: Person | None = None  # the wife, or the father or mother
    sourced: bool = False


def list_facts(conn):
    """Every birth, baptism, death, burial, marriage and parent recorded,
    each once, in no set order."""
    people = {person.id: person for person in list_people(conn)}
    facts = []
    cited = {row[0] for row in conn.execute(
        "SELECT DISTINCT event_id FROM citation WHERE event_id IS NOT NULL")}
    for person in people.values():
        facts += [RecordedFact(person, event.kind, event.date, event.place,
                               sourced=event.id in cited)
                  for event in person.events]

    cited = {row[0] for row in conn.execute(
        "SELECT DISTINCT marriage_id FROM citation"
        " WHERE marriage_id IS NOT NULL")}
    for marriage_id, husband_id, wife_id, date, place in conn.execute(
            "SELECT id, husband_id, wife_id, date, place FROM marriage"
            " ORDER BY id"):
        facts.append(RecordedFact(
            people[husband_id], "marriage", parse_date(date) if date else None,
            place, people[wife_id], marriage_id in cited))

    cited = set(conn.execute(
        "SELECT DISTINCT child_id, role FROM parent_citation"))
    for child_id, role, parent_id in conn.execute(
            "SELECT child_id, role, parent_id FROM parent"):
        facts.append(RecordedFact(people[child_id], role,
                                  other=people[parent_id],
                                  sourced=(child_id, role) in cited))
    return facts


def set_parents(conn, child_id, parents, remove=()):
    """Record a child's parents, given as {"father": id, "mother": id}.

    Either role can be left out, and the roles in remove are taken off.
    Returns {role: previous parent} for each role that already had a
    different parent recorded, which is replaced or removed, and
    (role, previous parent, citation) for each citation that goes with them.
    Nothing is changed if any of it would be impossible.
    """
    with conn:
        child = _require(conn, child_id)
        replaced = {}
        dropped = []
        for role in remove:
            row = conn.execute(
                "SELECT parent_id FROM parent WHERE child_id = ? AND role = ?",
                (child.id, role)).fetchone()
            if row is None:
                raise DatabaseError(f"{child} has no {role} recorded.")
            replaced[role] = _require(conn, row[0])
            dropped += [(role, replaced[role], citation) for citation
                        in _drop_parent_citations(conn, child.id, role)]
            conn.execute(
                "DELETE FROM parent WHERE child_id = ? AND role = ?",
                (child.id, role))

        given = {role: _require(conn, parents[role])
                 for role in ROLES if role in parents}
        if len(given) == 2 and given["father"].id == given["mother"].id:
            raise DatabaseError(
                f"{given['father']} can't be both father and mother.")

        current = dict(conn.execute(
            "SELECT role, parent_id FROM parent WHERE child_id = ?",
            (child_id,)))
        for role, parent in given.items():
            if parent.id == child.id:
                raise DatabaseError(f"{child} can't be their own {role}.")
            previous = current.get(role)
            if previous == parent.id:
                continue
            if previous is not None:
                replaced[role] = _require(conn, previous)
                dropped += [(role, replaced[role], citation) for citation
                            in _drop_parent_citations(conn, child.id, role)]
            conn.execute(
                "INSERT INTO parent (child_id, role, parent_id) VALUES (?, ?, ?)"
                " ON CONFLICT (child_id, role)"
                " DO UPDATE SET parent_id = excluded.parent_id",
                (child_id, role, parent.id))

        # Checked against the result, so that swapping a father and mother
        # entered the wrong way round works in one go. Raising rolls back.
        for role, parent in given.items():
            _check_parent(conn, child, role, parent)
        return replaced, dropped


def _drop_parent_citations(conn, child_id, role):
    """Remove the citations for a child's father or mother, returning them."""
    citations = [Citation(*row) for row in conn.execute(
        "SELECT source.id, source.title, parent_citation.reference"
        " FROM parent_citation"
        " JOIN source ON source.id = parent_citation.source_id"
        " WHERE child_id = ? AND role = ? ORDER BY parent_citation.id",
        (child_id, role))]
    conn.execute("DELETE FROM parent_citation WHERE child_id = ? AND role = ?",
                 (child_id, role))
    return citations


def _check_parent(conn, child, role, parent):
    _check_consistent(conn, parent, role)
    if _is_descendant(conn, parent, child):
        raise DatabaseError(
            f"{parent} is a descendant of {child}, so can't be their {role}.")


def _is_descendant(conn, person, ancestor):
    return conn.execute(
        "WITH RECURSIVE descendant(id) AS ("
        "  SELECT child_id FROM parent WHERE parent_id = ?"
        "  UNION"
        "  SELECT parent.child_id FROM parent"
        "  JOIN descendant ON parent.parent_id = descendant.id)"
        " SELECT 1 FROM descendant WHERE id = ?",
        (ancestor.id, person.id)).fetchone() is not None


def set_marriage(conn, husband_id, wife_id, date=None, place=None, clear=()):
    """Record a marriage, or correct the date and place of one recorded.

    Returns None for a new marriage, otherwise a list of (what, old, new) for
    each detail that changed, with None for a value that wasn't, or is no
    longer, recorded, and a sentence if the marriage's date or place stops
    following the source believed for it. A date or place given as None is
    kept as it is, unless "date" or "place" is in clear.
    """
    with conn:
        husband = _require(conn, husband_id)
        wife = _require(conn, wife_id)
        if husband.id == wife.id:
            raise DatabaseError(f"{husband} can't marry themselves.")
        for older, younger in ((husband, wife), (wife, husband)):
            if _is_descendant(conn, younger, older):
                raise DatabaseError(
                    f"{younger} is a descendant of {older}, so they can't "
                    f"be married.")

        current = conn.execute(
            "SELECT date, place FROM marriage"
            " WHERE husband_id = ? AND wife_id = ?",
            (husband.id, wife.id)).fetchone()
        if current is None and clear:
            raise DatabaseError(
                f"No marriage of {husband} and {wife} is recorded, so there "
                f"is nothing to clear.")
        if current is None:
            conn.execute(
                "INSERT INTO marriage (husband_id, wife_id, date, date_sort,"
                " place) VALUES (?, ?, ?, ?, ?)",
                (husband.id, wife.id, str(date) if date else None,
                 date.sort_key if date else None, place))
            changes = None
        else:
            old_date, old_place = current
            new_date = None if "date" in clear else (
                str(date) if date else old_date)
            new_place = None if "place" in clear else (place or old_place)
            changes = [(what, old, new) for what, old, new in (
                ("date", old_date, new_date), ("place", old_place, new_place))
                if old != new]
            conn.execute(
                "UPDATE marriage SET date = ?, date_sort = ?, place = ?"
                " WHERE husband_id = ? AND wife_id = ?",
                (new_date, parse_date(new_date).sort_key if new_date else None,
                 new_place, husband.id, wife.id))
            marriage_id = conn.execute(
                "SELECT id FROM marriage WHERE husband_id = ? AND wife_id = ?",
                (husband.id, wife.id)).fetchone()[0]
            changes += _drop_disagreeing_belief(
                conn, "marriage", marriage_id, "marriage")

        _check_consistent(conn, husband, "husband")
        _check_consistent(conn, wife, "wife")
        return changes


def remove_marriage(conn, husband_id, wife_id):
    """Remove a marriage and its citations.

    Returns the husband, the wife and the citations removed.
    """
    with conn:
        husband = _require(conn, husband_id)
        wife = _require(conn, wife_id)
        row = conn.execute(
            "SELECT id FROM marriage WHERE husband_id = ? AND wife_id = ?",
            (husband.id, wife.id)).fetchone()
        if row is None:
            raise DatabaseError(
                f"No marriage of {husband} and {wife} is recorded.")
        citations = _citations(conn, "marriage_id", [row[0]])[row[0]]
        conn.execute("DELETE FROM marriage WHERE id = ?", (row[0],))
        return husband, wife, citations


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
    for event_id, person_id, kind, date, place in conn.execute(
            f"SELECT id, person_id, kind, date, place FROM event {where}"
            f" ORDER BY date_sort IS NULL, date_sort, id", params):
        people[person_id].events.append(
            Event(kind, parse_date(date) if date else None, place, event_id))


def add_source(conn, title):
    with conn:
        _check_title_free(conn, title)
        return conn.execute(
            "INSERT INTO source (title) VALUES (?)", (title,)).lastrowid


def update_source(conn, source_id, title):
    """Correct a source's title. Returns the old title, or None if it was
    already called that."""
    with conn:
        source = _require_source(conn, source_id)
        if title == source.title:
            return None
        _check_title_free(conn, title, but=source.id)
        conn.execute("UPDATE source SET title = ? WHERE id = ?",
                     (title, source.id))
        return source.title


def remove_source(conn, source_id):
    """Remove a source and every citation of it. The facts stay."""
    with conn:
        source = _require_source(conn, source_id)
        conn.execute("DELETE FROM source WHERE id = ?", (source.id,))
        return source


def get_source(conn, source_id):
    """A source with the facts that rest on it, or None."""
    row = conn.execute("SELECT id, title FROM source WHERE id = ?",
                       (source_id,)).fetchone()
    if row is None:
        return None
    source = Source(*row)
    details = ("citation.reference, citation.date, citation.place,"
               " citation.believed_date, citation.believed_place,"
               " citation.text, NULL")
    found = conn.execute(
        f"SELECT event.person_id, event.kind, {details}"
        f" FROM citation JOIN event ON event.id = citation.event_id"
        f" WHERE citation.source_id = ?"
        f" UNION ALL"
        f" SELECT spouse.id, 'marriage', {details}"
        f" FROM citation JOIN marriage ON marriage.id = citation.marriage_id"
        f" JOIN person AS spouse"
        f"   ON spouse.id IN (marriage.husband_id, marriage.wife_id)"
        f" WHERE citation.source_id = ?"
        f" UNION ALL"
        f" SELECT child_id, role, reference, NULL, NULL, 0, 0, text,"
        f" parent_id"
        f" FROM parent_citation WHERE source_id = ?",
        (source.id, source.id, source.id)).fetchall()
    people = _load(conn, list({row[0] for row in found}
                              | {row[-1] for row in found if row[-1]}))
    source.citations = [
        (people[person_id], kind,
         _citation(source.id, source.title, *rest[:-1]),
         people[rest[-1]] if rest[-1] else None)
        for person_id, kind, *rest in found]
    return source


def list_sources(conn):
    """Every source, as (source, number of citations), in the order added."""
    return [(Source(source_id, title), count)
            for source_id, title, count in conn.execute(
                "SELECT id, title,"
                " (SELECT count(*) FROM citation WHERE source_id = source.id)"
                " + (SELECT count(*) FROM parent_citation"
                "    WHERE source_id = source.id)"
                " FROM source ORDER BY id")]


@dataclass
class CiteResult:
    source: Source
    fact: str  # the fact described, e.g. "the birth of Ann Hadley (5)"
    added: bool = False  # a new citation, not one already recorded
    changes: list = field(default_factory=list)  # in what the source says
    # (parts newly believed, the source believed for them before or None)
    believed: list = field(default_factory=list)
    fact_changes: list = field(default_factory=list)  # to the fact itself


def cite(conn, person_id, kind, source_id, reference=None, spouse_id=None,
         date=None, place=None, clear=(), believe=(), text=None):
    """Rest one of a person's facts on a source, saying what it says.

    kind is one of FACT_KINDS; for a marriage, spouse_id says which one when
    the person has more than one. date and place are what the source gives
    for the fact, and text the exact wording of its entry; clear holds
    "date", "place" or "text" to forget. Without a
    reference, the fact's one citation of the source is the one meant, if
    there is one.

    believe holds "date", "place" or both: the fact takes what the source
    gives for each, and goes on following it until that part is changed by
    other means. A birth, baptism, death or burial not yet recorded is
    recorded from the source this way.
    """
    with conn:
        source = _require_source(conn, source_id)
        date_text = str(date) if date else None
        create = None
        if kind != "marriage":
            given = {"date": date_text, "place": place}
            create = tuple(given[part] if part in believe else None
                           for part in PARTS)
            if not any(create):
                create = None
        fact = _fact(conn, person_id, kind, spouse_id, create)
        result = CiteResult(source, fact.description)

        rows = conn.execute(
            f"SELECT id, reference, date, place, text, believed_date,"
            f" believed_place FROM citation"
            f" WHERE source_id = ? AND {fact.column} = ? ORDER BY id",
            (source.id, fact.id)).fetchall()
        if reference is not None:
            rows = [row for row in rows if row[1] == reference]
        if len(rows) > 1:
            references = ", ".join(row[1] or "none" for row in rows)
            raise DatabaseError(
                f"Source {source.id} is cited {len(rows)} times for "
                f"{fact.description}; say which with --ref: {references}.")
        if rows:
            citation_id, _, old_date, old_place, old_text, *flags = rows[0]
            was = {part for part, flag in zip(PARTS, flags) if flag}
            new_date = None if "date" in clear else (date_text or old_date)
            new_place = None if "place" in clear else (place or old_place)
            new_text = None if "text" in clear else (text or old_text)
            result.changes = [
                (part, old, new) for part, old, new in (
                    ("date", old_date, new_date),
                    ("place", old_place, new_place),
                    ("text", old_text, new_text)) if old != new]
            conn.execute(
                "UPDATE citation SET date = ?, place = ?, text = ?"
                " WHERE id = ?", (new_date, new_place, new_text, citation_id))
        else:
            if clear:
                raise DatabaseError(
                    f"Source {source.id} isn't cited for {fact.description}, "
                    f"so there is nothing to clear.")
            new_date, new_place, was = date_text, place, set()
            citation_id = conn.execute(
                f"INSERT INTO citation (source_id, {fact.column}, reference,"
                f" date, place, text) VALUES (?, ?, ?, ?, ?, ?)",
                (source.id, fact.id, reference, new_date, new_place,
                 text)).lastrowid
            result.added = True

        gives = {"date": new_date, "place": new_place}
        for part in PARTS:
            if gives[part]:
                continue
            if part in was:
                raise DatabaseError(
                    f"Source {source.id} is the one you believe for the "
                    f"{part} of {fact.description}, so it has to give one.")
            if part in believe:
                raise DatabaseError(
                    f"Source {source.id} doesn't give a {part} for "
                    f"{fact.description}. Say what it gives with --{part}.")

        newly = {}  # part: the source believed for it before, or None
        for part in PARTS:
            if part not in believe or part in was:
                continue
            previous = conn.execute(
                f"SELECT source.id, source.title FROM citation"
                f" JOIN source ON source.id = citation.source_id"
                f" WHERE citation.{fact.column} = ?"
                f" AND citation.believed_{part}", (fact.id,)).fetchone()
            newly[part] = Source(*previous) if previous else None
            conn.execute(f"UPDATE citation SET believed_{part} = 0"
                         f" WHERE {fact.column} = ?", (fact.id,))
            conn.execute(f"UPDATE citation SET believed_{part} = 1"
                         f" WHERE id = ?", (citation_id,))
        previous_sources = [newly[part] for part in newly]
        if len(newly) == 2 and previous_sources[0] == previous_sources[1]:
            result.believed = [(tuple(newly), previous_sources[0])]
        else:
            result.believed = [((part,), before)
                               for part, before in newly.items()]

        if fact.created:
            result.fact_changes = [
                (f"{kind} {part}", None, value)
                for part, value in zip(PARTS, create) if value]
        follows = was | set(believe)
        result.fact_changes += _follow(
            conn, fact, *(gives[part] if part in follows else None
                          for part in PARTS))
        return result


def _follow(conn, fact, date, place):
    """Give a fact the date and place given, keeping those given as None.
    Returns (what, old, new) for each change."""
    old_date, old_place = conn.execute(
        f"SELECT date, place FROM {fact.table} WHERE id = ?",
        (fact.id,)).fetchone()
    new_date, new_place = date or old_date, place or old_place
    if (new_date, new_place) == (old_date, old_place):
        return []
    conn.execute(
        f"UPDATE {fact.table} SET date = ?, date_sort = ?, place = ?"
        f" WHERE id = ?",
        (new_date, parse_date(new_date).sort_key if new_date else None,
         new_place, fact.id))
    return [(f"{fact.kind} {part}", old, new) for part, old, new in (
        ("date", old_date, new_date), ("place", old_place, new_place))
        if old != new]


def _drop_disagreeing_belief(conn, table, fact_id, kind):
    """After a fact is changed by other means, stop its date or place
    following the source believed for it where they no longer agree.
    Returns a sentence for each part that stops."""
    notes = []
    for part in PARTS:
        row = conn.execute(
            f"SELECT citation.id, source.id, source.title, citation.{part},"
            f" fact.{part} FROM citation"
            f" JOIN source ON source.id = citation.source_id"
            f" JOIN {table} AS fact ON fact.id = citation.{table}_id"
            f" WHERE citation.{table}_id = ? AND citation.believed_{part}",
            (fact_id,)).fetchone()
        if row is None or row[3] == row[4]:
            continue
        citation_id, source_id, title, gives, _ = row
        conn.execute(f"UPDATE citation SET believed_{part} = 0 WHERE id = ?",
                     (citation_id,))
        notes.append(f"The {kind} {part} no longer follows source "
                     f"{source_id} ({title}), which gives {gives}.")
    return notes


def uncite(conn, person_id, kind, source_id, reference=None, spouse_id=None):
    """Take a source off one of a person's facts: only the citation with the
    reference given, or with no reference given, every citation of that
    source for the fact. The fact itself is kept as it is. Returns (source,
    the fact described, the number of citations removed, the parts they were
    believed for)."""
    with conn:
        source = _require_source(conn, source_id)
        fact = _fact(conn, person_id, kind, spouse_id)
        where = f"WHERE source_id = ? AND {fact.column} = ?"
        params = [source.id, fact.id]
        if reference is not None:
            where += " AND reference = ?"
            params.append(reference)
        removed, *flags = conn.execute(
            f"SELECT count(*), coalesce(max(believed_date), 0),"
            f" coalesce(max(believed_place), 0) FROM citation {where}",
            params).fetchone()
        if not removed:
            with_reference = (f" with the reference {reference}"
                              if reference is not None else "")
            raise DatabaseError(
                f"Source {source.id} isn't cited{with_reference} for "
                f"{fact.description}.")
        conn.execute(f"DELETE FROM citation {where}", params)
        believed = [part for part, flag in zip(PARTS, flags) if flag]
        return source, fact.description, removed, believed


def cite_parents(conn, child_id, roles, source_id, reference=None,
                 text=None, clear=()):
    """Rest who a person's father, mother or both are on a source.

    roles holds "father", "mother" or both; with both, whichever of them are
    recorded are cited. text is the exact wording of the entry, and "text" in
    clear forgets it. Without a reference, a parent's one citation of the
    source is the one meant, if there is one. Returns the source, the child
    and (role, parent, whether the citation is new, the change to its
    wording as (old, new) or None) for each parent.
    """
    with conn:
        source = _require_source(conn, source_id)
        child, parents = _recorded_parents(conn, child_id, roles)
        cited = []
        for role, parent in parents.items():
            rows = conn.execute(
                "SELECT id, reference, text FROM parent_citation"
                " WHERE source_id = ? AND child_id = ? AND role = ?"
                " ORDER BY id", (source.id, child.id, role)).fetchall()
            if reference is not None:
                rows = [row for row in rows if row[1] == reference]
            if len(rows) > 1 and (text or clear):
                references = ", ".join(row[1] or "none" for row in rows)
                raise DatabaseError(
                    f"Source {source.id} is cited {len(rows)} times for "
                    f"{parent} as {role} of {child}; say which with --ref: "
                    f"{references}.")
            if rows:
                citation_id, _, old_text = rows[0]
                new_text = None if "text" in clear else (text or old_text)
                change = None
                if new_text != old_text:
                    conn.execute(
                        "UPDATE parent_citation SET text = ? WHERE id = ?",
                        (new_text, citation_id))
                    change = (old_text, new_text)
                cited.append((role, parent, False, change))
                continue
            if clear:
                raise DatabaseError(
                    f"Source {source.id} isn't cited for {parent} as {role} "
                    f"of {child}, so there is nothing to clear.")
            conn.execute(
                "INSERT INTO parent_citation (source_id, child_id, role,"
                " parent_id, reference, text) VALUES (?, ?, ?, ?, ?, ?)",
                (source.id, child.id, role, parent.id, reference, text))
            cited.append((role, parent, True, None))
        return source, child, cited


def uncite_parents(conn, child_id, roles, source_id, reference=None):
    """Take a source off who a person's father, mother or both are: only the
    citations with the reference given, or with no reference given, every
    citation of that source. Returns the source, the child and (role,
    parent, number removed) for each parent it was cited for."""
    with conn:
        source = _require_source(conn, source_id)
        child, parents = _recorded_parents(conn, child_id, roles)
        removed = []
        for role, parent in parents.items():
            query = ("DELETE FROM parent_citation WHERE source_id = ?"
                     " AND child_id = ? AND role = ?")
            params = [source.id, child.id, role]
            if reference is not None:
                query += " AND reference = ?"
                params.append(reference)
            count = conn.execute(query, params).rowcount
            if count:
                removed.append((role, parent, count))
        if not removed:
            with_reference = (f" with the reference {reference}"
                              if reference is not None else "")
            who = " or ".join(f"{p} as {r}" for r, p in parents.items())
            raise DatabaseError(
                f"Source {source.id} isn't cited{with_reference} for {who} "
                f"of {child}.")
        return source, child, removed


def _recorded_parents(conn, child_id, roles):
    child = _require(conn, child_id)
    recorded = dict(conn.execute(
        "SELECT role, parent_id FROM parent WHERE child_id = ?", (child.id,)))
    parents = {role: _require(conn, recorded[role])
               for role in ROLES if role in roles and role in recorded}
    if not parents:
        if len(roles) > 1:
            raise DatabaseError(
                f"No father or mother is recorded for {child}. Record them "
                f"first, e.g. kindred parents {child.id} --father NUMBER "
                f"--mother NUMBER.")
        role = next(iter(roles))
        raise DatabaseError(
            f"No {role} is recorded for {child}. Record one first, e.g. "
            f"kindred parents {child.id} --{role} NUMBER.")
    return child, parents


@dataclass
class _Fact:
    table: str  # "event" or "marriage"
    id: int
    kind: str
    description: str
    created: bool = False

    @property
    def column(self):
        return f"{self.table}_id"


def _fact(conn, person_id, kind, spouse_id, create=None):
    """A person's birth, baptism, death, burial or marriage.

    create, as (date, place), records a missing birth, baptism, death or
    burial; without it, a missing fact is refused.
    """
    person = _require(conn, person_id)
    if kind != "marriage":
        description = f"the {kind} of {person}"
        row = conn.execute(
            "SELECT id FROM event WHERE person_id = ? AND kind = ?"
            " ORDER BY id LIMIT 1", (person.id, kind)).fetchone()
        if row:
            return _Fact("event", row[0], kind, description)
        if create is None:
            raise DatabaseError(
                f"No {kind} is recorded for {person}. Record its date or "
                f"place first, e.g. kindred edit {person.id} --{kind}-date "
                f"DATE, or give what a source says with --date or --place "
                f"and believe it with --believe date or --believe place.")
        date, place = create
        event_id = conn.execute(
            "INSERT INTO event (person_id, kind, date, date_sort, place)"
            " VALUES (?, ?, ?, ?, ?)",
            (person.id, kind, date,
             parse_date(date).sort_key if date else None, place)).lastrowid
        return _Fact("event", event_id, kind, description, created=True)

    rows = conn.execute(
        "SELECT id, husband_id, wife_id FROM marriage"
        " WHERE husband_id = ? OR wife_id = ? ORDER BY id",
        (person.id, person.id)).fetchall()
    if spouse_id is not None:
        spouse = _require(conn, spouse_id)
        rows = [row for row in rows if spouse.id in row[1:]]
        if not rows:
            raise DatabaseError(
                f"No marriage of {person} and {spouse} is recorded.")
    elif not rows:
        raise DatabaseError(f"No marriage is recorded for {person}.")
    elif len(rows) > 1:
        spouses = ", ".join(
            str(_require(conn, wife if husband == person.id else husband))
            for _, husband, wife in rows)
        raise DatabaseError(
            f"{person} has {len(rows)} marriages recorded; say which with "
            f"--spouse NUMBER: {spouses}.")
    marriage_id, husband_id, wife_id = rows[0]
    return _Fact("marriage", marriage_id, "marriage",
                 f"the marriage of {_require(conn, husband_id)} and "
                 f"{_require(conn, wife_id)}")


def _check_title_free(conn, title, but=None):
    for source_id, existing in conn.execute("SELECT id, title FROM source"):
        if source_id != but and fold(existing) == fold(title):
            raise DatabaseError(
                f"Source {source_id} is already called \"{existing}\"; "
                f"cite it by its number.")


def _require_source(conn, source_id):
    row = conn.execute("SELECT id, title FROM source WHERE id = ?",
                       (source_id,)).fetchone()
    if row is None:
        raise DatabaseError(f"There is no source {source_id}.")
    return Source(*row)
