"""The kindred command."""

import argparse
import os
import sys
from dataclasses import dataclass, field
import datetime
from pathlib import Path

from kindred import db, pdf
from kindred.dates import DateError, EXAMPLES, MONTH_NAMES, parse_date
from kindred.names import surname
from kindred.search import fold, matches, query_words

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
        description="Show a person's page, by their number or by their "
                    "name. If more than one person's name matches, they are "
                    "listed so you can choose by number.",
        epilog="Examples: kindred show 14; kindred show harold hadley")
    show.add_argument("who", nargs="+", metavar="NUMBER or NAME",
                      help="the person's number, or all or part of their name")
    show.set_defaults(run=_show)

    ancestors = commands.add_parser(
        "ancestors", parents=[db_option],
        help="show a chart of a person's ancestors",
        description="Show a chart of a person's parents, grandparents and "
                    "so on, as far back as they are recorded, with the "
                    "years each was born and died. Fathers are above and "
                    "mothers below. Where one parent is recorded and the "
                    "other isn't, the gap is marked. Choose the person by "
                    "number or name, as with show.",
        epilog="Examples: kindred ancestors 1; "
               "kindred ancestors helen hadley; "
               "kindred ancestors 1 --generations 4 --pdf helen.pdf")
    ancestors.add_argument(
        "who", nargs="+", metavar="NUMBER or NAME",
        help="the person's number, or all or part of their name")
    _add_generations_option(ancestors, "back to their great-grandparents")
    _add_pdf_option(ancestors)
    ancestors.set_defaults(run=_ancestors)

    descendants = commands.add_parser(
        "descendants", parents=[db_option],
        help="set out everyone descended from a person",
        description="Set out a person's children, grandchildren and so on, "
                    "as far down as they are recorded, numbered by "
                    "generation, with the years each was born and died. "
                    "Under each person come their husbands or wives, with "
                    "the year they married, and under each the children "
                    "they had together. A family descended by two lines is "
                    "set out the first time and pointed to the second. "
                    "Choose the person by number or name, as with show.",
        epilog="Examples: kindred descendants 35; "
               "kindred descendants william hadley; "
               "kindred descendants 35 --generations 4 --pdf william.pdf")
    descendants.add_argument(
        "who", nargs="+", metavar="NUMBER or NAME",
        help="the person's number, or all or part of their name")
    _add_generations_option(descendants,
                            "down to their great-grandchildren")
    _add_pdf_option(descendants)
    descendants.set_defaults(run=_descendants)

    family = commands.add_parser(
        "family", parents=[db_option], help="show a family sheet for a couple",
        description="Show a family sheet for a couple: each of them in "
                    "full, with their birth, baptism, death, burial and "
                    "parents; their marriage; and each of their children, "
                    "with their birth, death and marriages. The sources "
                    "each line rests on are numbered and listed at the "
                    "foot. Choose one of the couple by number or name, as "
                    "with show, and the other with --spouse if there is "
                    "more than one.",
        epilog="Examples: kindred family 24; kindred family 24 --spouse 25; "
               "kindred family 24 --spouse 25 --pdf hadley-round.pdf")
    family.add_argument(
        "who", nargs="+", metavar="NUMBER or NAME",
        help="one of the couple's number, or all or part of their name")
    family.add_argument(
        "--spouse", type=int, metavar="NUMBER",
        help="the other of the couple: a husband or wife, or the other "
             "parent of children; needed when there is more than one")
    _add_pdf_option(family)
    family.set_defaults(run=_family)

    find = commands.add_parser(
        "find", parents=[db_option], help="find people by name or place",
        description="Find people whose name matches, or with --place, "
                    "everyone with anything recorded at a matching place. "
                    "Capitals, accents and apostrophes don't matter, and "
                    "every word given has to match: \"sean\" finds Seán, "
                    "\"william hadley\" finds William Henry Hadley.",
        epilog="Examples: kindred find hadley; "
               "kindred find --place castlehaven")
    find.add_argument("words", nargs="+", metavar="TEXT",
                      help="all or part of a name, or of a place")
    find.add_argument("--place", action="store_true",
                      help="search places instead of names")
    find.set_defaults(run=_find)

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

    _add_source_parsers(commands, db_option)

    cite = commands.add_parser(
        "cite", parents=[db_option],
        help="say which source a birth, baptism, marriage, death or burial "
             "rests on",
        description="Rest one of a person's facts on a source, with the "
                    "exact reference within it and the date and place the "
                    "source gives for it. A fact can rest on several "
                    "sources, and one source on many facts. With --believe "
                    "date or --believe place, the fact takes the date or "
                    "place this source gives, so the date can come from one "
                    "source and the place from another. "
                    "Running it again for a source already cited for the "
                    "fact changes the date or place given.",
        epilog=f"Dates can be written like {EXAMPLES}. Examples: kindred "
               f"cite 24 parents --source 3 --ref \"entry 312\"; kindred "
               f"cite 14 birth --source 1 --ref \"HO 107/2029 folio 112 page "
               f"14\" --date \"about 1842\" --place Sedgley; kindred cite 14 "
               f"birth --source 4 --believe date; kindred cite 24 marriage "
               f"--spouse 25 --source 3 --ref \"entry 41\"; kindred cite 14 "
               f"birth --source 1 --remove")
    cite.add_argument("id", type=int, help="the person's number")
    cite.add_argument("fact", choices=db.FACT_KINDS + tuple(_PARENT_FACTS),
                      metavar="FACT",
                      help="birth, baptism, marriage, death or burial; or "
                           "father, mother or parents (both) for who the "
                           "person's parents are")
    cite.add_argument("--source", type=int, metavar="NUMBER", required=True,
                      help="the source's number (see kindred source list)")
    cite.add_argument("--ref", metavar="TEXT",
                      help="where in the source, e.g. a piece, folio and "
                           "page, or an entry number")
    cite.add_argument("--date", metavar="DATE",
                      help="the date the source gives for the fact")
    cite.add_argument("--place", metavar="PLACE",
                      help="the place the source gives for the fact")
    cite.add_argument("--text", metavar="WORDING",
                      help="the exact wording of the entry, e.g. \"William "
                           "son of William and Hannah Hadley, nailer\"")
    cite.add_argument(
        "--clear", action="append", default=[],
        choices=["date", "place", "text"], metavar="WHAT",
        help="forget the date, place or wording recorded from the source")
    cite.add_argument(
        "--believe", action="append", default=[], nargs="?", const=None,
        choices=db.PARTS, metavar="WHAT",
        help="believe this source for the fact's date or place: the fact "
             "takes what the source gives, and is shown that way everywhere "
             "(give it twice to believe both)")
    cite.add_argument("--spouse", type=int, metavar="NUMBER",
                      help="for a marriage, the spouse's number; needed when "
                           "the person has more than one marriage")
    cite.add_argument("--remove", action="store_true",
                      help="take the source off the fact: only the citation "
                           "with the --ref given, or every citation of the "
                           "source for the fact")
    cite.set_defaults(run=_cite)

    people = commands.add_parser(
        "list", parents=[db_option], help="list everyone, with their numbers",
        description="List everyone in the database, with their numbers and "
                    "the years they were born and died, by surname and then "
                    "oldest first.")
    people.set_defaults(run=_list)

    unsourced = commands.add_parser(
        "unsourced", parents=[db_option],
        help="list the facts that have no source",
        description="List every birth, baptism, marriage, death, burial, "
                    "father and mother recorded with no source cited for "
                    "it, by surname and then oldest first, and count them.",
        epilog="Examples: kindred unsourced; kindred unsourced --person 24; "
               "kindred unsourced --surname hadley")
    narrow = unsourced.add_mutually_exclusive_group()
    narrow.add_argument("--person", type=int, metavar="NUMBER",
                        help="only this person's facts")
    narrow.add_argument("--surname", metavar="NAME",
                        help="only the facts of people with this surname; "
                             "capitals, accents and apostrophes don't matter")
    unsourced.set_defaults(run=_unsourced)

    return parser


