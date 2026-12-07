"""The kindred command."""

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from kindred import db
from kindred.dates import DateError, EXAMPLES, parse_date
from kindred.names import surname

DB_ENV = "KINDRED_DB"

_EVENT_LABELS = {"birth": "Born", "baptism": "Baptised", "death": "Died",
                 "burial": "Buried"}

# When there is no birth or death date, the baptism or burial stands in for
# it in lists and sorting, marked so it isn't taken for the real thing.
_STAND_INS = {"birth": ("baptism", "bap"), "death": ("burial", "bur")}


class UsageError(Exception):
    pass


def main(argv=None, out=sys.stdout, err=sys.stderr, inp=sys.stdin):
    parser = _parser()
    args = parser.parse_args(argv)
    args.input = inp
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
        description="Add a person, with their birth, baptism, death and "
                    "burial if known.",
        epilog=f"Dates can be written like {EXAMPLES}.")
    add.add_argument("name", help="the person's name, e.g. \"Mary Ann Hale\"")
    for kind in db.EVENT_KINDS:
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

    edit = commands.add_parser(
        "edit", parents=[db_option],
        help="correct a person's name, dates or places",
        description="Correct a person's name, or the date or place of their "
                    "birth, baptism, death or burial. Anything you don't "
                    "give is kept.",
        epilog=f"Dates can be written like {EXAMPLES}. "
               f"Example: kindred edit 9 --birth-date \"3 Mar 1871\" "
               f"--clear death-place")
    edit.add_argument("id", type=int, help="the person's number")
    edit.add_argument("--name", help="the corrected name")
    for kind in db.EVENT_KINDS:
        edit.add_argument(f"--{kind}-date", metavar="DATE",
                          help=f"date of {kind}")
        edit.add_argument(f"--{kind}-place", metavar="PLACE",
                          help=f"place of {kind}")
    edit.add_argument(
        "--clear", action="append", default=[], metavar="WHAT",
        choices=[f"{kind}-{part}" for kind in db.EVENT_KINDS
                 for part in ("date", "place")],
        help="remove a date or place that shouldn't be there, such as "
             "birth-date, baptism-place, death-date or burial-place (can be "
             "given more than once)")
    edit.set_defaults(run=_edit)

    remove = commands.add_parser(
        "remove", parents=[db_option], help="remove a person",
        description="Remove a person, with their birth, baptism, death and "
                    "burial and their links to parents, children and spouses. The people they "
                    "are linked to stay. Their page is shown and you are "
                    "asked to confirm first. Their number is not reused.")
    remove.add_argument("id", type=int, help="the person's number")
    remove.add_argument("--yes", action="store_true",
                        help="don't ask to confirm")
    remove.set_defaults(run=_remove)

    parents = commands.add_parser(
        "parents", parents=[db_option], help="say who a person's parents are",
        description="Record a person's father, mother or both. Giving a "
                    "different father or mother later replaces the one "
                    "recorded.",
        epilog="Examples: kindred parents 14 --father 24 --mother 25; "
               "kindred parents 9 --remove-father")
    parents.add_argument("id", type=int, help="the child's number")
    parents.add_argument("--father", type=int, metavar="NUMBER",
                         help="the father's number")
    parents.add_argument("--mother", type=int, metavar="NUMBER",
                         help="the mother's number")
    for role in db.ROLES:
        parents.add_argument(f"--remove-{role}", action="store_true",
                             help=f"take off the {role} recorded")
    parents.set_defaults(run=_parents)

    marriage = commands.add_parser(
        "marriage", parents=[db_option], help="record a marriage",
        description="Record a marriage, with its date and place if known. "
                    "Running it again for the same couple changes the date "
                    "or place given.",
        epilog="Examples: kindred marriage --husband 24 --wife 25 "
               "--date \"25 Dec 1863\" --place Sedgley; "
               "kindred marriage --husband 38 --wife 36 --remove")
    marriage.add_argument("--husband", type=int, metavar="NUMBER",
                          required=True, help="the husband's number")
    marriage.add_argument("--wife", type=int, metavar="NUMBER",
                          required=True, help="the wife's number")
    marriage.add_argument("--date", metavar="DATE",
                          help="date of the marriage")
    marriage.add_argument("--place", metavar="PLACE",
                          help="place of the marriage")
    marriage.add_argument(
        "--clear", action="append", default=[], choices=["date", "place"],
        metavar="WHAT", help="remove the date or place recorded")
    marriage.add_argument("--remove", action="store_true",
                          help="remove the marriage itself")
    marriage.set_defaults(run=_marriage)

    people = commands.add_parser(
        "list", parents=[db_option], help="list everyone, with their numbers",
        description="List everyone in the database, with their numbers and "
                    "the years they were born and died, by surname and then "
                    "oldest first.")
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
    for kind in db.EVENT_KINDS:
        date = _date_option(getattr(args, f"{kind}_date"),
                            f"{kind.capitalize()} date")
        place = _place_option(getattr(args, f"{kind}_place"))
        if date or place:
            events.append(db.Event(kind, date, place))

    conn = db.open_existing(_db_path(args))
    with conn:
        person_id = db.add_person(conn, name, events)
        person = db.get_person(conn, person_id)
    conn.close()
    print(f"Added person {person_id}.\n", file=out)
    _print_page(person, out)


