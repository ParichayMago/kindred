"""The kindred command."""

import argparse
import os
import sys
from pathlib import Path

from kindred import db
from kindred.dates import DateError, EXAMPLES, parse_date

DB_ENV = "KINDRED_DB"

_EVENT_LABELS = {"birth": "Born", "death": "Died"}


class UsageError(Exception):
    pass


def main(argv=None, out=sys.stdout, err=sys.stderr):
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        args.run(args, out)
    except (UsageError, db.DatabaseError) as e:
        print(f"kindred: {e}", file=err)
        return 1
    return 0


def _parser():
    # --db is accepted before or after the command name.
    db_option = argparse.ArgumentParser(add_help=False)
    db_option.add_argument(
        "--db", metavar="PATH", default=argparse.SUPPRESS,
        help=f"the database file (or set {DB_ENV})")

    parser = argparse.ArgumentParser(
        prog="kindred", parents=[db_option],
        description="A research database for family history.")
    commands = parser.add_subparsers(
        title="commands", metavar="COMMAND", required=True)

    init = commands.add_parser(
        "init", parents=[db_option], help="start a new database",
        description="Create a new, empty database at the --db path.")
    init.set_defaults(run=_init)

    add = commands.add_parser(
        "add", parents=[db_option], help="add a person",
        description="Add a person, with their birth and death if known.",
        epilog=f"Dates can be written like {EXAMPLES}.")
    add.add_argument("name", help="the person's name, e.g. \"Mary Ann Hale\"")
    for kind in ("birth", "death"):
        add.add_argument(f"--{kind}-date", metavar="DATE",
                         help=f"date of {kind}")
        add.add_argument(f"--{kind}-place", metavar="PLACE",
                         help=f"place of {kind}")
    add.set_defaults(run=_add)

    show = commands.add_parser(
        "show", parents=[db_option], help="show a person's page",
        description="Show a person's page.")
    show.add_argument("id", type=int, help="the person's number")
    show.set_defaults(run=_show)

    people = commands.add_parser(
        "list", parents=[db_option], help="list everyone, with their numbers",
        description="List everyone in the database, with their numbers.")
    people.set_defaults(run=_list)

    return parser


def _db_path(args):
    value = getattr(args, "db", None) or os.environ.get(DB_ENV)
    if not value:
        raise UsageError(
            f"Tell me which database to use with --db PATH, "
            f"or set {DB_ENV}.")
    return Path(value).expanduser()


def _init(args, out):
    path = _db_path(args)
    db.create(path).close()
    print(f"Created a new database at {path}", file=out)


def _add(args, out):
    name = " ".join(args.name.split())
    if not name:
        raise UsageError("The name is empty.")

    events = []
    for kind in ("birth", "death"):
        date_text = getattr(args, f"{kind}_date")
        place = getattr(args, f"{kind}_place")
        place = " ".join(place.split()) if place else None
        date = None
        if date_text is not None:
            try:
                date = parse_date(date_text)
            except DateError as e:
                raise UsageError(f"{kind.capitalize()} date: {e}") from None
        if date or place:
            events.append(db.Event(kind, date, place))

    conn = db.open_existing(_db_path(args))
    with conn:
        person_id = db.add_person(conn, name, events)
        person = db.get_person(conn, person_id)
    conn.close()
    print(f"Added person {person_id}.\n", file=out)
    _print_page(person, out)


def _show(args, out):
    conn = db.open_existing(_db_path(args))
    person = db.get_person(conn, args.id)
    conn.close()
    if person is None:
        raise UsageError(f"There is no person {args.id}.")
    _print_page(person, out)


def _list(args, out):
    conn = db.open_existing(_db_path(args))
    people = db.list_people(conn)
    conn.close()
    if not people:
        print("No one has been added yet.", file=out)
    width = len(str(max((p.id for p in people), default=0)))
    for person in people:
        print(f"{person.id:>{width}}  {person.name}", file=out)


def _print_page(person, out):
    print(person.name, file=out)
    print(f"Person {person.id}", file=out)
    print(file=out)

    rows = []
    for kind, label in _EVENT_LABELS.items():
        event = person.event(kind)
        if event:
            rows.append((label, str(event.date) if event.date else "",
                         event.place or ""))
    if not rows:
        print("  No birth or death recorded.", file=out)
        return

    label_width = max(len(label) for label, _, _ in rows)
    date_width = max(len(date) for _, date, _ in rows)
    for label, date, place in rows:
        line = f"  {label:<{label_width}}  {date:<{date_width}}  {place}"
        print(line.rstrip(), file=out)