def _add_generations_option(parser, four):
    parser.add_argument(
        "--generations", type=int, metavar="N",
        help=f"show only N generations, counting the person as the first, "
             f"so 4 goes {four}; anyone whose line carries on past the last "
             f"is marked")


def _generations(args):
    """The number of generations asked for, or None for all."""
    if args.generations is not None and args.generations < 2:
        raise UsageError("Give at least 2 generations: the person and their "
                         "parents or children.")
    return args.generations


def _titled(title, generations):
    return f"{title}, {generations} generations" if generations else title


def _add_pdf_option(parser):
    parser.add_argument(
        "--pdf", metavar="FILE",
        help="save it as a PDF on A4 instead, with a title, the date it was "
             "made and page numbers, ready to print; a PDF already there is "
             "replaced, but no other file")


def _add_source_parsers(commands, db_option):
    source = commands.add_parser(
        "source", parents=[db_option],
        help="add, list, show, correct or remove sources",
        description="Keep the sources facts are taken from, such as a census "
                    "or a parish register. Each has a number, used to cite "
                    "it with kindred cite.")
    actions = source.add_subparsers(
        title="actions", metavar="ACTION", required=True)

    add = actions.add_parser(
        "add", parents=[db_option], help="add a source",
        description="Add a source, by its title.",
        epilog="Example: kindred source add \"1851 census of Sedgley\"")
    add.add_argument("title", help="the source's title")
    add.set_defaults(run=_source_add)

    listing = actions.add_parser(
        "list", parents=[db_option], help="list sources, with their numbers",
        description="List every source by title, with its number and how "
                    "many facts are cited from it.")
    listing.set_defaults(run=_source_list)

    show = actions.add_parser(
        "show", parents=[db_option],
        help="show a source and the facts that rest on it",
        description="Show a source, with every fact cited from it.")
    show.add_argument("id", type=int, help="the source's number")
    show.set_defaults(run=_source_show)

    edit = actions.add_parser(
        "edit", parents=[db_option], help="correct a source's title",
        description="Correct a source's title. Its citations stay.")
    edit.add_argument("id", type=int, help="the source's number")
    edit.add_argument("--title", required=True, help="the corrected title")
    edit.set_defaults(run=_source_edit)

    remove = actions.add_parser(
        "remove", parents=[db_option], help="remove a source",
        description="Remove a source and every citation of it; the facts "
                    "themselves stay. The source is shown and you are asked "
                    "to confirm first. Its number is not reused.")
    remove.add_argument("id", type=int, help="the source's number")
    remove.add_argument("--yes", action="store_true",
                        help="don't ask to confirm")
    remove.set_defaults(run=_source_remove)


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
    try:
        person_id = _chosen_person(conn, args.who, "show", out)
        if person_id is None:
            return
        person = db.get_person(conn, person_id)
    finally:
        conn.close()
    _print_page(person, out)