def _date_option(text, what):
    if text is None:
        return None
    try:
        return parse_date(text)
    except DateError as e:
        raise UsageError(f"{what}: {e}") from None


def _place_option(text):
    if text is None:
        return None
    return " ".join(text.split()) or None


def _show(args, out):
    conn = db.open_existing(_db_path(args))
    person = db.get_person(conn, args.id)
    conn.close()
    if person is None:
        raise UsageError(f"There is no person {args.id}.")
    _print_page(person, out)


def _edit(args, out):
    name = None
    if args.name is not None:
        name = " ".join(args.name.split())
        if not name:
            raise UsageError("The name is empty.")
    dates, places = {}, {}
    for kind in db.EVENT_KINDS:
        for part, values, read in (
                ("date", dates, lambda text, k=kind: _date_option(
                    text, f"{k.capitalize()} date")),
                ("place", places, _place_option)):
            text = getattr(args, f"{kind}_{part}")
            if text is None:
                continue
            if f"{kind}-{part}" in args.clear:
                raise UsageError(f"--{kind}-{part} and --clear {kind}-{part} "
                                 f"can't go together.")
            if not text.strip():
                raise UsageError(f"The {kind} {part} is empty. To remove it, "
                                 f"use --clear {kind}-{part}.")
            values[kind] = read(text)
    clear = {tuple(what.split("-")) for what in args.clear}
    if name is None and not dates and not places and not clear:
        raise UsageError("Give what to change: --name, a date or place such "
                         "as --birth-date or --burial-place, or --clear.")

    conn = db.open_existing(_db_path(args))
    changes = db.update_person(conn, args.id, name, dates, places, clear)
    person = db.get_person(conn, args.id)
    conn.close()
    if not changes:
        print(f"Nothing changed: {person} was already recorded like this.",
              file=out)
    for what, old, new in changes:
        print(_change(what, old, new), file=out)
    print(file=out)
    _print_page(person, out)


def _remove(args, out):
    conn = db.open_existing(_db_path(args))
    try:
        person = db.get_person(conn, args.id)
        if person is None:
            raise UsageError(f"There is no person {args.id}.")
        _print_page(person, out)
        print(file=out)
        if person.parents or person.children or person.marriages:
            print("The people above stay; only their links to "
                  f"{person.name} are removed.", file=out)
        if not args.yes:
            out.write(f"Remove {person}? [y/N] ")
            out.flush()
            answer = args.input.readline()
            if not answer.endswith("\n"):
                print(file=out)
            if answer.strip().lower() not in ("y", "yes"):
                print("Nothing removed.", file=out)
                return
        db.remove_person(conn, person.id)
    finally:
        conn.close()
    print(f"Removed {person}.", file=out)


def _parents(args, out):
    given = {role: getattr(args, role) for role in db.ROLES
             if getattr(args, role) is not None}
    remove = [role for role in db.ROLES if getattr(args, f"remove_{role}")]
    for role in remove:
        if role in given:
            raise UsageError(f"--{role} and --remove-{role} can't go "
                             f"together.")
    if not given and not remove:
        raise UsageError("Give --father NUMBER, --mother NUMBER or both, or "
                         "--remove-father or --remove-mother.")
    conn = db.open_existing(_db_path(args))
    replaced = db.set_parents(conn, args.id, given, remove)
    person = db.get_person(conn, args.id)
    conn.close()
    for role, previous in replaced.items():
        if role in remove:
            print(f"Removed {role} {previous}.", file=out)
        else:
            print(f"Replaced {role} {previous} with {person.parents[role]}.",
                  file=out)
    if replaced:
        print(file=out)
    _print_page(person, out)


def _marriage(args, out):
    if args.remove and (args.date or args.place or args.clear):
        raise UsageError("--remove can't go with --date, --place or --clear.")
    for what in args.clear:
        if getattr(args, what) is not None:
            raise UsageError(f"--{what} and --clear {what} can't go together.")
    for what in ("date", "place"):
        text = getattr(args, what)
        if text is not None and not text.strip():
            raise UsageError(f"The {what} is empty. To remove it, use "
                             f"--clear {what}.")
    date = _date_option(args.date, "Marriage date")
    place = _place_option(args.place)
    conn = db.open_existing(_db_path(args))
    if args.remove:
        husband, wife = db.remove_marriage(conn, args.husband, args.wife)
        husband = db.get_person(conn, husband.id)
        conn.close()
        print(f"Removed the marriage of {husband} and {wife}.\n", file=out)
        _print_page(husband, out)
        return

    changes = db.set_marriage(conn, args.husband, args.wife, date, place,
                              set(args.clear))
    husband = db.get_person(conn, args.husband)
    conn.close()
    wife = next(m.spouse for m in husband.marriages
                if m.spouse.id == args.wife)
    of = f" of the marriage of {husband} and {wife}"
    if changes is None:
        print(f"Recorded the marriage of {husband} and {wife}.", file=out)
    elif not changes:
        print(f"Nothing changed: the marriage of {husband} and {wife} was "
              f"already recorded like this.", file=out)
    for what, old, new in changes or ():
        print(_change(what + of, old, new), file=out)
    print(file=out)
    _print_page(husband, out)