def _chosen_person(conn, who, command, out):
    """The number of the person given by number or by name, or None when
    several names match, once they have been listed to choose from."""
    text = " ".join(who)
    if text.strip().isdigit():
        if db.get_person(conn, int(text)) is None:
            raise UsageError(f"There is no person {int(text)}.")
        return int(text)
    found = _people_named(conn, text)
    if not found:
        raise UsageError(f'No one\'s name matches "{text}".')
    exact = [p for p in found if query_words(p.name) == _words(text)]
    if len(exact) == 1:
        found = exact
    if len(found) > 1:
        print(f'{len(found)} people match "{text}". Choose one by '
              f'number, e.g. kindred {command} {found[0].id}\n', file=out)
        _print_people(found, out)
        return None
    return found[0].id


def _ancestors(args, out):
    generations = _generations(args)
    conn = db.open_existing(_db_path(args))
    try:
        person_id = _chosen_person(conn, args.who, "ancestors", out)
        if person_id is None:
            return
        person = db.get_ancestors(conn, person_id)
    finally:
        conn.close()
    if not person.parents:
        _nothing_to_show(f"No parents are recorded for {person}", args, out)
        return
    lines, _ = _chart(person, {}, generations)
    _show_chart(_titled(f"Ancestors of {person}", generations), lines, args,
                out)


def _nothing_to_show(reason, args, out):
    if args.pdf is not None:
        raise UsageError(f"{reason}, so there is nothing to save.")
    print(f"{reason}.", file=out)


def _show_chart(title, lines, args, out, outline=False):
    """Print the lines of a chart, or save them in a PDF with the title. With
    outline, a page of the PDF starting part way through a family repeats the
    lines above it that it is indented beneath."""
    if args.pdf is None:
        for line in lines:
            print(line, file=out)
        return
    path = Path(args.pdf).expanduser()
    made = _today()
    made = f"Made {made.day} {MONTH_NAMES[made.month - 1]} {made.year}"
    try:
        count = pdf.write(path, title, made, lines, outline)
    except (pdf.PdfError, OSError) as e:
        raise UsageError(str(e)) from None
    pages = "1 page" if count == 1 else f"{count} pages"
    what = title[0].lower() + title[1:]
    if what.endswith(" generations"):
        what += ","
    print(f"Saved the {what} to {path} ({pages}).", file=out)


def _today():
    return datetime.date.today()


def _chart(person, shown, generations=None):
    """The lines of a chart of a person and their ancestors, with the father's
    side above them and the mother's below, and which line is the person's.
    With generations, it stops after that many, counting the person as the
    first, and marks those whose parents are left out.

    Someone already in the chart by another line is shown again, but their
    ancestors aren't repeated. shown has, for each person whose ancestors are
    in the chart, how many generations were shown from them.
    """
    label = _named(person)
    if not person.parents:
        return [label], 0
    depth = generations or float("inf")
    if shown.get(person.id, 0) >= depth:
        return [f"{label}  (ancestors shown above)"], 0
    if generations == 1:
        roles = [role for role in db.ROLES if role in person.parents]
        left_out = roles[0] if len(roles) == 1 else "parents"
        return [f"{label}  ({left_out} not shown)"], 0
    shown[person.id] = depth
    parents = generations - 1 if generations else None
    above = _chart_branch(person, "father", shown, parents,
                          ("    ", "\u250c\u2500\u2500 ", "\u2502   "))
    below = _chart_branch(person, "mother", shown, parents,
                          ("\u2502   ", "\u2514\u2500\u2500 ", "    "))
    return above + [label] + below, len(above)


def _chart_branch(person, role, shown, generations, prefixes):
    """The chart of one parent's side, joined to the person by a line: the
    prefixes go before the lines above the parent's, the parent's own line,
    and the lines below it."""
    parent = person.parents.get(role)
    if parent is None:
        lines, at = [f"{role.capitalize()} not recorded"], 0
    else:
        lines, at = _chart(parent, shown, generations)
    before, here, after = prefixes
    return [(before if i < at else here if i == at else after) + line
            for i, line in enumerate(lines)]


def _descendants(args, out):
    generations = _generations(args)
    conn = db.open_existing(_db_path(args))
    try:
        person_id = _chosen_person(conn, args.who, "descendants", out)
        if person_id is None:
            return
        person = db.get_descendants(conn, person_id)
    finally:
        conn.close()
    if not person.children:
        _nothing_to_show(f"No children are recorded for {person}", args, out)
        return
    _show_chart(_titled(f"Descendants of {person}", generations),
                _descendant_lines(person, 1, "", {}, generations), args, out,
                outline=True)


def _descendant_lines(person, generation, indent, set_out, last=None):
    """The lines setting out a person and their descendants: the person,
    then each husband, wife or other parent of their children, with the
    children they had together beneath, and theirs beneath them. With last,
    the generations stop there, and the children left out are counted beside
    their other parent.

    set_out has each couple whose children are already set out, with the
    person and generation they were set out under, so that a couple who both
    descend from the person at the top have their children set out once.
    """
    lines = [f"{indent}{generation} {_named(person)}"]
    for family in _families(person):
        partner = family.partner
        if partner is None:
            line = (f"{indent}  + {family.partner_role.capitalize()} not "
                    f"recorded")
        elif family.marriage:
            date = family.marriage.date
            married = f"m. {date.year_text}" if date else \
                "m. date not recorded"
            line = f"{indent}  + {_named(partner)}  {married}"
        else:
            line = f"{indent}  + {_named(partner)}  no marriage recorded"
        couple = frozenset((person.id, partner.id)) if partner else None
        if couple in set_out and family.children:
            first, first_generation = set_out[couple]
            lines += [line, f"{indent}    Their children are set out above, "
                            f"under {first}, generation {first_generation}."]
            continue
        if family.children and last is not None and generation >= last:
            count = len(family.children)
            lines.append(f"{line}  ({count} "
                         f"{'child' if count == 1 else 'children'} not "
                         f"shown)")
            continue
        lines.append(line)
        if couple:
            set_out[couple] = (person, generation)
        for child in sorted(family.children, key=_oldest_first):
            lines += _descendant_lines(child, generation + 1, indent + "    ",
                                       set_out, last)
    return lines


def _named(person):
    """A person's name and number, and their years."""
    return f"{person}  {_lifespan(person)}".rstrip()


def _family(args, out):
    conn = db.open_existing(_db_path(args))
    try:
        person_id = _chosen_person(conn, args.who, "family", out)
        if person_id is None:
            return
        person = db.get_person(conn, person_id)
        families = [f for f in _families(person) if f.partner]
        if args.spouse is not None:
            families = [f for f in families if f.partner.id == args.spouse]
            if not families:
                other = db.get_person(conn, args.spouse)
                if other is None:
                    raise UsageError(f"There is no person {args.spouse}.")
                raise UsageError(
                    f"{other} isn't recorded as the husband or wife of "
                    f"{person}, or as the other parent of a child of "
                    f"theirs.")
        elif not families:
            raise UsageError(f"No husband, wife or other parent of a child "
                             f"is recorded for {person}.")
        elif len(families) > 1:
            print(f"{person} has more than one family. Choose one with "
                  f"--spouse, e.g. kindred family {person.id} --spouse "
                  f"{families[0].partner.id}\n", file=out)
            _print_table([(str(f.partner.id), f.partner.name,
                           _lifespan(f.partner), _married(f.marriage))
                          for f in families], out, right_aligned={0},
                         indent="")
            return
        [family] = families
        partner = db.get_person(conn, family.partner.id)
        children = [db.get_person(conn, child.id) for child in
                    sorted(family.children, key=_oldest_first)]
    finally:
        conn.close()
    if family.partner_role in ("husband", "father"):
        husband, wife = partner, person
    else:
        husband, wife = person, partner
    _show_chart(f"Family of {husband} and {wife}",
                _family_sheet(husband, wife, family.marriage, children),
                args, out, outline=True)


def _married(marriage):
    """When a marriage was, for choosing between families."""
    if marriage is None:
        return "no marriage recorded"
    return f"m. {marriage.date.year_text}" if marriage.date else "married"


class _SourceNumbers:
    """Numbers for the sources cited on a sheet, in the order they first
    appear. A source cited with different references, such as two entries in
    one register, has a number for each."""

    def __init__(self):
        self.numbers = {}  # (source id, reference): (number, citation)

    def mark(self, citations):
        """The numbers of the citations, as "[1, 3]", or "" if none."""
        numbers = []
        for citation in citations:
            key = (citation.source_id, citation.reference)
            if key not in self.numbers:
                self.numbers[key] = (len(self.numbers) + 1, citation)
            number = self.numbers[key][0]
            if number not in numbers:
                numbers.append(number)
        return f"[{', '.join(map(str, numbers))}]" if numbers else ""

    def lines(self):
        width = len(str(len(self.numbers))) + 2
        return [f"  {f'[{number}]':>{width}}  {citation}"
                for number, citation in self.numbers.values()]