def _change(what, old, new):
    if old is None:
        return f"Added the {what}: {new}."
    if new is None:
        return f"Removed the {what}: {old}."
    return f"Changed the {what} from {old} to {new}."


def _list(args, out):
    conn = db.open_existing(_db_path(args))
    people = db.list_people(conn)
    conn.close()
    if not people:
        print("No one has been added yet.", file=out)
        return

    rows = [(str(p.id), p.name, _year(p, "birth"), _year(p, "death"))
            for p in sorted(people, key=_family_order)]
    header = ("", "Name", "Born", "Died")
    widths = [max(len(row[i]) for row in [header] + rows) for i in range(3)]
    for number, name, born, died in [header] + rows:
        line = (f"{number:>{widths[0]}}  {name:<{widths[1]}}  "
                f"{born:<{widths[2]}}  {died}")
        print(line.rstrip(), file=out)


def _family_order(person):
    """By surname, then oldest first; one-word names and unknown births last."""
    family = surname(person.name)
    return (family == "", family.casefold()) + _oldest_first(person)


def _oldest_first(person):
    """By birth, or baptism if there's no birth date; unknown last."""
    date, _ = _dated(person, "birth")
    birth_key = date.sort_key if date else None
    return (birth_key is None, birth_key or 0, person.name.casefold(),
            person.id)


def _dated(person, kind):
    """The date of a birth or death, or of the baptism or burial standing in
    for it, with the mark for a stand-in ("bap" or "bur") or None."""
    event = person.event(kind)
    if event and event.date:
        return event.date, None
    stand_in, mark = _STAND_INS[kind]
    event = person.event(stand_in)
    if event and event.date:
        return event.date, mark
    return None, None


def _year(person, kind):
    date, mark = _dated(person, kind)
    if date is None:
        return ""
    return f"{mark} {date.year_text}" if mark else date.year_text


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
    if rows:
        _print_table(rows, out)
    else:
        print("  No birth, baptism, death or burial recorded.", file=out)

    if person.parents:
        print("\nParents", file=out)
        _print_table([(role.capitalize(), str(p.id), p.name, _lifespan(p))
                      for role, p in person.parents.items()],
                     out, right_aligned={1})
    _print_families(person, out)


_OTHER_ROLE = {"father": "mother", "mother": "father"}


@dataclass
class _Family:
    """One spouse or other parent, and the children the person had by them."""

    partner: db.Person | None
    partner_role: str
    marriage: db.Marriage | None = None
    children: list = field(default_factory=list)

    @property
    def order(self):
        """Marriages by date, then other parents by eldest child, then
        children whose other parent isn't recorded."""
        if self.marriage:
            date = self.marriage.date
            return (0, date is None, date.sort_key if date else 0,
                    self.partner.id)
        if self.partner:
            return (1, min(map(_oldest_first, self.children)))
        return (2,)


def _print_families(person, out):
    families = {}
    for marriage in person.marriages:
        families[marriage.spouse.id] = _Family(
            marriage.spouse, marriage.spouse_role, marriage)
    for child in person.children:
        role = next(r for r, p in child.parents.items() if p.id == person.id)
        other_role = _OTHER_ROLE[role]
        other = child.parents.get(other_role)
        key = other.id if other else None
        if key not in families:
            families[key] = _Family(other, other_role)
        families[key].children.append(child)

    for family in sorted(families.values(), key=lambda f: f.order):
        print(file=out)
        if family.partner:
            partner = family.partner
            print(f"{family.partner_role.capitalize()}  {partner.id}  "
                  f"{partner.name}  {_lifespan(partner)}".rstrip(), file=out)
        else:
            print(f"{family.partner_role.capitalize()} not recorded", file=out)

        if family.marriage:
            details = [str(family.marriage.date or ""),
                       family.marriage.place or ""]
            print(("  Married  " + "  ".join(d for d in details if d))
                  .rstrip(), file=out)
        elif family.partner:
            print("  No marriage recorded", file=out)

        if family.children:
            print("  Children", file=out)
            _print_table([(str(c.id), c.name, _lifespan(c))
                          for c in sorted(family.children, key=_oldest_first)],
                         out, right_aligned={0}, indent="    ")


def _lifespan(person):
    born, died = _year(person, "birth"), _year(person, "death")
    if born and died:
        return f"{born}–{died}"
    if born:
        return born if _dated(person, "birth")[1] else f"b. {born}"
    if died:
        return died if _dated(person, "death")[1] else f"d. {died}"
    return ""


def _print_table(rows, out, right_aligned=(), indent="  "):
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    for row in rows:
        cells = [cell.rjust(width) if i in right_aligned else cell.ljust(width)
                 for i, (cell, width) in enumerate(zip(row, widths))]
        print((indent + "  ".join(cells)).rstrip(), file=out)