def _family_sheet(husband, wife, marriage, children):
    """The lines of a family sheet for a couple and their children, with the
    sources each line rests on numbered, and listed at the end."""
    sources = _SourceNumbers()
    lines = []
    headings = ("Husband", "Wife") if marriage else ("Father", "Mother")
    for heading, who, other in zip(headings, (husband, wife),
                                   (wife, husband)):
        lines.append(f"{heading}  {_named(who)}")
        rows = [_event_row(label, who.event(kind), sources)
                for kind, label in _EVENT_LABELS.items()]
        for role in db.ROLES:
            parent = who.parents.get(role)
            rows.append((role.capitalize(),
                         _named(parent) if parent else "not recorded",
                         sources.mark(who.parent_citations.get(role, ()))))
        rows += [_other_family_row(family, sources)
                 for family in _families(who)
                 if not family.partner or family.partner.id != other.id]
        lines += _sheet_rows(rows, "  ")
        lines.append("")

    if marriage:
        lines += _sheet_rows([_event_row("Married", marriage, sources)], "")
    else:
        lines.append("No marriage recorded")
    lines.append("")

    if not children:
        lines.append("No children recorded")
    else:
        lines.append("Children")
    width = len(str(len(children)))
    for number, child in enumerate(children, 1):
        lines.append(f"  {number:>{width}}  {_named(child)}")
        rows = []
        for kind, stand_in in (("birth", "baptism"), ("death", "burial")):
            event = child.event(kind) or child.event(stand_in)
            label = _EVENT_LABELS[event.kind if event else kind]
            rows.append(_event_row(label, event, sources))
        for married in sorted(child.marriages, key=lambda m: (
                m.date is None, m.date.sort_key if m.date else 0)):
            details = [str(married.date or ""), married.place or ""]
            rows.append(("Married", "  ".join(
                [str(married.spouse)] + [d for d in details if d]),
                sources.mark(married.citations)))
        lines += _sheet_rows(rows, " " * (width + 6))

    if sources.numbers:
        lines += ["", "Sources"] + sources.lines()
    return lines


def _other_family_row(family, sources):
    """A row for another of a person's marriages, or the other parent of
    other children of theirs, so the sheet doesn't read as their only
    family."""
    if family.marriage:
        date = family.marriage.date
        return ("Also married", f"{family.partner}  "
                f"{date.year_text if date else 'date not recorded'}",
                sources.mark(family.marriage.citations))
    if family.partner:
        return ("Other family", f"{family.partner}  no marriage recorded", "")
    return ("Other family", f"{family.partner_role} not recorded", "")


def _event_row(label, fact, sources):
    """A row for an event or marriage: its label, date and place, and the
    numbers of its sources. The date and place are lined up with those of
    the rows around it by _sheet_rows."""
    if fact is None:
        return (label, "not recorded", "")
    if fact.date is None and not fact.place:  # only a marriage can be
        return (label, "date and place not recorded",
                sources.mark(fact.citations))
    return (label, (str(fact.date or ""), fact.place or ""),
            sources.mark(fact.citations))


def _sheet_rows(rows, indent):
    """Lines for rows of a label, what it says and the sources' numbers, with
    the dates and places of events lined up."""
    dates = [row[1][0] for row in rows if isinstance(row[1], tuple)]
    width = max(map(len, dates), default=0)
    table = []
    for label, text, mark in rows:
        if isinstance(text, tuple):
            date, place = text
            text = f"{date:<{width}}  {place}".rstrip() if place else date
        table.append((label, text, mark))
    return _table_lines(table, indent=indent)


def _find(args, out):
    text = " ".join(args.words)
    conn = db.open_existing(_db_path(args))
    try:
        if args.place:
            _find_place(conn, text, out)
            return
        found = _people_named(conn, text)
    finally:
        conn.close()
    if not found:
        print(f'No one\'s name matches "{text}".', file=out)
        return
    _print_people(found, out)


def _people_named(conn, text):
    words = _words(text)
    return sorted((p for p in db.list_people(conn) if matches(words, p.name)),
                  key=_family_order)


def _words(text):
    words = query_words(text)
    if not words:
        raise UsageError("Give some letters or numbers to look for.")
    return words


_KIND_ORDER = ("birth", "baptism", "father", "mother", "marriage", "death",
               "burial")

_PARENT_FACTS = {"father": ("father",), "mother": ("mother",),
                 "parents": db.ROLES}


def _find_place(conn, text, out):
    words = _words(text)
    people = {p.id: p for p in db.list_people(conn)}
    found = []  # (person, kind, date, place)
    for person in people.values():
        for event in person.events:
            if event.place and matches(words, event.place):
                found.append((person, event.kind, event.date, event.place))
    for husband_id, wife_id, date, place in db.list_marriages(conn):
        if place and matches(words, place):
            for spouse_id in (husband_id, wife_id):
                found.append((people[spouse_id], "marriage", date, place))
    if not found:
        print(f'Nothing is recorded at a place matching "{text}".', file=out)
        return

    found.sort(key=lambda row: (
        _family_order(row[0]), row[2] is None,
        row[2].sort_key if row[2] else 0, _KIND_ORDER.index(row[1])))
    labels = dict(_EVENT_LABELS, marriage="Married")
    rows = [(str(person.id), person.name, labels[kind], str(date or ""), place)
            for person, kind, date, place in found]
    _print_table([("", "Name", "Event", "Date", "Place")] + rows, out,
                 right_aligned={0}, indent="")


def _print_people(people, out):
    """Numbers, names and years, in the order given."""
    rows = [(str(p.id), p.name, _year(p, "birth"), _year(p, "death"))
            for p in people]
    _print_table([("", "Name", "Born", "Died")] + rows, out,
                 right_aligned={0}, indent="")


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
    _print_changes(changes, out)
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
        if not args.yes and not _confirm(f"Remove {person}?", args, out):
            return
        db.remove_person(conn, person.id)
    finally:
        conn.close()
    print(f"Removed {person}.", file=out)


def _confirm(question, args, out):
    out.write(f"{question} [y/N] ")
    out.flush()
    answer = args.input.readline()
    if not answer.endswith("\n"):
        print(file=out)
    if answer.strip().lower() in ("y", "yes"):
        return True
    print("Nothing removed.", file=out)
    return False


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
    replaced, dropped = db.set_parents(conn, args.id, given, remove)
    person = db.get_person(conn, args.id)
    conn.close()
    for role, previous in replaced.items():
        if role in remove:
            print(f"Removed {role} {previous}.", file=out)
        else:
            print(f"Replaced {role} {previous} with {person.parents[role]}.",
                  file=out)
        for _, _, citation in (d for d in dropped if d[0] == role):
            print(_change(f"citation of source {citation.source_id} for "
                          f"{previous} as {role}", citation, None), file=out)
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
        husband, wife, citations = db.remove_marriage(
            conn, args.husband, args.wife)
        husband = db.get_person(conn, husband.id)
        conn.close()
        print(f"Removed the marriage of {husband} and {wife}.", file=out)
        for citation in citations:
            print(_change(f"citation of source {citation.source_id} for the "
                          f"marriage", citation, None), file=out)
        print(file=out)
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
    _print_changes(changes or (), out, of)
    print(file=out)
    _print_page(husband, out)


def _print_changes(changes, out, of=""):
    """Each change as (what, old, new), or as a sentence of its own."""
    for change in changes:
        if isinstance(change, str):
            print(change, file=out)
        else:
            what, old, new = change
            print(_change(what + of, old, new), file=out)


def _change(what, old, new):
    if old is None:
        return f"Added the {what}: {new}."
    if new is None:
        return f"Removed the {what}: {old}."
    return f"Changed the {what} from {old} to {new}."


def _source_add(args, out):
    title = _title(args.title)
    conn = db.open_existing(_db_path(args))
    try:
        source_id = db.add_source(conn, title)
        source = db.get_source(conn, source_id)
    finally:
        conn.close()
    print(f"Added source {source_id}.\n", file=out)
    _print_source(source, out)


def _title(text):
    title = " ".join(text.split())
    if not title:
        raise UsageError("The title is empty.")
    return title


def _source_list(args, out):
    conn = db.open_existing(_db_path(args))
    sources = db.list_sources(conn)
    conn.close()
    if not sources:
        print("No sources have been added yet.", file=out)
        return
    sources.sort(key=lambda row: (fold(row[0].title), row[0].id))
    rows = [(str(source.id), source.title, str(count))
            for source, count in sources]
    _print_table([("", "Title", "Cited")] + rows, out,
                 right_aligned={0, 2}, indent="")


def _source_show(args, out):
    conn = db.open_existing(_db_path(args))
    source = db.get_source(conn, args.id)
    conn.close()
    if source is None:
        raise UsageError(f"There is no source {args.id}.")
    _print_source(source, out)


def _source_edit(args, out):
    title = _title(args.title)
    conn = db.open_existing(_db_path(args))
    try:
        old = db.update_source(conn, args.id, title)
        source = db.get_source(conn, args.id)
    finally:
        conn.close()
    if old is None:
        print(f"Nothing changed: source {source.id} was already called "
              f"that.", file=out)
    else:
        print(_change("title", old, title), file=out)
    print(file=out)
    _print_source(source, out)


def _source_remove(args, out):
    conn = db.open_existing(_db_path(args))
    try:
        source = db.get_source(conn, args.id)
        if source is None:
            raise UsageError(f"There is no source {args.id}.")
        _print_source(source, out)
        print(file=out)
        if source.citations:
            print("The facts above stay; only their citations of this "
                  "source are removed.", file=out)
        question = f"Remove source {source.id}?"
        if not args.yes and not _confirm(question, args, out):
            return
        db.remove_source(conn, source.id)
    finally:
        conn.close()
    print(f"Removed {source}.", file=out)


def _print_source(source, out):
    print(source.title, file=out)
    print(f"Source {source.id}", file=out)
    print(file=out)
    if not source.citations:
        print("  Not cited for anything yet.", file=out)
        return
    labels = dict(_EVENT_LABELS, marriage="Married")
    found = sorted(source.citations, key=lambda row: (
        _family_order(row[0]), _KIND_ORDER.index(row[1]),
        row[2].reference or ""))
    rows = []
    for person, kind, citation, parent in found:
        rows.append((str(person.id), person.name,
                     f"{kind.capitalize()}: {parent}" if parent
                     else labels[kind])
                    + _given(citation) + (citation.reference or "",))
        rows += _wording(citation)
    _print_table(_without_empty(rows, (3, 4)), out, right_aligned={0})


def _given(citation):
    """The date and place a source gives, each ticked if it's believed."""
    tick = " \u2713"
    return (str(citation.date or "") + (tick if citation.believed_date else ""),
            (citation.place or "") + (tick if citation.believed_place else ""))


def _cite(args, out):
    if args.spouse is not None and args.fact != "marriage":
        raise UsageError("--spouse only goes with a marriage.")
    if args.fact in _PARENT_FACTS and (
            args.date or args.place or args.believe
            or set(args.clear) - {"text"}):
        raise UsageError("--date, --place, --believe and --clear date or "
                         "place go with a birth, baptism, marriage, death or "
                         "burial, not with parents.")
    if None in args.believe:
        raise UsageError(f"Say what you believe source {args.source} for: "
                         f"--believe date, --believe place, or both.")
    if args.remove and (args.date or args.place or args.text or args.clear
                        or args.believe):
        raise UsageError("--remove can't go with --date, --place, --text, "
                         "--clear or --believe.")
    for what in args.clear:
        if getattr(args, what) is not None:
            raise UsageError(f"--{what} and --clear {what} can't go together.")
    for what, option, value in (("reference", "ref", args.ref),
                                ("date", "date", args.date),
                                ("place", "place", args.place),
                                ("wording", "text", args.text)):
        if value is not None and not value.strip():
            raise UsageError(f"The {what} is empty. Leave out --{option} if "
                             f"the source has none.")
    reference = _place_option(args.ref)
    text = _place_option(args.text)
    date = _date_option(args.date, "Date")
    place = _place_option(args.place)

    conn = db.open_existing(_db_path(args))
    try:
        if args.fact in _PARENT_FACTS:
            lines = _cite_parents(conn, args, reference, text)
        elif args.remove:
            source, fact, removed, believed = db.uncite(
                conn, args.id, args.fact, args.source, reference, args.spouse)
            citations = "citation" if removed == 1 else f"{removed} citations"
            lines = [f"Removed the {citations} of {source} for {fact}."]
            if believed:
                one = len(believed) == 1
                lines.append(
                    f"The {' and '.join(believed)} of {fact} no longer "
                    f"follow{'s' if one else ''} a source you believe, and "
                    f"stay{'s as it is' if one else ' as they are'}.")
        else:
            result = db.cite(conn, args.id, args.fact, args.source, reference,
                             args.spouse, date, place, set(args.clear),
                             set(args.believe), text)
            lines = _cite_lines(result)
        person = db.get_person(conn, args.id)
    finally:
        conn.close()
    for line in lines:
        print(line, file=out)
    print(file=out)
    _print_page(person, out)


def _cite_parents(conn, args, reference, text):
    roles = _PARENT_FACTS[args.fact]
    if args.remove:
        source, child, removed = db.uncite_parents(
            conn, args.id, roles, args.source, reference)
        return [f"Removed the "
                f"{'citation' if count == 1 else f'{count} citations'} of "
                f"{source} for {parent} as {role} of {child}."
                for role, parent, count in removed]
    source, child, cited = db.cite_parents(
        conn, args.id, roles, args.source, reference, text, set(args.clear))
    lines = []
    for role, parent, added, change in cited:
        what = f"{parent} as {role} of {child}"
        if added:
            lines.append(f"Cited {source} for {what}.")
        elif change:
            lines.append(_change(f"wording of source {source.id} for {what}",
                                 *map(_quoted, change)))
        else:
            lines.append(f"Nothing changed: {source} was already cited for "
                         f"{what} like this.")
    return lines


def _quoted(text):
    return f"\u201c{text}\u201d" if text is not None else None


def _cite_lines(result):
    source, fact = result.source, result.fact
    lines = []
    if result.added:
        lines.append(f"Cited {source} for {fact}.")
    for part, old, new in result.changes:
        if part == "text":
            lines.append(_change(f"wording of source {source.id} for {fact}",
                                 _quoted(old), _quoted(new)))
        else:
            lines.append(_change(f"{part} source {source.id} gives for "
                                 f"{fact}", old, new))
    for parts, before in result.believed:
        instead = f", instead of {before}" if before else ""
        lines.append(f"Believed {source} for the {' and '.join(parts)} of "
                     f"{fact}{instead}.")
    lines += [_change(*change) for change in result.fact_changes]
    if not lines:
        lines.append(f"Nothing changed: {source} was already cited for "
                     f"{fact} like this.")
    return lines


def _unsourced(args, out):
    surname_wanted = None
    if args.surname is not None:
        surname_wanted = fold(" ".join(args.surname.split()))
        if not surname_wanted:
            raise UsageError("The surname is empty.")
    conn = db.open_existing(_db_path(args))
    try:
        facts = db.list_facts(conn)
        person = None
        if args.person is not None:
            person = db.get_person(conn, args.person)
            if person is None:
                raise UsageError(f"There is no person {args.person}.")
    finally:
        conn.close()

    if person is not None:
        def wanted(p):
            return p.id == person.id
        scope = f" for {person}"
    elif surname_wanted is not None:
        def wanted(p):
            return fold(surname(p.name)) == surname_wanted
        bearers = [f.person for f in facts if wanted(f.person)] + [
            f.other for f in facts if f.other and wanted(f.other)]
        if not bearers:
            raise UsageError(f"No one with a fact recorded has the surname "
                             f"{' '.join(args.surname.split())}.")
        scope = f" for the surname {surname(bearers[0].name)}"
    else:
        def wanted(p):
            return True
        scope = ""

    # A marriage is listed once, under the husband unless only the wife is
    # wanted.
    chosen = []
    for fact in facts:
        if wanted(fact.person):
            chosen.append((fact.person, fact))
        elif fact.kind == "marriage" and wanted(fact.other):
            chosen.append((fact.other, fact))
    if not chosen:
        print(f"No facts are recorded{scope}.", file=out)
        return

    missing = [(who, fact) for who, fact in chosen if not fact.sourced]
    missing.sort(key=lambda row: (
        _family_order(row[0]), _KIND_ORDER.index(row[1].kind),
        row[1].date is None, row[1].date.sort_key if row[1].date else 0))
    if missing:
        rows = [(str(who.id), who.name, _fact_label(who, fact),
                 str(fact.date or ""), fact.place or "")
                for who, fact in missing]
        _print_table([("", "Name", "Fact", "Date", "Place")] + rows, out,
                     right_aligned={0}, indent="")
        print(file=out)
        facts_word = "fact" if len(chosen) == 1 else "facts"
        verb = "has" if len(missing) == 1 else "have"
        print(f"{len(missing)} of {len(chosen)} {facts_word}{scope} {verb} no "
              f"source.", file=out)
    else:
        every = "The 1 fact" if len(chosen) == 1 else f"All {len(chosen)} facts"
        verb = "has" if len(chosen) == 1 else "have"
        print(f"{every}{scope} {verb} a source.", file=out)


def _fact_label(who, fact):
    if fact.kind == "marriage":
        spouse = fact.other if who is fact.person else fact.person
        return f"Married: {spouse}"
    if fact.kind in db.ROLES:
        return f"{fact.kind.capitalize()}: {fact.other}"
    return _EVENT_LABELS[fact.kind]


def _list(args, out):
    conn = db.open_existing(_db_path(args))
    people = db.list_people(conn)
    conn.close()
    if not people:
        print("No one has been added yet.", file=out)
        return

    _print_people(sorted(people, key=_family_order), out)


def _family_order(person):
    """By surname, then oldest first; one-word names and unknown births last."""
    family = surname(person.name)
    return (family == "", fold(family)) + _oldest_first(person)


def _oldest_first(person):
    """By birth, or baptism if there's no birth date; unknown last."""
    date, _ = _dated(person, "birth")
    birth_key = date.sort_key if date else None
    return (birth_key is None, birth_key or 0, fold(person.name), person.id)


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
            rows.append((label, str(event.date or ""), event.place or "", ""))
            rows += _citation_rows(event.citations)
    if rows:
        _print_table(_without_empty(rows, (1, 2)), out)
    else:
        print("  No birth, baptism, death or burial recorded.", file=out)

    if person.parents:
        print("\nParents", file=out)
        lines = _table_lines([(role.capitalize(), str(p.id), p.name,
                               _lifespan(p))
                              for role, p in person.parents.items()],
                             right_aligned={1})
        for line, role in zip(lines, person.parents):
            print(line, file=out)
            citations = person.parent_citations.get(role)
            if citations:
                rows = []
                for c in citations:
                    rows += [(f"Source {c.source_id}", str(c))] + _wording(c)
                _print_table(rows, out, indent="      ")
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


def _families(person):
    """The person's spouses and the other parents of their children, each
    with the children they had together, in order."""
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
    return sorted(families.values(), key=lambda f: f.order)


def _print_families(person, out):
    for family in _families(person):
        print(file=out)
        if family.partner:
            partner = family.partner
            print(f"{family.partner_role.capitalize()}  {partner.id}  "
                  f"{partner.name}  {_lifespan(partner)}".rstrip(), file=out)
        else:
            print(f"{family.partner_role.capitalize()} not recorded", file=out)

        marriage = family.marriage
        if marriage and marriage.citations:
            _print_table(_without_empty(
                [("Married", str(marriage.date or ""), marriage.place or "",
                  "")] + _citation_rows(marriage.citations), (1, 2)), out)
        elif marriage:
            details = [str(marriage.date or ""), marriage.place or ""]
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


def _citation_rows(citations):
    """Rows for the sources a fact rests on, to go beneath it, with the date
    and place each gives beneath the fact's own, and its wording under it."""
    rows = []
    for c in citations:
        rows.append((f"    Source {c.source_id}",) + _given(c) + (str(c),))
        rows += _wording(c)
    return rows


class _Note(str):
    """A line in a table printed beneath the row before it, starting under
    the second column, and taking no part in the column widths."""


def _wording(citation):
    """A note with the citation's wording, if it has any."""
    return [_Note(_quoted(citation.text))] if citation.text else []


def _without_empty(rows, columns):
    """The rows without those of the columns given that are empty in all of
    them, so that a source's title isn't pushed along by a gap."""
    table = [row for row in rows if not isinstance(row, _Note)]
    if not any(row[-1] for row in table):
        return rows  # nothing follows the gap
    kept = [i for i in range(len(table[0]))
            if i not in columns or any(row[i] for row in table)]
    return [row if isinstance(row, _Note) else tuple(row[i] for i in kept)
            for row in rows]


def _print_table(rows, out, right_aligned=(), indent="  "):
    for line in _table_lines(rows, right_aligned, indent):
        print(line, file=out)


def _table_lines(rows, right_aligned=(), indent="  "):
    table = [row for row in rows if not isinstance(row, _Note)]
    widths = [max(len(row[i]) for row in table)
              for i in range(len(table[0]))]
    lines = []
    for row in rows:
        if isinstance(row, _Note):
            lines.append(indent + " " * (widths[0] + 2) + row)
            continue
        cells = [cell.rjust(width) if i in right_aligned else cell.ljust(width)
                 for i, (cell, width) in enumerate(zip(row, widths))]
        lines.append((indent + "  ".join(cells)).rstrip())
    return lines
