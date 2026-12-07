import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kindred import db
from kindred.cli import main


class KindredTestCase(unittest.TestCase):

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.db = str(self.folder / "family.db")
        env = mock.patch.dict(os.environ)
        env.start()
        os.environ.pop("KINDRED_DB", None)
        self.addCleanup(env.stop)

    def run_kindred(self, *argv, answer=""):
        out, err = io.StringIO(), io.StringIO()
        code = main(list(argv), out, err, io.StringIO(answer))
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv, answer=""):
        code, out, err = self.run_kindred(*argv, answer=answer)
        self.assertEqual(code, 0, err)
        return out

    def fails(self, *argv):
        code, out, err = self.run_kindred(*argv)
        self.assertEqual(code, 1, out)
        return err


class CliTest(KindredTestCase):

    def test_add_then_show(self):
        self.ok("init", "--db", self.db)
        out = self.ok(
            "add", "--db", self.db, "Mary Ann Hale",
            "--birth-date", "abt 1842", "--birth-place", "Leeds, Yorkshire",
            "--death-date", "9 aug 1868", "--death-place", "Bradford")
        self.assertIn("Added person 1.", out)

        self.assertEqual(self.ok("--db", self.db, "show", "1"),
                         "Mary Ann Hale\n"
                         "Person 1\n"
                         "\n"
                         "  Born  about 1842  Leeds, Yorkshire\n"
                         "  Died  9 Aug 1868  Bradford\n")

    def test_partial_events(self):
        self.ok("init", "--db", self.db)
        self.ok("add", "--db", self.db, "A", "--birth-place", "York",
                "--death-date", "before 1871")
        self.assertEqual(self.ok("show", "--db", self.db, "1"),
                         "A\nPerson 1\n\n"
                         "  Born               York\n"
                         "  Died  before 1871\n")

        self.ok("add", "--db", self.db, "B")
        self.assertIn("No birth, baptism, death or burial recorded.",
                      self.ok("show", "--db", self.db, "2"))

    def test_database_path_from_environment(self):
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        self.ok("add", "Mary Ann Hale", "--birth-date", "1931")
        self.assertIn("Born  1931", self.ok("show", "1"))
        self.assertTrue(Path(self.db).is_file())

    def test_bad_date_adds_nothing(self):
        self.ok("init", "--db", self.db)
        code, _, err = self.run_kindred(
            "add", "--db", self.db, "Mary", "--birth-date", "9/8/1868")
        self.assertEqual(code, 1)
        self.assertIn("Birth date:", err)
        self.assertIn("month as a word", err)
        self.assertEqual(self.ok("list", "--db", self.db),
                         "No one has been added yet.\n")

    def test_list_by_surname_then_oldest_first(self):
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "1871"),
                ("Daniel Donovan", "--birth-date", "Mar 1850",
                 "--death-date", "before 1901"),
                ("William Hadley", "--birth-date", "about 1842",
                 "--death-date", "9 Aug 1868"),
                ("Mary",),
                ("William Hadley", "--death-date", "1930"),
                ("daniel donovan", "--birth-date", "between 1820 and 1825"),
                ("Ann Hadley", "--birth-date", "1871"),
                ("Thomas Barry",)]:
            self.ok("add", *argv)

        self.assertEqual(self.ok("list"),
                         "   Name            Born       Died\n"
                         "8  Thomas Barry\n"
                         "6  daniel donovan  1820/1825\n"
                         "2  Daniel Donovan  1850       bef 1901\n"
                         "3  William Hadley  abt 1842   1868\n"
                         "7  Ann Hadley      1871\n"
                         "1  William Hadley  1871\n"
                         "5  William Hadley             1930\n"
                         "4  Mary\n")

    def test_needs_a_database_path(self):
        code, _, err = self.run_kindred("show", "1")
        self.assertEqual(code, 1)
        self.assertIn("--db PATH", err)

    def test_missing_database_is_not_created(self):
        code, _, err = self.run_kindred("add", "--db", self.db, "Mary")
        self.assertEqual(code, 1)
        self.assertIn("There is no database", err)
        self.assertIn("kindred init", err)
        self.assertFalse(Path(self.db).exists())

    def test_init_will_not_overwrite(self):
        self.ok("init", "--db", self.db)
        self.ok("add", "--db", self.db, "Mary")
        code, _, err = self.run_kindred("init", "--db", self.db)
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertIn("Mary", self.ok("show", "--db", self.db, "1"))

    def test_rejects_a_file_that_is_not_a_kindred_database(self):
        Path(self.db).write_text("my notes")
        code, _, err = self.run_kindred("show", "--db", self.db, "1")
        self.assertEqual(code, 1)
        self.assertIn("not a Kindred database", err)

    def test_unknown_person(self):
        self.ok("init", "--db", self.db)
        code, _, err = self.run_kindred("show", "--db", self.db, "7")
        self.assertEqual(code, 1)
        self.assertIn("no person 7", err)


class ParentsTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "abt 1842",
                 "--death-date", "1868"),                             # 1
                ("William Hadley", "--birth-date", "1815",
                 "--death-date", "1880"),                             # 2
                ("Mary Ann Round", "--birth-date", "about 1818"),     # 3
                ("Ann Hadley", "--birth-date", "Mar 1845"),           # 4
                ("Thomas Hadley",),                                   # 5
                ("Sarah Hadley", "--death-date", "before 1841"),      # 6
                ("John Kelly",)]:                                     # 7
            self.ok("add", *argv)

    def test_page_shows_father_and_mother(self):
        out = self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.assertEqual(out, self.ok("show", "1"))
        self.assertEqual(out,
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born  about 1842\n"
                         "  Died  1868\n"
                         "\n"
                         "Parents\n"
                         "  Father  2  William Hadley  1815–1880\n"
                         "  Mother  3  Mary Ann Round  b. abt 1818\n")

    def test_parents_pages_list_children_oldest_first(self):
        for child in ("5", "4", "1", "6"):
            self.ok("parents", child, "--father", "2", "--mother", "3")
        children = ("  No marriage recorded\n"
                    "  Children\n"
                    "    1  William Hadley  abt 1842–1868\n"
                    "    4  Ann Hadley      b. 1845\n"
                    "    6  Sarah Hadley    d. bef 1841\n"
                    "    5  Thomas Hadley\n")
        self.assertTrue(self.ok("show", "2").endswith(
            "\nMother  3  Mary Ann Round  b. abt 1818\n" + children))
        self.assertTrue(self.ok("show", "3").endswith(
            "\nFather  2  William Hadley  1815–1880\n" + children))

    def test_only_the_mother(self):
        self.ok("parents", "4", "--mother", "3")
        page = self.ok("show", "4")
        self.assertIn("Parents\n  Mother  3  Mary Ann Round", page)
        self.assertNotIn("Father", page)
        self.assertTrue(self.ok("show", "3").endswith(
            "\nFather not recorded\n"
            "  Children\n"
            "    4  Ann Hadley  b. 1845\n"))
        self.assertNotIn("Children", self.ok("show", "2"))

    def test_father_added_later_keeps_mother(self):
        self.ok("parents", "4", "--mother", "3")
        page = self.ok("parents", "4", "--father", "2")
        self.assertIn("Father  2  William Hadley", page)
        self.assertIn("Mother  3  Mary Ann Round", page)
        self.assertNotIn("Replaced", page)

    def test_replacing_a_parent_says_so(self):
        self.ok("parents", "4", "--father", "7")
        out = self.ok("parents", "4", "--father", "2")
        self.assertTrue(out.startswith(
            "Replaced father John Kelly (7) with William Hadley (2).\n\n"))
        self.assertNotIn("Children", self.ok("show", "7"))

    def test_swapping_father_and_mother(self):
        self.ok("parents", "4", "--father", "3", "--mother", "2")
        page = self.ok("parents", "4", "--father", "2", "--mother", "3")
        self.assertIn("Father  2  William Hadley", page)
        self.assertIn("Mother  3  Mary Ann Round", page)

    def test_needs_a_parent(self):
        self.assertIn("--father NUMBER", self.fails("parents", "4"))

    def test_unknown_people(self):
        self.assertIn("no person 99", self.fails("parents", "99", "--mother", "3"))
        self.assertIn("no person 99", self.fails("parents", "4", "--mother", "99"))

    def test_refuses_impossible_links(self):
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("parents", "4", "--father", "1")
        cases = [
            (("parents", "4", "--mother", "4"),
             "Ann Hadley (4) can't be their own mother."),
            (("parents", "5", "--father", "3", "--mother", "3"),
             "Mary Ann Round (3) can't be both father and mother."),
            (("parents", "1", "--father", "3"),
             "Mary Ann Round (3) is recorded as the mother of "
             "William Hadley (1), so can't be a father."),
            (("parents", "5", "--mother", "2"),
             "William Hadley (2) is recorded as the father of "
             "William Hadley (1), so can't be a mother."),
            (("parents", "2", "--father", "4"),
             "Ann Hadley (4) is a descendant of William Hadley (2), "
             "so can't be their father."),
        ]
        for argv, message in cases:
            self.assertIn(message, self.fails(*argv), argv)

    def test_refused_change_changes_nothing(self):
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("parents", "5", "--father", "7")
        # The mother part is fine; the father part is not, so neither happens.
        self.fails("parents", "5", "--father", "3", "--mother", "6")
        page = self.ok("show", "5")
        self.assertIn("Father  7  John Kelly", page)
        self.assertNotIn("Mother", page)


class AncestorsTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("Helen Margaret Hadley", "--birth-date", "1931"),    # 1
                ("Arthur Hadley", "--birth-date", "about 1898",
                 "--death-date", "1962"),                             # 2
                ("Edith Annie Parkes", "--birth-date", "3 Mar 1901",
                 "--death-date", "1975"),                             # 3
                ("William Hadley", "--birth-date", "1871",
                 "--death-date", "1930"),                             # 4
                ("Lucy Bate", "--baptism-date", "1873"),             # 5
                ("Thomas Parkes", "--birth-date", "1870"),           # 6
                ("Hannah Bate",)]:                                    # 7
            self.ok("add", *argv)
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("parents", "2", "--father", "4", "--mother", "5")
        self.ok("parents", "3", "--father", "6")
        self.ok("parents", "5", "--mother", "7")

    def test_chart_goes_back_as_far_as_recorded_and_marks_gaps(self):
        self.assertEqual(
            self.ok("ancestors", "1"),
            "    ┌── William Hadley (4)  1871–1930\n"
            "┌── Arthur Hadley (2)  abt 1898–1962\n"
            "│   │   ┌── Father not recorded\n"
            "│   └── Lucy Bate (5)  bap 1873\n"
            "│       └── Hannah Bate (7)\n"
            "Helen Margaret Hadley (1)  b. 1931\n"
            "│   ┌── Thomas Parkes (6)  b. 1870\n"
            "└── Edith Annie Parkes (3)  1901–1975\n"
            "    └── Mother not recorded\n")

    def test_only_the_ancestors_are_shown(self):
        self.assertEqual(
            self.ok("ancestors", "3"),
            "┌── Thomas Parkes (6)  b. 1870\n"
            "Edith Annie Parkes (3)  1901–1975\n"
            "└── Mother not recorded\n")

    def test_by_name(self):
        self.assertEqual(self.ok("ancestors", "helen", "hadley"),
                         self.ok("ancestors", "1"))
        out = self.ok("ancestors", "hadley")
        self.assertIn("Choose one by number, e.g. kindred ancestors", out)
        self.assertNotIn("─", out)

    def test_no_parents_recorded(self):
        self.assertEqual(self.ok("ancestors", "7"),
                         "No parents are recorded for Hannah Bate (7).\n")

    def test_unknown_person(self):
        self.assertIn("no person 99", self.fails("ancestors", "99"))
        self.assertIn("No one's name matches", self.fails("ancestors", "zed"))

    def test_ancestor_by_two_lines_has_their_ancestors_shown_once(self):
        for name in ("John Round", "Ann Hill", "Mary Round"):  # 8, 9, 10
            self.ok("add", name)
        self.ok("parents", "10", "--father", "8", "--mother", "9")
        self.ok("parents", "4", "--mother", "10")
        self.ok("parents", "3", "--mother", "10")
        self.assertEqual(
            self.ok("ancestors", "1"),
            "        ┌── Father not recorded\n"
            "    ┌── William Hadley (4)  1871–1930\n"
            "    │   │   ┌── John Round (8)\n"
            "    │   └── Mary Round (10)\n"
            "    │       └── Ann Hill (9)\n"
            "┌── Arthur Hadley (2)  abt 1898–1962\n"
            "│   │   ┌── Father not recorded\n"
            "│   └── Lucy Bate (5)  bap 1873\n"
            "│       └── Hannah Bate (7)\n"
            "Helen Margaret Hadley (1)  b. 1931\n"
            "│   ┌── Thomas Parkes (6)  b. 1870\n"
            "└── Edith Annie Parkes (3)  1901–1975\n"
            "    └── Mary Round (10)  (ancestors shown above)\n")

    def test_only_so_many_generations(self):
        self.assertEqual(
            self.ok("ancestors", "1", "--generations", "2"),
            "\u250c\u2500\u2500 Arthur Hadley (2)  abt 1898\u20131962  "
            "(parents not shown)\n"
            "Helen Margaret Hadley (1)  b. 1931\n"
            "\u2514\u2500\u2500 Edith Annie Parkes (3)  1901\u20131975  "
            "(father not shown)\n")
        self.assertEqual(
            self.ok("ancestors", "1", "--generations", "3"),
            "    \u250c\u2500\u2500 William Hadley (4)  1871\u20131930\n"
            "\u250c\u2500\u2500 Arthur Hadley (2)  abt 1898\u20131962\n"
            "\u2502   \u2514\u2500\u2500 Lucy Bate (5)  bap 1873  "
            "(mother not shown)\n"
            "Helen Margaret Hadley (1)  b. 1931\n"
            "\u2502   \u250c\u2500\u2500 Thomas Parkes (6)  b. 1870\n"
            "\u2514\u2500\u2500 Edith Annie Parkes (3)  1901\u20131975\n"
            "    \u2514\u2500\u2500 Mother not recorded\n")
        self.assertEqual(self.ok("ancestors", "1", "--generations", "4"),
                         self.ok("ancestors", "1"))
        for too_few in ("1", "0"):
            self.assertIn("at least 2 generations", self.fails(
                "ancestors", "1", "--generations", too_few))

    def test_ancestors_cut_short_on_one_line_are_shown_on_another(self):
        for name in ("John Round", "Ann Hill", "Mary Round"):  # 8, 9, 10
            self.ok("add", name)
        self.ok("parents", "10", "--father", "8", "--mother", "9")
        self.ok("parents", "4", "--mother", "10")
        self.ok("parents", "3", "--mother", "10")
        out = self.ok("ancestors", "1", "--generations", "4")
        self.assertIn("    \u2502   \u2514\u2500\u2500 Mary Round (10)  "
                      "(parents not shown)\n", out)
        self.assertTrue(out.endswith(
            "\u2514\u2500\u2500 Edith Annie Parkes (3)  1901\u20131975\n"
            "    \u2502   \u250c\u2500\u2500 John Round (8)\n"
            "    \u2514\u2500\u2500 Mary Round (10)\n"
            "        \u2514\u2500\u2500 Ann Hill (9)\n"))


class DescendantsTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "1815",
                 "--death-date", "1880"),                             # 1
                ("Hannah Bate", "--birth-date", "1818"),              # 2
                ("William Hadley", "--birth-date", "about 1842",
                 "--death-date", "1900"),                             # 3
                ("Mary Ann Round", "--birth-date", "1840",
                 "--death-date", "1870"),                             # 4
                ("Ann Hadley", "--birth-date", "1865"),               # 5
                ("Emma Bate", "--birth-date", "1840"),                # 6
                ("Thomas Hadley", "--birth-date", "1875",
                 "--death-date", "1940"),                             # 7
                ("Sarah Hadley", "--birth-date", "1845"),             # 8
                ("Joseph Whitehouse", "--birth-date", "1843"),        # 9
                ("Ellen Whitehouse", "--birth-date", "1872",
                 "--death-date", "1950"),                             # 10
                ("Lucy Hadley", "--birth-date", "1899"),              # 11
                ("Harold Hadley", "--birth-date", "1902"),            # 12
                ("Edith Parkes",),                                    # 13
                ("Jane Hadley", "--birth-date", "1930")]:             # 14
            self.ok("add", *argv)
        for argv in [
                ("--husband", "1", "--wife", "2", "--date", "1840"),
                ("--husband", "3", "--wife", "4", "--date", "25 Dec 1863"),
                ("--husband", "3", "--wife", "6", "--date", "1874"),
                ("--husband", "9", "--wife", "8", "--date", "about 1870"),
                ("--husband", "7", "--wife", "10", "--date", "1898"),
                ("--husband", "12", "--wife", "13")]:
            self.ok("marriage", *argv)
        for child, father, mother in [
                ("3", "1", "2"), ("8", "1", "2"), ("5", "3", "4"),
                ("7", "3", "6"), ("10", "9", "8"), ("11", "7", "10"),
                ("12", "7", "10")]:
            self.ok("parents", child, "--father", father, "--mother", mother)
        self.ok("parents", "14", "--father", "12")

    def test_generation_by_generation_with_each_marriage_apart(self):
        # Thomas (7) and Ellen (10) are cousins, so their children come down
        # from William (1) through both of them.
        self.assertEqual(
            self.ok("descendants", "1"),
            "1 William Hadley (1)  1815\u20131880\n"
            "  + Hannah Bate (2)  b. 1818  m. 1840\n"
            "    2 William Hadley (3)  abt 1842\u20131900\n"
            "      + Mary Ann Round (4)  1840\u20131870  m. 1863\n"
            "        3 Ann Hadley (5)  b. 1865\n"
            "      + Emma Bate (6)  b. 1840  m. 1874\n"
            "        3 Thomas Hadley (7)  1875\u20131940\n"
            "          + Ellen Whitehouse (10)  1872\u20131950  m. 1898\n"
            "            4 Lucy Hadley (11)  b. 1899\n"
            "            4 Harold Hadley (12)  b. 1902\n"
            "              + Edith Parkes (13)  m. date not recorded\n"
            "              + Mother not recorded\n"
            "                5 Jane Hadley (14)  b. 1930\n"
            "    2 Sarah Hadley (8)  b. 1845\n"
            "      + Joseph Whitehouse (9)  b. 1843  m. abt 1870\n"
            "        3 Ellen Whitehouse (10)  1872\u20131950\n"
            "          + Thomas Hadley (7)  1875\u20131940  m. 1898\n"
            "            Their children are set out above, under Thomas "
            "Hadley (7), generation 3.\n")

    def test_only_the_descendants_are_shown(self):
        self.assertEqual(
            self.ok("descendants", "10"),
            "1 Ellen Whitehouse (10)  1872\u20131950\n"
            "  + Thomas Hadley (7)  1875\u20131940  m. 1898\n"
            "    2 Lucy Hadley (11)  b. 1899\n"
            "    2 Harold Hadley (12)  b. 1902\n"
            "      + Edith Parkes (13)  m. date not recorded\n"
            "      + Mother not recorded\n"
            "        3 Jane Hadley (14)  b. 1930\n")

    def test_parents_who_did_not_marry(self):
        self.ok("add", "John Kelly")                                  # 15
        self.ok("add", "Mary Kelly", "--birth-date", "1921")          # 16
        self.ok("parents", "16", "--father", "15", "--mother", "11")
        self.assertIn("  + John Kelly (15)  no marriage recorded\n"
                      "    2 Mary Kelly (16)  b. 1921\n",
                      self.ok("descendants", "11"))

    def test_by_name(self):
        self.assertEqual(self.ok("descendants", "ellen"),
                         self.ok("descendants", "10"))
        out = self.ok("descendants", "hadley")
        self.assertIn("Choose one by number, e.g. kindred descendants", out)

    def test_no_children_recorded(self):
        self.assertEqual(self.ok("descendants", "14"),
                         "No children are recorded for Jane Hadley (14).\n")

    def test_unknown_person(self):
        self.assertIn("no person 99", self.fails("descendants", "99"))

    def test_only_so_many_generations(self):
        self.assertEqual(
            self.ok("descendants", "1", "--generations", "2"),
            "1 William Hadley (1)  1815\u20131880\n"
            "  + Hannah Bate (2)  b. 1818  m. 1840\n"
            "    2 William Hadley (3)  abt 1842\u20131900\n"
            "      + Mary Ann Round (4)  1840\u20131870  m. 1863  "
            "(1 child not shown)\n"
            "      + Emma Bate (6)  b. 1840  m. 1874  (1 child not shown)\n"
            "    2 Sarah Hadley (8)  b. 1845\n"
            "      + Joseph Whitehouse (9)  b. 1843  m. abt 1870  "
            "(1 child not shown)\n")
        out = self.ok("descendants", "1", "--generations", "4")
        self.assertIn("              + Edith Parkes (13)  m. date not "
                      "recorded\n"
                      "              + Mother not recorded  "
                      "(1 child not shown)\n", out)
        self.assertNotIn("Jane Hadley", out)
        self.assertIn("Their children are set out above", out)
        self.assertEqual(self.ok("descendants", "1", "--generations", "5"),
                         self.ok("descendants", "1"))
        self.assertIn("at least 2 generations", self.fails(
            "descendants", "1", "--generations", "1"))

    def test_cousins_children_cut_off_on_both_lines_are_counted_on_both(self):
        out = self.ok("descendants", "1", "--generations", "3")
        self.assertEqual(out.count("m. 1898  (2 children not shown)\n"), 2)
        self.assertNotIn("set out above", out)

    def test_generations_in_the_title_of_a_pdf(self):
        path = str(self.folder / "chart.pdf")
        self.assertEqual(
            self.ok("descendants", "1", "--generations", "3", "--pdf", path),
            f"Saved the descendants of William Hadley (1), 3 generations, to "
            f"{path} (1 page).\n")


class FamilySheetTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "about 1842",
                 "--birth-place", "Sedgley", "--baptism-date", "6 Mar 1842",
                 "--baptism-place", "All Saints, Sedgley",
                 "--death-date", "9 Aug 1868",
                 "--death-place", "Bradford, Yorkshire"),             # 1
                ("Mary Ann Round", "--birth-date", "about 1843",
                 "--birth-place", "Coseley, Staffordshire"),          # 2
                ("William Hadley", "--birth-date", "1815",
                 "--death-date", "1880"),                             # 3
                ("Hannah Bate", "--birth-date", "1818"),              # 4
                ("Ann Hadley", "--birth-date", "Mar 1865",
                 "--birth-place", "Sedgley"),                         # 5
                ("Thomas Hadley", "--baptism-date", "2 Feb 1867",
                 "--burial-date", "1867"),                            # 6
                ("Lucy Hadley",),                                     # 7
                ("John Kelly",),                                      # 8
                ("Emma Bate",),                                       # 9
                ("George Price",)]:                                   # 10
            self.ok("add", *argv)
        self.ok("parents", "1", "--father", "3", "--mother", "4")
        self.ok("marriage", "--husband", "1", "--wife", "2",
                "--date", "25 Dec 1863", "--place", "St Mary, Sedgley")
        for child in ("7", "6", "5"):
            self.ok("parents", child, "--father", "1", "--mother", "2")
        self.ok("marriage", "--husband", "8", "--wife", "5",
                "--date", "1885", "--place", "Dudley")
        self.ok("marriage", "--husband", "10", "--wife", "5",
                "--date", "1880")
        for title in ("1851 census of Sedgley", "All Saints baptism register",
                      "St Mary marriage register"):
            self.ok("source", "add", title)
        for argv in [
                ("1", "birth", "--source", "1", "--ref",
                 "HO 107/2029 folio 112 page 14", "--date", "about 1842"),
                ("1", "baptism", "--source", "2", "--ref", "entry 312"),
                ("1", "parents", "--source", "2", "--ref", "entry 312"),
                ("1", "birth", "--source", "2", "--ref", "entry 312"),
                ("2", "birth", "--source", "1", "--ref",
                 "HO 107/2029 folio 118 page 3"),
                ("1", "marriage", "--spouse", "2", "--source", "3", "--ref",
                 "entry 41"),
                ("5", "marriage", "--spouse", "8", "--source", "3", "--ref",
                 "entry 210")]:
            self.ok("cite", *argv)

    SHEET = (
        "Husband  William Hadley (1)  abt 1842\u20131868\n"
        "  Born      about 1842  Sedgley              [1, 2]\n"
        "  Baptised  6 Mar 1842  All Saints, Sedgley  [2]\n"
        "  Died      9 Aug 1868  Bradford, Yorkshire\n"
        "  Buried    not recorded\n"
        "  Father    William Hadley (3)  1815\u20131880    [2]\n"
        "  Mother    Hannah Bate (4)  b. 1818         [2]\n"
        "\n"
        "Wife  Mary Ann Round (2)  b. abt 1843\n"
        "  Born      about 1843  Coseley, Staffordshire  [3]\n"
        "  Baptised  not recorded\n"
        "  Died      not recorded\n"
        "  Buried    not recorded\n"
        "  Father    not recorded\n"
        "  Mother    not recorded\n"
        "\n"
        "Married  25 Dec 1863  St Mary, Sedgley  [4]\n"
        "\n"
        "Children\n"
        "  1  Ann Hadley (5)  b. 1865\n"
        "       Born     Mar 1865  Sedgley\n"
        "       Died     not recorded\n"
        "       Married  George Price (10)  1880\n"
        "       Married  John Kelly (8)  1885  Dudley  [5]\n"
        "  2  Thomas Hadley (6)  bap 1867\u2013bur 1867\n"
        "       Baptised  2 Feb 1867\n"
        "       Buried    1867\n"
        "  3  Lucy Hadley (7)\n"
        "       Born  not recorded\n"
        "       Died  not recorded\n"
        "\n"
        "Sources\n"
        "  [1]  1851 census of Sedgley, HO 107/2029 folio 112 page 14\n"
        "  [2]  All Saints baptism register, entry 312\n"
        "  [3]  1851 census of Sedgley, HO 107/2029 folio 118 page 3\n"
        "  [4]  St Mary marriage register, entry 41\n"
        "  [5]  St Mary marriage register, entry 210\n")

    def test_sheet_for_a_couple(self):
        self.assertEqual(self.ok("family", "1"), self.SHEET)
        # Either of the couple gives the same sheet, husband first.
        self.assertEqual(self.ok("family", "mary", "ann", "round"),
                         self.SHEET)

    def test_choosing_between_families(self):
        self.ok("marriage", "--husband", "1", "--wife", "9")
        out = self.ok("family", "1")
        self.assertEqual(out,
                         "William Hadley (1) has more than one family. Choose "
                         "one with --spouse, e.g. kindred family 1 --spouse "
                         "2\n\n"
                         "2  Mary Ann Round  b. abt 1843  m. 1863\n"
                         "9  Emma Bate                    married\n")
        self.assertEqual(
            self.ok("family", "1", "--spouse", "2"), self.SHEET.replace(
                "  Born      about 1842  Sedgley              [1, 2]\n"
                "  Baptised  6 Mar 1842  All Saints, Sedgley  [2]\n"
                "  Died      9 Aug 1868  Bradford, Yorkshire\n"
                "  Buried    not recorded\n"
                "  Father    William Hadley (3)  1815\u20131880    [2]\n"
                "  Mother    Hannah Bate (4)  b. 1818         [2]\n",
                "  Born          about 1842  Sedgley               [1, 2]\n"
                "  Baptised      6 Mar 1842  All Saints, Sedgley   [2]\n"
                "  Died          9 Aug 1868  Bradford, Yorkshire\n"
                "  Buried        not recorded\n"
                "  Father        William Hadley (3)  1815\u20131880     [2]\n"
                "  Mother        Hannah Bate (4)  b. 1818          [2]\n"
                "  Also married  Emma Bate (9)  date not recorded\n"))
        out = self.ok("family", "1", "--spouse", "9")
        self.assertTrue(out.startswith("Husband  William Hadley (1)"))
        self.assertIn("  Also married  Mary Ann Round (2)  1863         [3]\n",
                      out)
        # The marriage is recorded, though not when or where.
        self.assertIn("\nMarried  date and place not recorded\n", out)

    def test_parents_who_did_not_marry(self):
        self.ok("add", "Mary Kelly")                                  # 11
        self.ok("parents", "11", "--father", "10", "--mother", "7")
        out = self.ok("family", "7")
        self.assertTrue(out.startswith(
            "Father  George Price (10)\n"
            "  Born          not recorded\n"))
        self.assertIn("  Also married  Ann Hadley (5)  1880\n\n", out)
        self.assertIn("\nMother  Lucy Hadley (7)\n", out)
        self.assertIn("\nNo marriage recorded\n\nChildren\n"
                      "  1  Mary Kelly (11)\n", out)
        self.assertNotIn("Sources", out)

    def test_couple_without_children(self):
        out = self.ok("family", "5", "--spouse", "10")
        self.assertIn("\nMarried  1880\n\nNo children recorded\n", out)
        self.assertIn("  Also married  John Kelly (8)  1885               "
                      "[1]\n", out)
        self.assertTrue(out.endswith(
            "Sources\n  [1]  St Mary marriage register, entry 210\n"))
        out = self.ok("family", "5", "--spouse", "8")
        self.assertIn("\nMarried  1885  Dudley  [1]\n\nNo children "
                      "recorded\n", out)
        self.assertIn("  [1]  St Mary marriage register, entry 210\n", out)

    def test_other_families_of_each_of_the_couple(self):
        self.ok("marriage", "--husband", "1", "--wife", "9", "--date",
                "10 May 1866")
        self.ok("add", "Samuel Jones")                                # 11
        self.ok("add", "Jane Jones", "--birth-date", "1870")          # 12
        self.ok("add", "Sam Round", "--birth-date", "1872")           # 13
        self.ok("parents", "12", "--father", "11", "--mother", "2")
        self.ok("parents", "13", "--mother", "2")
        out = self.ok("family", "1", "--spouse", "2")
        self.assertIn("  Mother        Hannah Bate (4)  b. 1818         [2]\n"
                      "  Also married  Emma Bate (9)  1866\n\n", out)
        self.assertIn(
            "  Mother        not recorded\n"
            "  Other family  Samuel Jones (11)  no marriage recorded\n"
            "  Other family  father not recorded\n\n", out)
        # Their children aren't the couple's.
        self.assertNotIn("Jane Jones", out)
        self.assertNotIn("Sam Round", out)

    def test_no_family_or_the_wrong_one(self):
        self.assertIn("No husband, wife or other parent of a child is "
                      "recorded for Lucy Hadley (7).",
                      self.fails("family", "7"))
        self.assertIn("John Kelly (8) isn't recorded as the husband or wife "
                      "of William Hadley (1)",
                      self.fails("family", "1", "--spouse", "8"))
        self.assertIn("no person 99", self.fails("family", "1", "--spouse",
                                                 "99"))


class MarriageTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "1815",
                 "--death-date", "1880"),                             # 1
                ("Mary Ann Round", "--birth-date", "about 1818",
                 "--death-date", "1870"),                             # 2
                ("Emma Bate", "--birth-date", "1840"),                # 3
                ("William Hadley", "--birth-date", "1864"),           # 4
                ("Ann Hadley", "--birth-date", "Mar 1866"),           # 5
                ("Thomas Hadley", "--birth-date", "1875"),            # 6
                ("Sarah Hadley", "--birth-date", "1877"),             # 7
                ("Jane Cox",),                                        # 8
                ("John Hadley", "--birth-date", "1850"),              # 9
                ("Lucy Hadley", "--birth-date", "1852")]:             # 10
            self.ok("add", *argv)

    def test_husbands_page_shows_each_wife_with_her_children(self):
        for child, mother in [("7", "3"), ("5", "2"), ("4", "2"), ("6", "3"),
                              ("9", "8")]:
            self.ok("parents", child, "--father", "1", "--mother", mother)
        self.ok("parents", "10", "--father", "1")
        # Entered out of order; shown by marriage date.
        self.ok("marriage", "--husband", "1", "--wife", "3", "--date", "1874")
        out = self.ok("marriage", "--husband", "1", "--wife", "2",
                      "--date", "25 Dec 1863", "--place", "Sedgley")

        page = self.ok("show", "1")
        self.assertEqual(out, "Recorded the marriage of William Hadley (1) "
                              "and Mary Ann Round (2).\n\n" + page)
        self.assertEqual(page,
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born  1815\n"
                         "  Died  1880\n"
                         "\n"
                         "Wife  2  Mary Ann Round  abt 1818–1870\n"
                         "  Married  25 Dec 1863  Sedgley\n"
                         "  Children\n"
                         "    4  William Hadley  b. 1864\n"
                         "    5  Ann Hadley      b. 1866\n"
                         "\n"
                         "Wife  3  Emma Bate  b. 1840\n"
                         "  Married  1874\n"
                         "  Children\n"
                         "    6  Thomas Hadley  b. 1875\n"
                         "    7  Sarah Hadley   b. 1877\n"
                         "\n"
                         "Mother  8  Jane Cox\n"
                         "  No marriage recorded\n"
                         "  Children\n"
                         "    9  John Hadley  b. 1850\n"
                         "\n"
                         "Mother not recorded\n"
                         "  Children\n"
                         "    10  Lucy Hadley  b. 1852\n")

    def test_wifes_page_shows_her_husband_and_their_children(self):
        self.ok("parents", "4", "--father", "1", "--mother", "2")
        self.ok("parents", "5", "--mother", "2")
        self.ok("marriage", "--husband", "1", "--wife", "2",
                "--date", "25 Dec 1863", "--place", "Sedgley")
        self.assertTrue(self.ok("show", "2").endswith(
            "\n"
            "Husband  1  William Hadley  1815–1880\n"
            "  Married  25 Dec 1863  Sedgley\n"
            "  Children\n"
            "    4  William Hadley  b. 1864\n"
            "\n"
            "Father not recorded\n"
            "  Children\n"
            "    5  Ann Hadley  b. 1866\n"))

    def test_marriage_without_children_date_or_place(self):
        self.ok("marriage", "--husband", "1", "--wife", "3")
        self.assertTrue(self.ok("show", "3").endswith(
            "\nHusband  1  William Hadley  1815–1880\n  Married\n"))

    def test_undated_marriages_come_after_dated_ones(self):
        self.ok("marriage", "--husband", "1", "--wife", "8")
        self.ok("marriage", "--husband", "1", "--wife", "3", "--date", "1874")
        page = self.ok("show", "1")
        self.assertLess(page.index("Emma Bate"), page.index("Jane Cox"))

    def test_changing_the_date_or_place(self):
        self.ok("marriage", "--husband", "1", "--wife", "2", "--date", "1863")
        out = self.ok("marriage", "--husband", "1", "--wife", "2",
                      "--date", "25 dec 1863", "--place", "Sedgley")
        self.assertTrue(out.startswith(
            "Changed the date of the marriage of William Hadley (1) and "
            "Mary Ann Round (2) from 1863 to 25 Dec 1863.\n"
            "Added the place of the marriage of William Hadley (1) and "
            "Mary Ann Round (2): Sedgley.\n\n"))
        # Leaving one out keeps it.
        out = self.ok("marriage", "--husband", "1", "--wife", "2",
                      "--place", "Sedgley, Staffordshire")
        self.assertIn("  Married  25 Dec 1863  Sedgley, Staffordshire\n", out)
        out = self.ok("marriage", "--husband", "1", "--wife", "2")
        self.assertTrue(out.startswith(
            "Nothing changed: the marriage of William Hadley (1) and "
            "Mary Ann Round (2) was already recorded like this.\n"))

    def test_bad_date_records_nothing(self):
        err = self.fails("marriage", "--husband", "1", "--wife", "2",
                         "--date", "25/12/1863")
        self.assertIn("Marriage date:", err)
        self.assertNotIn("Married", self.ok("show", "1"))

    def test_refuses_impossible_marriages(self):
        self.ok("parents", "4", "--father", "1", "--mother", "2")
        self.ok("marriage", "--husband", "6", "--wife", "3")
        cases = [
            (("marriage", "--husband", "1", "--wife", "1"),
             "William Hadley (1) can't marry themselves."),
            (("marriage", "--husband", "5", "--wife", "99"),
             "There is no person 99."),
            (("marriage", "--husband", "2", "--wife", "7"),
             "Mary Ann Round (2) is recorded as the mother of "
             "William Hadley (4), so can't be a husband."),
            (("marriage", "--husband", "9", "--wife", "1"),
             "William Hadley (1) is recorded as the father of "
             "William Hadley (4), so can't be a wife."),
            (("marriage", "--husband", "3", "--wife", "7"),
             "Emma Bate (3) is recorded as the wife of Thomas Hadley (6), "
             "so can't be a husband."),
            (("parents", "5", "--father", "3"),
             "Emma Bate (3) is recorded as the wife of Thomas Hadley (6), "
             "so can't be a father."),
            (("parents", "5", "--mother", "6"),
             "Thomas Hadley (6) is recorded as the husband of Emma Bate (3), "
             "so can't be a mother."),
        ]
        for argv, message in cases:
            self.assertIn(message, self.fails(*argv), argv)
        self.assertNotIn("Husband", self.ok("show", "7"))
        self.assertNotIn("Parents", self.ok("show", "5"))


class CorrectionTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("Joseph Hadley", "--birth-date", "1845",
                 "--death-date", "1900", "--death-place", "Leeds"),   # 1
                ("Ann Round", "--birth-date", "1820"),                # 2
                ("Edith Annie Parkes", "--birth-date", "1871"),       # 3
                ("Enoch Stokes",),                                    # 4
                ("Martha Parkes",),                                   # 5
                ("Honora Sullivan", "--birth-date", "abt 1830"),      # 6
                ("Honora Sullivan",)]:                                # 7
            self.ok("add", *argv)

    def test_edit_name_dates_and_places(self):
        out = self.ok("edit", "1", "--name", "Joseph  Hadley Jr",
                      "--birth-date", "3 mar 1845", "--birth-place", "Sedgley",
                      "--death-date", "bef 1901", "--clear", "death-place")
        page = self.ok("show", "1")
        self.assertEqual(out,
                         "Changed the name from Joseph Hadley to "
                         "Joseph Hadley Jr.\n"
                         "Changed the birth date from 1845 to 3 Mar 1845.\n"
                         "Added the birth place: Sedgley.\n"
                         "Changed the death date from 1900 to before 1901.\n"
                         "Removed the death place: Leeds.\n"
                         "\n" + page)
        self.assertTrue(page.startswith(
            "Joseph Hadley Jr\n"
            "Person 1\n"
            "\n"
            "  Born  3 Mar 1845   Sedgley\n"
            "  Died  before 1901\n"))

    def test_edit_keeps_what_is_not_given(self):
        self.ok("edit", "1", "--death-place", "Leeds, Yorkshire")
        self.assertIn("  Died  1900  Leeds, Yorkshire\n", self.ok("show", "1"))
        self.assertIn("  Born  1845\n", self.ok("show", "1"))

    def test_clearing_everything_about_a_death(self):
        self.ok("edit", "1", "--clear", "death-date", "--clear", "death-place")
        self.assertNotIn("Died", self.ok("show", "1"))
        self.ok("edit", "1", "--clear", "birth-date")
        self.assertIn("No birth, baptism, death or burial recorded.", self.ok("show", "1"))

    def test_edit_sorts_by_the_new_birth_date(self):
        self.ok("edit", "7", "--birth-date", "1820")
        self.assertLess(self.ok("list").index("7  Honora"),
                        self.ok("list").index("6  Honora"))

    def test_edit_with_nothing_changed(self):
        out = self.ok("edit", "1", "--birth-date", "1845")
        self.assertTrue(out.startswith(
            "Nothing changed: Joseph Hadley (1) was already recorded like "
            "this.\n"))

    def test_edit_refusals(self):
        cases = [
            (("edit", "1"), "Give what to change"),
            (("edit", "1", "--name", "  "), "The name is empty."),
            (("edit", "1", "--birth-date", ""),
             "The birth date is empty. To remove it, use --clear birth-date."),
            (("edit", "1", "--death-place", "Leeds", "--clear", "death-place"),
             "--death-place and --clear death-place can't go together."),
            (("edit", "1", "--birth-date", "3/3/1845"),
             "Birth date: \"3/3/1845\": write the month as a word"),
            (("edit", "99", "--name", "X"), "There is no person 99."),
        ]
        for argv, message in cases:
            self.assertIn(message, self.fails(*argv), argv)
        self.assertIn("  Born  1845\n", self.ok("show", "1"))

    def test_remove_a_parent(self):
        self.ok("parents", "3", "--father", "4", "--mother", "5")
        out = self.ok("parents", "3", "--remove-father")
        self.assertTrue(out.startswith("Removed father Enoch Stokes (4).\n\n"))
        page = self.ok("show", "3")
        self.assertIn("Mother  5  Martha Parkes", page)
        self.assertNotIn("Father", page)
        self.assertNotIn("Edith", self.ok("show", "4"))

    def test_remove_and_replace_parents_together(self):
        self.ok("parents", "3", "--father", "4")
        out = self.ok("parents", "3", "--remove-father", "--mother", "5")
        self.assertTrue(out.startswith("Removed father Enoch Stokes (4).\n"))
        self.assertIn("Parents\n  Mother  5  Martha Parkes\n", out)

    def test_remove_parent_refusals(self):
        self.assertIn("Edith Annie Parkes (3) has no father recorded.",
                      self.fails("parents", "3", "--remove-father"))
        self.assertIn("--father and --remove-father can't go together.",
                      self.fails("parents", "3", "--father", "4",
                                 "--remove-father"))

    def test_marriage_to_an_ancestor_is_refused(self):
        self.ok("parents", "1", "--mother", "2")
        self.ok("parents", "3", "--father", "1")
        self.assertIn(
            "Joseph Hadley (1) is a descendant of Ann Round (2), so they "
            "can't be married.",
            self.fails("marriage", "--husband", "1", "--wife", "2"))
        self.assertIn(
            "Edith Annie Parkes (3) is a descendant of Joseph Hadley (1), so "
            "they can't be married.",
            self.fails("marriage", "--husband", "1", "--wife", "3"))

    def test_remove_a_marriage(self):
        self.ok("marriage", "--husband", "1", "--wife", "2", "--date", "1863")
        out = self.ok("marriage", "--husband", "1", "--wife", "2", "--remove")
        self.assertTrue(out.startswith(
            "Removed the marriage of Joseph Hadley (1) and Ann Round (2).\n"))
        self.assertNotIn("Wife", self.ok("show", "1"))
        self.assertNotIn("Husband", self.ok("show", "2"))
        self.assertIn("No marriage of Joseph Hadley (1) and Ann Round (2) is "
                      "recorded.",
                      self.fails("marriage", "--husband", "1", "--wife", "2",
                                 "--remove"))

    def test_clear_a_marriage_date_or_place(self):
        self.ok("marriage", "--husband", "1", "--wife", "2", "--date", "1863",
                "--place", "Sedgley")
        out = self.ok("marriage", "--husband", "1", "--wife", "2",
                      "--clear", "place")
        self.assertTrue(out.startswith(
            "Removed the place of the marriage of Joseph Hadley (1) and "
            "Ann Round (2): Sedgley.\n"))
        self.assertIn("  Married  1863\n", out)
        self.ok("marriage", "--husband", "1", "--wife", "2", "--clear", "date")
        self.assertIn("  Married\n", self.ok("show", "1"))

    def test_marriage_correction_refusals(self):
        cases = [
            (("marriage", "--husband", "1", "--wife", "2", "--clear", "date"),
             "is recorded, so there is nothing to clear."),
            (("marriage", "--husband", "1", "--wife", "2", "--remove",
              "--date", "1863"),
             "--remove can't go with --date, --place or --clear."),
            (("marriage", "--husband", "1", "--wife", "2", "--date", "1863",
              "--clear", "date"),
             "--date and --clear date can't go together."),
            (("marriage", "--husband", "1", "--wife", "2", "--place", " "),
             "The place is empty. To remove it, use --clear place."),
        ]
        for argv, message in cases:
            self.assertIn(message, self.fails(*argv), argv)
        self.assertNotIn("Wife", self.ok("show", "1"))

    def test_remove_a_person_after_confirming(self):
        self.ok("parents", "7", "--mother", "5")
        self.ok("marriage", "--husband", "4", "--wife", "7")
        out = self.ok("remove", "7", answer="y\n")
        self.assertIn("Honora Sullivan\nPerson 7\n", out)
        self.assertIn("The people above stay; only their links to "
                      "Honora Sullivan are removed.\n", out)
        self.assertTrue(out.endswith(
            "Remove Honora Sullivan (7)? [y/N] Removed Honora Sullivan (7).\n"))
        self.assertIn("There is no person 7.", self.fails("show", "7"))
        self.assertNotIn("Honora", self.ok("show", "4"))
        self.assertNotIn("Honora", self.ok("show", "5"))
        self.assertIn("6  Honora Sullivan", self.ok("list"))

    def test_remove_without_confirming_removes_nothing(self):
        for answer in ("n\n", "\n", "", "maybe\n"):
            out = self.ok("remove", "7", answer=answer)
            self.assertTrue(out.endswith("Nothing removed.\n"), answer)
        self.assertIn("Honora Sullivan", self.ok("show", "7"))

    def test_remove_with_yes_does_not_ask(self):
        out = self.ok("remove", "7", "--yes")
        self.assertNotIn("[y/N]", out)
        self.assertTrue(out.endswith("Removed Honora Sullivan (7).\n"))

    def test_removed_numbers_are_not_reused(self):
        self.ok("remove", "7", "--yes")
        self.assertTrue(self.ok("add", "Honora Sullivan").startswith(
            "Added person 8."))
        self.assertIn("There is no person 7.", self.fails("show", "7"))
        self.assertIn("There is no person 99.",
                      self.fails("remove", "99", "--yes"))


class BaptismAndBurialTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")

    def test_page_shows_baptism_and_burial_beside_birth_and_death(self):
        out = self.ok("add", "William Hadley", "--birth-date", "about 1842",
                      "--baptism-date", "6 mar 1842",
                      "--baptism-place", "All Saints, Sedgley",
                      "--death-date", "Jan 1890",
                      "--burial-date", "12 Jan 1890",
                      "--burial-place", "All Saints, Sedgley")
        self.assertEqual(out, "Added person 1.\n\n" + self.ok("show", "1"))
        self.assertEqual(self.ok("show", "1"),
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born      about 1842\n"
                         "  Baptised  6 Mar 1842   All Saints, Sedgley\n"
                         "  Died      Jan 1890\n"
                         "  Buried    12 Jan 1890  All Saints, Sedgley\n")

    def test_list_falls_back_on_baptism_and_burial_years(self):
        for argv in [
                ("John Hadley", "--baptism-date", "4 Jun 1815",
                 "--burial-date", "abt 1880"),                         # 1
                ("William Hadley", "--birth-date", "about 1842",
                 "--baptism-date", "6 Mar 1842",
                 "--burial-date", "12 Jan 1890"),                      # 2
                ("Mary Hadley", "--birth-date", "1844",
                 "--death-date", "1850", "--burial-date", "1851"),    # 3
                ("Ann Hadley", "--baptism-date", "1843"),              # 4
                ("Sarah Hadley", "--birth-place", "Sedgley",
                 "--baptism-date", "1846"),                            # 5
                ("Jane Hadley", "--burial-place", "Sedgley")]:         # 6
            self.ok("add", *argv)
        self.assertEqual(self.ok("list"),
                         "   Name            Born      Died\n"
                         "1  John Hadley     bap 1815  bur abt 1880\n"
                         "2  William Hadley  abt 1842  bur 1890\n"
                         "4  Ann Hadley      bap 1843\n"
                         "3  Mary Hadley     1844      1850\n"
                         "5  Sarah Hadley    bap 1846\n"
                         "6  Jane Hadley\n")

    def test_relatives_years_fall_back_too(self):
        self.ok("add", "John Hadley", "--baptism-date", "1815",
                "--burial-date", "1880")
        self.ok("add", "Ann Hadley", "--baptism-date", "1843")
        self.ok("add", "Mary Hadley", "--birth-date", "1844",
                "--burial-date", "1850")
        self.ok("add", "Jane Hadley", "--burial-date", "1841")
        for child in ("2", "3", "4"):
            self.ok("parents", child, "--father", "1")
        self.assertIn("Father  1  John Hadley  bap 1815–bur 1880\n",
                      self.ok("show", "2"))
        self.assertTrue(self.ok("show", "1").endswith(
            "  Children\n"
            "    2  Ann Hadley   bap 1843\n"
            "    3  Mary Hadley  1844–bur 1850\n"
            "    4  Jane Hadley  bur 1841\n"))

    def test_edit_and_clear_baptism_and_burial(self):
        self.ok("add", "William Hadley", "--baptism-date", "1842",
                "--burial-place", "Sedgley")
        out = self.ok("edit", "1", "--baptism-date", "6 Mar 1842",
                      "--baptism-place", "All Saints, Sedgley",
                      "--clear", "burial-place")
        self.assertTrue(out.startswith(
            "Changed the baptism date from 1842 to 6 Mar 1842.\n"
            "Added the baptism place: All Saints, Sedgley.\n"
            "Removed the burial place: Sedgley.\n\n"))
        self.assertNotIn("Buried", out)
        self.assertIn("Burial date:",
                      self.fails("edit", "1", "--burial-date", "12/1/1890"))


class FindTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("Seán O’Donovan", "--birth-date", "abt 1820",
                 "--birth-place", "Castlehaven, Co. Cork",
                 "--burial-date", "1890", "--burial-place", "Castlehaven"),  # 1
                ("Máire Ní Shúilleabháin", "--baptism-date", "1822",
                 "--baptism-place", "Castletownshend"),                     # 2
                ("Harold Hadley", "--birth-date", "1901"),                  # 3
                ("Harold James Hadley", "--birth-date", "1930"),            # 4
                ("William Hadley", "--death-place", "Castlehaven"),         # 5
                ("Sean Hadley", "--birth-date", "1899"),                    # 6
                ("Ann Chadley",)]:                                          # 7
            self.ok("add", *argv)
        self.ok("marriage", "--husband", "1", "--wife", "2",
                "--date", "1845", "--place", "St Barrahane, Castlehaven")

    def test_find_by_part_of_a_name(self):
        self.assertEqual(self.ok("find", "hadley"),
                         "   Name                 Born  Died\n"
                         "7  Ann Chadley\n"
                         "6  Sean Hadley          1899\n"
                         "3  Harold Hadley        1901\n"
                         "4  Harold James Hadley  1930\n"
                         "5  William Hadley\n")

    def test_find_ignores_accents_and_apostrophes(self):
        self.assertEqual(self.ok("find", "sean"),
                         "   Name            Born      Died\n"
                         "6  Sean Hadley     1899\n"
                         "1  Seán O’Donovan  abt 1820  bur 1890\n")
        self.assertIn("1  Seán O’Donovan", self.ok("find", "o'donovan"))
        self.assertIn("2  Máire", self.ok("find", "maire", "shuilleabhain"))

    def test_find_needs_every_word(self):
        self.assertEqual(self.ok("find", "harold", "hadley"),
                         "   Name                 Born  Died\n"
                         "3  Harold Hadley        1901\n"
                         "4  Harold James Hadley  1930\n")
        self.assertEqual(self.ok("find", "harold sean"),
                         "No one's name matches \"harold sean\".\n")

    def test_find_by_place(self):
        self.assertEqual(
            self.ok("find", "--place", "castlehaven"),
            "   Name                    Event    Date        Place\n"
            "5  William Hadley          Died                 Castlehaven\n"
            "1  Seán O’Donovan          Born     about 1820  "
            "Castlehaven, Co. Cork\n"
            "1  Seán O’Donovan          Married  1845        "
            "St Barrahane, Castlehaven\n"
            "1  Seán O’Donovan          Buried   1890        Castlehaven\n"
            "2  Máire Ní Shúilleabháin  Married  1845        "
            "St Barrahane, Castlehaven\n")
        self.assertIn("Baptised  1822  Castletownshend",
                      self.ok("find", "--place", "castletown"))
        self.assertEqual(self.ok("find", "--place", "dublin"),
                         "Nothing is recorded at a place matching "
                         "\"dublin\".\n")

    def test_find_needs_something_to_look_for(self):
        self.assertIn("Give some letters or numbers to look for.",
                      self.fails("find", "'"))

    def test_show_by_name(self):
        self.assertEqual(self.ok("show", "harold", "james"),
                         self.ok("show", "4"))
        self.assertEqual(self.ok("show", "o'donovan"), self.ok("show", "1"))

    def test_show_prefers_the_exact_name(self):
        self.assertEqual(self.ok("show", "Harold Hadley"), self.ok("show", "3"))

    def test_show_lists_several_matches(self):
        self.assertEqual(self.ok("show", "harold"),
                         "2 people match \"harold\". Choose one by number, "
                         "e.g. kindred show 3\n"
                         "\n"
                         "   Name                 Born  Died\n"
                         "3  Harold Hadley        1901\n"
                         "4  Harold James Hadley  1930\n")

    def test_show_two_people_with_the_same_name(self):
        self.ok("add", "Harold Hadley", "--birth-date", "1950")
        self.assertTrue(self.ok("show", "harold hadley").startswith(
            "3 people match \"harold hadley\"."))

    def test_show_no_match(self):
        self.assertIn("No one's name matches \"nobody\".",
                      self.fails("show", "nobody"))


class QuarterDateTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")

    def test_quarter_is_shown_listed_and_sorted_as_its_year(self):
        out = self.ok("add", "Ellen Whitehouse", "--birth-date", "Q3 1870",
                      "--birth-place", "Tipton")
        self.assertIn("  Born  Sep quarter 1870  Tipton\n", out)
        self.ok("add", "Thomas Whitehouse", "--birth-date", "Aug 1870")
        self.ok("add", "Sarah Whitehouse", "--birth-date", "Jun 1870")
        self.ok("add", "Jane Whitehouse", "--birth-date", "1870")
        self.assertEqual(self.ok("list"),
                         "   Name               Born  Died\n"
                         "4  Jane Whitehouse    1870\n"
                         "3  Sarah Whitehouse   1870\n"
                         "1  Ellen Whitehouse   1870\n"
                         "2  Thomas Whitehouse  1870\n")

    def test_quarter_in_edits_and_sources(self):
        self.ok("add", "Ellen Whitehouse", "--birth-date",
                "between Jul 1870 and Sep 1870")
        out = self.ok("edit", "1", "--birth-date", "sep qtr 1870")
        self.assertIn("Changed the birth date from between Jul 1870 and Sep "
                      "1870 to Sep quarter 1870.", out)
        self.ok("source", "add", "Birth index")
        out = self.ok("cite", "1", "birth", "--source", "1",
                      "--ref", "Dudley 6c 512", "--date", "1870 Q3",
                      "--believe", "date")
        self.assertIn("      Source 1  Sep quarter 1870 \u2713  Birth index, "
                      "Dudley 6c 512\n", out)
        self.assertIn("Ellen Whitehouse  Born  Sep quarter 1870",
                      self.ok("source", "show", "1"))

    def test_quarter_must_end_a_quarter(self):
        self.assertIn("Mar, Jun, Sep or Dec",
                      self.fails("add", "Ellen Whitehouse", "--birth-date",
                                 "Aug quarter 1870"))


class SourceTest(KindredTestCase):

    CENSUS_REF = "HO 107/2029 folio 112 page 14"

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "about 1842",
                 "--birth-place", "Sedgley", "--baptism-date", "6 Mar 1842",
                 "--baptism-place", "All Saints, Sedgley"),            # 1
                ("Mary Ann Round", "--birth-date", "about 1818"),       # 2
                ("William Hadley", "--birth-date", "1815"),             # 3
                ("Emma Bate",)]:                                        # 4
            self.ok("add", *argv)
        self.ok("marriage", "--husband", "3", "--wife", "2",
                "--date", "25 Dec 1863", "--place", "Sedgley")
        for title in ("1851 census of Sedgley",                         # 1
                      "All Saints baptism register",                    # 2
                      "St Giles marriage register"):                    # 3
            self.ok("source", "add", title)

    def test_add_a_source(self):
        self.assertEqual(self.ok("source", "add", "  Hadley  family Bible "),
                         "Added source 4.\n\n"
                         "Hadley family Bible\n"
                         "Source 4\n"
                         "\n"
                         "  Not cited for anything yet.\n")

    def test_page_shows_the_sources_each_fact_rests_on(self):
        out = self.ok("cite", "1", "birth", "--source", "1",
                      "--ref", self.CENSUS_REF, "--date", "abt 1843",
                      "--place", "Sedgley, Staffordshire")
        self.ok("cite", "1", "baptism", "--source", "2", "--ref", "entry 312",
                "--date", "6 Mar 1842", "--place", "All Saints, Sedgley")
        self.ok("cite", "1", "birth", "--source", "2", "--ref", "entry 312")
        self.assertTrue(out.startswith(
            "Cited source 1 (1851 census of Sedgley) for the birth of "
            "William Hadley (1).\n\n"))
        self.assertEqual(self.ok("show", "1"),
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born          about 1842  Sedgley\n"
                         "      Source 1  about 1843  Sedgley, Staffordshire"
                         "  1851 census of Sedgley, "
                         "HO 107/2029 folio 112 page 14\n"
                         "      Source 2                                    "
                         "  All Saints baptism register, entry 312\n"
                         "  Baptised      6 Mar 1842  All Saints, Sedgley\n"
                         "      Source 2  6 Mar 1842  All Saints, Sedgley   "
                         "  All Saints baptism register, entry 312\n")

    def test_a_reference_can_be_left_out(self):
        self.ok("cite", "2", "birth", "--source", "1", "--date", "1818")
        self.assertIn("  Born          about 1818\n"
                      "      Source 1  1818        1851 census of Sedgley\n",
                      self.ok("show", "2"))

    def test_one_source_for_many_people(self):
        for person in ("2", "1"):
            self.ok("cite", person, "birth", "--source", "1",
                    "--ref", self.CENSUS_REF)
        self.ok("cite", "3", "marriage", "--source", "3", "--ref", "entry 41")
        self.assertEqual(self.ok("source", "show", "1"),
                         "1851 census of Sedgley\n"
                         "Source 1\n"
                         "\n"
                         "  1  William Hadley  Born  " + self.CENSUS_REF + "\n"
                         "  2  Mary Ann Round  Born  " + self.CENSUS_REF + "\n")
        self.assertEqual(self.ok("source", "list"),
                         "   Title                        Cited\n"
                         "1  1851 census of Sedgley           2\n"
                         "2  All Saints baptism register      0\n"
                         "3  St Giles marriage register       1\n")

    def test_marriage_source_shows_on_both_spouses_pages(self):
        self.ok("cite", "2", "marriage", "--source", "3", "--ref", "entry 41")
        for person in ("2", "3"):
            self.assertIn("  Married       25 Dec 1863  Sedgley\n"
                          "      Source 3                        St Giles "
                          "marriage register, entry 41\n",
                          self.ok("show", person))
        self.assertTrue(self.ok("source", "show", "3").endswith(
            "  3  William Hadley  Married  entry 41\n"
            "  2  Mary Ann Round  Married  entry 41\n"))

    def test_choosing_between_marriages(self):
        self.ok("marriage", "--husband", "3", "--wife", "4", "--date", "1874")
        err = self.fails("cite", "3", "marriage", "--source", "3")
        self.assertIn("2 marriages recorded", err)
        self.assertIn("--spouse NUMBER: Mary Ann Round (2), Emma Bate (4)", err)
        out = self.ok("cite", "3", "marriage", "--spouse", "4",
                      "--source", "3", "--ref", "entry 90")
        self.assertIn("for the marriage of William Hadley (3) and Emma Bate "
                      "(4).", out)
        self.assertIn("  Married       1874\n"
                      "      Source 3        St Giles marriage register, "
                      "entry 90\n", out)
        self.assertNotIn("entry 90", self.ok("show", "2"))

    def test_citing_twice_changes_nothing(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        out = self.ok("cite", "1", "birth", "--source", "1",
                      "--ref", "HO 107/2029  folio 112 page 14")
        self.assertTrue(out.startswith("Nothing changed: source 1"))
        self.assertEqual(out.count("Source 1"), 1)

    def test_cite_refusals(self):
        for argv, message in [
                (("1", "death", "--source", "1"),
                 "No death is recorded for William Hadley (1)"),
                (("4", "marriage", "--source", "3"),
                 "No marriage is recorded for Emma Bate (4)."),
                (("3", "marriage", "--spouse", "4", "--source", "3"),
                 "No marriage of William Hadley (3) and Emma Bate (4)"),
                (("1", "birth", "--spouse", "2", "--source", "1"),
                 "--spouse only goes with a marriage"),
                (("1", "birth", "--source", "9"), "There is no source 9."),
                (("9", "birth", "--source", "1"), "There is no person 9."),
                (("1", "birth", "--source", "1", "--ref", " "),
                 "The reference is empty.")]:
            with self.subTest(argv):
                self.assertIn(message, self.fails("cite", *argv))
        self.assertNotIn("Source", self.ok("show", "1"))

    def test_removing_a_citation(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        self.ok("cite", "1", "birth", "--source", "1", "--ref", "wrong page")
        out = self.ok("cite", "1", "birth", "--source", "1",
                      "--ref", "wrong page", "--remove")
        self.assertTrue(out.startswith(
            "Removed the citation of source 1 (1851 census of Sedgley) for "
            "the birth of William Hadley (1).\n"))
        self.assertNotIn("wrong page", out)
        self.assertIn(self.CENSUS_REF, out)

        self.ok("cite", "1", "birth", "--source", "1", "--ref", "page 15")
        out = self.ok("cite", "1", "birth", "--source", "1", "--remove")
        self.assertTrue(out.startswith("Removed the 2 citations of source 1"))
        self.assertNotIn("Source 1", out)
        self.assertIn("Source 1 isn't cited for the birth",
                      self.fails("cite", "1", "birth", "--source", "1",
                                 "--remove"))

    def test_editing_a_fact_keeps_its_sources(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        self.ok("cite", "3", "marriage", "--source", "3")
        out = self.ok("edit", "1", "--birth-date", "Feb 1842",
                      "--clear", "birth-place")
        self.assertIn("  Born          Feb 1842\n      Source 1", out)
        out = self.ok("marriage", "--husband", "3", "--wife", "2",
                      "--date", "1862", "--clear", "place")
        self.assertIn("  Married       1862\n      Source 3", out)

    def test_clearing_a_fact_says_its_citations_go(self):
        self.ok("cite", "2", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        out = self.ok("edit", "2", "--clear", "birth-date")
        self.assertTrue(out.startswith(
            "Removed the birth date: about 1818.\n"
            "Removed the citation of source 1 for the birth: 1851 census of "
            "Sedgley, HO 107/2029 folio 112 page 14.\n"))
        # Recording the birth again doesn't bring the old citation back.
        self.assertNotIn("Source 1", self.ok("edit", "2", "--birth-date",
                                             "1818"))
        self.assertIn("Not cited for anything yet.",
                      self.ok("source", "show", "1"))

    def test_removing_a_marriage_says_its_citations_go(self):
        self.ok("cite", "3", "marriage", "--source", "3", "--ref", "entry 41")
        out = self.ok("marriage", "--husband", "3", "--wife", "2", "--remove")
        self.assertTrue(out.startswith(
            "Removed the marriage of William Hadley (3) and Mary Ann Round "
            "(2).\n"
            "Removed the citation of source 3 for the marriage: St Giles "
            "marriage register, entry 41.\n\n"))
        self.assertIn("Not cited for anything yet.",
                      self.ok("source", "show", "3"))

    def test_removing_a_person_removes_their_citations(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        self.ok("cite", "2", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        self.ok("cite", "3", "marriage", "--source", "3")
        self.ok("remove", "2", "--yes")
        self.assertNotIn("Mary Ann Round", self.ok("source", "show", "1"))
        self.assertIn("William Hadley", self.ok("source", "show", "1"))
        self.assertIn("Not cited for anything yet.",
                      self.ok("source", "show", "3"))

    def test_same_title_is_refused(self):
        err = self.fails("source", "add", "1851 Census of  Sedgley")
        self.assertIn('Source 1 is already called "1851 census of Sedgley"',
                      err)
        self.assertIn("Source 3 is already called",
                      self.fails("source", "edit", "1", "--title",
                                 "St Giles Marriage Register"))
        self.assertIn("The title is empty.",
                      self.fails("source", "add", "  "))

    def test_correcting_a_title(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", self.CENSUS_REF)
        out = self.ok("source", "edit", "1", "--title", "1851 census, Sedgley")
        self.assertTrue(out.startswith(
            "Changed the title from 1851 census of Sedgley to 1851 census, "
            "Sedgley.\n\n1851 census, Sedgley\nSource 1\n"))
        self.assertIn("1851 census, Sedgley, HO 107",
                      self.ok("show", "1"))
        self.assertTrue(self.ok("source", "edit", "1", "--title",
                                "1851 census, Sedgley")
                        .startswith("Nothing changed"))

    def test_remove_a_source_after_confirming(self):
        self.ok("cite", "1", "baptism", "--source", "2", "--ref", "entry 312")
        out = self.ok("source", "remove", "2", answer="n\n")
        self.assertTrue(out.endswith(
            "  1  William Hadley  Baptised  entry 312\n\n"
            "The facts above stay; only their citations of this source are "
            "removed.\n"
            "Remove source 2? [y/N] Nothing removed.\n"))
        self.assertIn("Source 2", self.ok("show", "1"))

        out = self.ok("source", "remove", "2", answer="y\n")
        self.assertTrue(out.endswith(
            "Removed source 2 (All Saints baptism register).\n"))
        page = self.ok("show", "1")
        self.assertIn("  Baptised  6 Mar 1842  All Saints, Sedgley", page)
        self.assertNotIn("Source 2", page)
        self.assertIn("There is no source 2.",
                      self.fails("source", "show", "2"))

    def test_removed_source_numbers_are_not_reused(self):
        self.ok("source", "remove", "3", "--yes")
        self.assertTrue(self.ok("source", "add", "Sedgley rate book")
                        .startswith("Added source 4."))

    def cite_three_censuses(self):
        """Three sources giving different births for William Hadley (1)."""
        self.ok("source", "add", "1861 census of Sedgley")              # 4
        self.ok("source", "add", "Death certificate")                   # 5
        self.ok("cite", "1", "birth", "--source", "1", "--ref",
                self.CENSUS_REF, "--date", "about 1842",
                "--place", "Sedgley, Staffordshire")
        self.ok("cite", "1", "birth", "--source", "4", "--ref", "RG 9/1985",
                "--date", "about 1843", "--place", "Sedgley")
        self.ok("cite", "1", "birth", "--source", "5", "--date", "abt 1841")

    def test_sources_that_disagree_are_shown_side_by_side(self):
        self.cite_three_censuses()
        self.assertEqual(self.ok("show", "1"),
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born          about 1842  Sedgley\n"
                         "      Source 1  about 1842  Sedgley, Staffordshire"
                         "  1851 census of Sedgley, " + self.CENSUS_REF + "\n"
                         "      Source 4  about 1843  Sedgley               "
                         "  1861 census of Sedgley, RG 9/1985\n"
                         "      Source 5  about 1841                        "
                         "  Death certificate\n"
                         "  Baptised      6 Mar 1842  All Saints, Sedgley\n")

    def test_believing_a_source_changes_the_fact_everywhere(self):
        self.ok("parents", "1", "--father", "3", "--mother", "2")
        self.ok("cite", "2", "birth", "--source", "1", "--ref",
                self.CENSUS_REF, "--date", "about 1819")
        self.assertIn("Mother  2  Mary Ann Round  b. abt 1818",
                      self.ok("show", "1"))

        out = self.ok("cite", "2", "birth", "--source", "1", "--believe",
                      "date")
        self.assertEqual(out,
                         "Believed source 1 (1851 census of Sedgley) for the "
                         "date of the birth of Mary Ann Round (2).\n"
                         "Changed the birth date from about 1818 to about "
                         "1819.\n"
                         "\n" + self.ok("show", "2"))
        self.assertIn("  Born          about 1819\n"
                      "      Source 1  about 1819 \u2713  1851 census of "
                      "Sedgley, " + self.CENSUS_REF + "\n", out)
        self.assertIn("Mother  2  Mary Ann Round  b. abt 1819",
                      self.ok("show", "1"))
        self.assertIn("2  Mary Ann Round  abt 1819", self.ok("list"))
        self.assertTrue(self.ok("cite", "2", "birth", "--source", "1",
                                "--believe", "date")
                        .startswith("Nothing changed"))

    def test_date_from_one_source_and_place_from_another(self):
        self.cite_three_censuses()
        out = self.ok("cite", "1", "birth", "--source", "5", "--believe",
                      "date")
        self.assertTrue(out.startswith(
            "Believed source 5 (Death certificate) for the date of the birth "
            "of William Hadley (1).\n"
            "Changed the birth date from about 1842 to about 1841.\n\n"))
        out = self.ok("cite", "1", "birth", "--source", "1", "--believe",
                      "place")
        self.assertTrue(out.startswith(
            "Believed source 1 (1851 census of Sedgley) for the place of the "
            "birth of William Hadley (1).\n"
            "Changed the birth place from Sedgley to Sedgley, "
            "Staffordshire.\n\n"))
        self.assertIn("  Born          about 1841    Sedgley, Staffordshire\n"
                      "      Source 1  about 1842    Sedgley, Staffordshire "
                      "\u2713  1851 census of Sedgley, " + self.CENSUS_REF +
                      "\n"
                      "      Source 4  about 1843    Sedgley                 "
                      "  1861 census of Sedgley, RG 9/1985\n"
                      "      Source 5  about 1841 \u2713                     "
                      "       Death certificate\n", out)

        # Putting back a place no source is believed for keeps the date's.
        out = self.ok("edit", "1", "--birth-place", "Coseley, Staffordshire")
        self.assertTrue(out.startswith(
            "Changed the birth place from Sedgley, Staffordshire to Coseley, "
            "Staffordshire.\n"
            "The birth place no longer follows source 1 (1851 census of "
            "Sedgley), which gives Sedgley, Staffordshire.\n\n"))
        self.assertEqual(out.count("\u2713"), 1)
        self.assertIn("about 1841 \u2713", out)

        out = self.ok("edit", "1", "--birth-date", "Feb 1842")
        self.assertIn("The birth date no longer follows source 5 (Death "
                      "certificate), which gives about 1841.\n", out)
        self.assertNotIn("\u2713", out)

    def test_believing_date_and_place_together_and_another_instead(self):
        self.cite_three_censuses()
        out = self.ok("cite", "1", "birth", "--source", "4",
                      "--believe", "date", "--believe", "place")
        self.assertTrue(out.startswith(
            "Believed source 4 (1861 census of Sedgley) for the date and "
            "place of the birth of William Hadley (1).\n"
            "Changed the birth date from about 1842 to about 1843.\n\n"))
        self.assertIn("about 1843 \u2713  Sedgley \u2713", out)
        out = self.ok("cite", "1", "birth", "--source", "1",
                      "--believe", "place")
        self.assertTrue(out.startswith(
            "Believed source 1 (1851 census of Sedgley) for the place of the "
            "birth of William Hadley (1), instead of source 4 (1861 census of "
            "Sedgley).\n"
            "Changed the birth place from Sedgley to Sedgley, "
            "Staffordshire.\n\n"))
        self.assertIn("Sedgley, Staffordshire \u2713", out)
        self.assertIn("about 1843 \u2713", out)
        self.assertEqual(out.count("\u2713"), 2)

    def test_believe_needs_to_say_what_for(self):
        self.cite_three_censuses()
        self.assertIn("Say what you believe source 1 for: --believe date, "
                      "--believe place, or both.",
                      self.fails("cite", "1", "birth", "--source", "1",
                                 "--believe"))

    def test_correcting_what_the_believed_source_gives(self):
        self.cite_three_censuses()
        self.ok("cite", "1", "birth", "--source", "4", "--believe", "date")
        out = self.ok("cite", "1", "birth", "--source", "4",
                      "--date", "about 1844", "--place", "Coseley")
        self.assertTrue(out.startswith(
            "Changed the date source 4 gives for the birth of William Hadley "
            "(1) from about 1843 to about 1844.\n"
            "Changed the place source 4 gives for the birth of William Hadley "
            "(1) from Sedgley to Coseley.\n"
            "Changed the birth date from about 1843 to about 1844.\n\n"))
        self.assertIn("  Born          about 1844    Sedgley\n", out)
        self.assertIn("Source 4 is the one you believe for the date of the "
                      "birth of William Hadley (1), so it has to give one.",
                      self.fails("cite", "1", "birth", "--source", "4",
                                 "--clear", "date"))
        self.ok("cite", "1", "birth", "--source", "4", "--clear", "place")

    def test_changing_a_marriage_stops_it_following_the_source(self):
        out = self.ok("cite", "3", "marriage", "--source", "3",
                      "--ref", "entry 41", "--date", "26 Dec 1863",
                      "--place", "St Giles, Sedgley", "--believe", "date")
        self.assertIn("Changed the marriage date from 25 Dec 1863 to 26 Dec "
                      "1863.\n\n", out)
        self.assertIn("  Married       26 Dec 1863    Sedgley\n"
                      "      Source 3  26 Dec 1863 \u2713  St Giles, Sedgley"
                      "  St Giles marriage register, entry 41\n",
                      self.ok("show", "2"))
        out = self.ok("marriage", "--husband", "3", "--wife", "2",
                      "--clear", "place")
        self.assertNotIn("no longer follows", out)
        self.assertIn("26 Dec 1863 \u2713", out)
        out = self.ok("marriage", "--husband", "3", "--wife", "2",
                      "--date", "1863")
        self.assertIn("The marriage date no longer follows source 3 (St Giles "
                      "marriage register), which gives 26 Dec 1863.\n", out)
        self.assertNotIn("\u2713", out)

    def test_believing_a_source_can_record_the_fact(self):
        self.assertIn("No death is recorded for William Hadley (1)",
                      self.fails("cite", "1", "death", "--source", "1",
                                 "--date", "Mar 1880"))
        out = self.ok("cite", "1", "death", "--source", "1",
                      "--date", "Mar 1880", "--place", "Dudley",
                      "--believe", "date")
        self.assertTrue(out.startswith(
            "Cited source 1 (1851 census of Sedgley) for the death of "
            "William Hadley (1).\n"
            "Believed source 1 (1851 census of Sedgley) for the date of the "
            "death of William Hadley (1).\n"
            "Added the death date: Mar 1880.\n\n"))
        self.assertIn("  Died          Mar 1880\n"
                      "      Source 1  Mar 1880 \u2713  Dudley", out)

    def test_believe_refusals(self):
        self.ok("cite", "1", "birth", "--source", "1", "--ref", "page 14",
                "--date", "1842")
        self.ok("cite", "1", "birth", "--source", "1", "--ref", "page 15")
        for argv, message in [
                (("1", "birth", "--source", "1", "--ref", "page 14",
                  "--believe", "place"),
                 "Source 1 doesn't give a place for the birth of William "
                 "Hadley (1). Say what it gives with --place."),
                (("1", "birth", "--source", "1", "--ref", "page 15",
                  "--believe", "date"),
                 "Source 1 doesn't give a date for the birth of William "
                 "Hadley (1). Say what it gives with --date."),
                (("1", "birth", "--source", "1", "--date", "1842"),
                 "Source 1 is cited 2 times for the birth of William Hadley "
                 "(1); say which with --ref: page 14, page 15."),
                (("1", "birth", "--source", "1", "--remove", "--believe",
                  "date"),
                 "--remove can't go with"),
                (("1", "birth", "--source", "1", "--ref", "page 14",
                  "--date", "1842", "--clear", "date"),
                 "--date and --clear date can't go together."),
                (("1", "birth", "--source", "1", "--ref", "page 14",
                  "--date", "9/8/1842"), "Date:"),
                (("1", "birth", "--source", "2", "--clear", "date"),
                 "Source 2 isn't cited for the birth of William Hadley (1), "
                 "so there is nothing to clear.")]:
            with self.subTest(argv):
                self.assertIn(message, self.fails("cite", *argv))
        page = self.ok("show", "1")
        self.assertIn("  Born          about 1842  Sedgley\n", page)
        self.assertNotIn("\u2713", page)

    def test_removing_a_believed_citation_keeps_the_fact(self):
        self.cite_three_censuses()
        self.ok("cite", "1", "birth", "--source", "4", "--believe", "date",
                "--believe", "place")
        out = self.ok("cite", "1", "birth", "--source", "4", "--remove")
        self.assertTrue(out.startswith(
            "Removed the citation of source 4 (1861 census of Sedgley) for "
            "the birth of William Hadley (1).\n"
            "The date and place of the birth of William Hadley (1) no longer "
            "follow a source you believe, and stay as they are.\n\n"))
        self.assertIn("  Born          about 1843  Sedgley\n", out)

        self.ok("cite", "1", "birth", "--source", "5", "--believe", "date")
        out = self.ok("cite", "1", "birth", "--source", "5", "--remove")
        self.assertIn("The date of the birth of William Hadley (1) no longer "
                      "follows a source you believe, and stays as it is.\n",
                      out)

    def test_source_page_shows_what_it_gives_and_which_are_believed(self):
        self.cite_three_censuses()
        self.ok("cite", "1", "birth", "--source", "1", "--believe", "place")
        self.ok("cite", "2", "birth", "--source", "1", "--ref",
                self.CENSUS_REF, "--date", "about 1819", "--believe", "date")
        self.assertEqual(self.ok("source", "show", "1"),
                         "1851 census of Sedgley\n"
                         "Source 1\n"
                         "\n"
                         "  1  William Hadley  Born  about 1842    Sedgley, "
                         "Staffordshire \u2713  " + self.CENSUS_REF + "\n"
                         "  2  Mary Ann Round  Born  about 1819 \u2713       "
                         "                     " + self.CENSUS_REF + "\n")

    def test_no_sources_yet(self):
        self.ok("init", "--db", str(self.folder / "new.db"))
        self.assertEqual(
            self.ok("source", "list", "--db", str(self.folder / "new.db")),
            "No sources have been added yet.\n")


class ParentSourceTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "about 1842"),     # 1
                ("William Hadley", "--birth-date", "1815"),           # 2
                ("Hannah Bate", "--birth-date", "1818"),              # 3
                ("Joseph Hadley",),                                   # 4
                ("Ann Hadley", "--birth-date", "1845")]:              # 5
            self.ok("add", *argv)
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("source", "add", "All Saints baptism register")     # 1
        self.ok("source", "add", "1851 census of Sedgley")          # 2

    def test_cite_both_parents_and_see_them_under_parents(self):
        out = self.ok("cite", "1", "parents", "--source", "1",
                      "--ref", "entry 312")
        self.ok("cite", "1", "father", "--source", "2", "--ref", "page 14")
        self.assertEqual(out,
                         "Cited source 1 (All Saints baptism register) for "
                         "William Hadley (2) as father of William Hadley "
                         "(1).\n"
                         "Cited source 1 (All Saints baptism register) for "
                         "Hannah Bate (3) as mother of William Hadley (1).\n"
                         "\n"
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born  about 1842\n"
                         "\n"
                         "Parents\n"
                         "  Father  2  William Hadley  b. 1815\n"
                         "      Source 1  All Saints baptism register, "
                         "entry 312\n"
                         "  Mother  3  Hannah Bate     b. 1818\n"
                         "      Source 1  All Saints baptism register, "
                         "entry 312\n")
        self.assertIn("Parents\n"
                      "  Father  2  William Hadley  b. 1815\n"
                      "      Source 1  All Saints baptism register, "
                      "entry 312\n"
                      "      Source 2  1851 census of Sedgley, page 14\n"
                      "  Mother  3  Hannah Bate     b. 1818\n",
                      self.ok("show", "1"))

    def test_parents_cites_whichever_are_recorded(self):
        self.ok("parents", "5", "--mother", "3")
        out = self.ok("cite", "5", "parents", "--source", "1")
        self.assertTrue(out.startswith(
            "Cited source 1 (All Saints baptism register) for Hannah Bate "
            "(3) as mother of Ann Hadley (5).\n\n"))
        self.assertIn("  Mother  3  Hannah Bate  b. 1818\n"
                      "      Source 1  All Saints baptism register\n", out)

    def test_citing_twice_changes_nothing(self):
        self.ok("cite", "1", "mother", "--source", "1", "--ref", "entry 312")
        out = self.ok("cite", "1", "mother", "--source", "1")
        self.assertTrue(out.startswith(
            "Nothing changed: source 1 (All Saints baptism register) was "
            "already cited for Hannah Bate (3) as mother of William Hadley "
            "(1) like this.\n"))
        self.assertEqual(out.count("Source 1"), 1)

    def test_refusals(self):
        for argv, message in [
                (("4", "parents", "--source", "1"),
                 "No father or mother is recorded for Joseph Hadley (4). "
                 "Record them first, e.g. kindred parents 4 --father NUMBER "
                 "--mother NUMBER."),
                (("4", "father", "--source", "1"),
                 "No father is recorded for Joseph Hadley (4). Record one "
                 "first, e.g. kindred parents 4 --father NUMBER."),
                (("1", "parents", "--source", "1", "--date", "1842"),
                 "--date, --place, --believe and --clear date or place go "
                 "with a birth, baptism, marriage, death or burial, not with "
                 "parents."),
                (("1", "parents", "--source", "1", "--clear", "place"),
                 "not with parents"),
                (("1", "father", "--source", "1", "--believe", "date"),
                 "not with parents"),
                (("1", "father", "--source", "1", "--spouse", "3"),
                 "--spouse only goes with a marriage."),
                (("1", "father", "--source", "9"), "There is no source 9."),
                (("1", "father", "--source", "1", "--remove"),
                 "Source 1 isn't cited for William Hadley (2) as father of "
                 "William Hadley (1)."),
                (("1", "parents", "--source", "1", "--remove"),
                 "Source 1 isn't cited for William Hadley (2) as father or "
                 "Hannah Bate (3) as mother of William Hadley (1).")]:
            with self.subTest(argv):
                self.assertIn(message, self.fails("cite", *argv))

    def test_removing_a_parent_citation(self):
        self.ok("cite", "1", "parents", "--source", "1", "--ref", "entry 312")
        self.ok("cite", "1", "mother", "--source", "2")
        out = self.ok("cite", "1", "parents", "--source", "1", "--remove")
        self.assertTrue(out.startswith(
            "Removed the citation of source 1 (All Saints baptism register) "
            "for William Hadley (2) as father of William Hadley (1).\n"
            "Removed the citation of source 1 (All Saints baptism register) "
            "for Hannah Bate (3) as mother of William Hadley (1).\n\n"))
        self.assertNotIn("Source 1", out)
        self.assertIn("      Source 2  1851 census of Sedgley\n", out)

    def test_replacing_or_removing_a_parent_takes_its_citations(self):
        self.ok("cite", "1", "parents", "--source", "1", "--ref", "entry 312")
        out = self.ok("parents", "1", "--father", "4")
        self.assertTrue(out.startswith(
            "Replaced father William Hadley (2) with Joseph Hadley (4).\n"
            "Removed the citation of source 1 for William Hadley (2) as "
            "father: All Saints baptism register, entry 312.\n\n"))
        self.assertIn("  Father  4  Joseph Hadley\n"
                      "  Mother  3  Hannah Bate    b. 1818\n"
                      "      Source 1", out)
        out = self.ok("parents", "1", "--remove-mother")
        self.assertTrue(out.startswith(
            "Removed mother Hannah Bate (3).\n"
            "Removed the citation of source 1 for Hannah Bate (3) as "
            "mother: All Saints baptism register, entry 312.\n\n"))
        self.assertIn("Not cited for anything yet.",
                      self.ok("source", "show", "1"))

    def test_removing_a_parent_person_takes_the_citations(self):
        self.ok("cite", "1", "parents", "--source", "1")
        self.ok("remove", "2", "--yes")
        page = self.ok("show", "1")
        self.assertNotIn("Father", page)
        self.assertIn("  Mother  3  Hannah Bate  b. 1818\n"
                      "      Source 1", page)
        self.ok("remove", "1", "--yes")
        self.assertIn("Not cited for anything yet.",
                      self.ok("source", "show", "1"))

    def test_source_page_and_list_include_parents(self):
        self.ok("cite", "1", "parents", "--source", "1", "--ref", "entry 312")
        self.ok("cite", "1", "birth", "--source", "1", "--ref", "entry 312",
                "--date", "6 Mar 1842")
        self.assertEqual(self.ok("source", "show", "1"),
                         "All Saints baptism register\n"
                         "Source 1\n"
                         "\n"
                         "  1  William Hadley  Born                        "
                         "6 Mar 1842  entry 312\n"
                         "  1  William Hadley  Father: William Hadley (2)  "
                         "            entry 312\n"
                         "  1  William Hadley  Mother: Hannah Bate (3)     "
                         "            entry 312\n")
        self.assertIn("1  All Saints baptism register      3\n",
                      self.ok("source", "list"))
        self.ok("source", "remove", "1", "--yes")
        self.assertNotIn("Source", self.ok("show", "1"))


class WordingTest(KindredTestCase):

    BAPTISM = "William son of William and Hannah Hadley, nailer"
    CENSUS = "William Hadley, head, 36, nail maker, born Sedgley"

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        self.ok("add", "William Hadley", "--birth-date", "about 1815",
                "--birth-place", "Sedgley", "--baptism-date", "6 Mar 1815")
        self.ok("add", "William Hadley", "--birth-date", "1790")
        self.ok("add", "Hannah Bate")
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("source", "add", "All Saints baptism register")     # 1
        self.ok("source", "add", "1851 census of Sedgley")          # 2

    def test_wording_shows_under_the_citation_on_the_page(self):
        out = self.ok("cite", "1", "baptism", "--source", "1",
                      "--ref", "entry 312", "--date", "6 Mar 1815",
                      "--text", self.BAPTISM)
        self.assertTrue(out.startswith(
            "Cited source 1 (All Saints baptism register) for the baptism of "
            "William Hadley (1).\n\n"))
        self.ok("cite", "1", "birth", "--source", "2", "--ref", "HO 107/2029",
                "--date", "about 1815", "--place", "Sedgley",
                "--text", "  William Hadley, head,  36, nail maker, born "
                           "Sedgley ")
        self.ok("cite", "1", "parents", "--source", "1", "--ref", "entry 312",
                "--text", self.BAPTISM)
        self.assertEqual(self.ok("show", "1"),
                         "William Hadley\n"
                         "Person 1\n"
                         "\n"
                         "  Born          about 1815  Sedgley\n"
                         "      Source 2  about 1815  Sedgley  1851 census of "
                         "Sedgley, HO 107/2029\n"
                         "                \u201c" + self.CENSUS + "\u201d\n"
                         "  Baptised      6 Mar 1815\n"
                         "      Source 1  6 Mar 1815           All Saints "
                         "baptism register, entry 312\n"
                         "                \u201c" + self.BAPTISM + "\u201d\n"
                         "\n"
                         "Parents\n"
                         "  Father  2  William Hadley  b. 1790\n"
                         "      Source 1  All Saints baptism register, "
                         "entry 312\n"
                         "                \u201c" + self.BAPTISM + "\u201d\n"
                         "  Mother  3  Hannah Bate\n"
                         "      Source 1  All Saints baptism register, "
                         "entry 312\n"
                         "                \u201c" + self.BAPTISM + "\u201d\n")

    def test_wording_shows_on_the_source(self):
        self.ok("cite", "1", "baptism", "--source", "1",
                "--ref", "entry 312", "--text", self.BAPTISM)
        self.ok("cite", "1", "father", "--source", "1",
                "--ref", "entry 312", "--text", self.BAPTISM)
        self.ok("cite", "1", "mother", "--source", "1", "--ref", "entry 312")
        self.assertEqual(self.ok("source", "show", "1"),
                         "All Saints baptism register\n"
                         "Source 1\n"
                         "\n"
                         "  1  William Hadley  Baptised                    "
                         "entry 312\n"
                         "     \u201c" + self.BAPTISM + "\u201d\n"
                         "  1  William Hadley  Father: William Hadley (2)  "
                         "entry 312\n"
                         "     \u201c" + self.BAPTISM + "\u201d\n"
                         "  1  William Hadley  Mother: Hannah Bate (3)     "
                         "entry 312\n")

    def test_correcting_and_clearing_the_wording(self):
        self.ok("cite", "1", "birth", "--source", "2", "--ref", "HO 107/2029")
        out = self.ok("cite", "1", "birth", "--source", "2",
                      "--text", "William Hadley, head, 35")
        self.assertTrue(out.startswith(
            "Added the wording of source 2 for the birth of William Hadley "
            "(1): \u201cWilliam Hadley, head, 35\u201d.\n\n"))
        out = self.ok("cite", "1", "birth", "--source", "2",
                      "--text", self.CENSUS)
        self.assertTrue(out.startswith(
            "Changed the wording of source 2 for the birth of William Hadley "
            "(1) from \u201cWilliam Hadley, head, 35\u201d to \u201c"
            + self.CENSUS + "\u201d.\n\n"))
        out = self.ok("cite", "1", "birth", "--source", "2",
                      "--clear", "text")
        self.assertTrue(out.startswith(
            "Removed the wording of source 2 for the birth of William Hadley "
            "(1): \u201c" + self.CENSUS + "\u201d.\n\n"))
        self.assertNotIn("\u201c", out.split("\n\n", 1)[1])

        self.ok("cite", "1", "mother", "--source", "1", "--text", "Hannah")
        out = self.ok("cite", "1", "mother", "--source", "1",
                      "--text", self.BAPTISM)
        self.assertTrue(out.startswith(
            "Changed the wording of source 1 for Hannah Bate (3) as mother of "
            "William Hadley (1) from \u201cHannah\u201d to \u201c"
            + self.BAPTISM + "\u201d.\n\n"))
        out = self.ok("cite", "1", "mother", "--source", "1",
                      "--clear", "text")
        self.assertTrue(out.startswith("Removed the wording of source 1 for "
                                       "Hannah Bate (3) as mother"))
        self.assertNotIn("\u201c", out.split("\n\n", 1)[1])

    def test_wording_refusals(self):
        self.ok("cite", "1", "father", "--source", "1", "--ref", "entry 312")
        self.ok("cite", "1", "father", "--source", "1", "--ref", "entry 313")
        for argv, message in [
                (("1", "birth", "--source", "1", "--text", " "),
                 "The wording is empty. Leave out --text"),
                (("1", "birth", "--source", "1", "--text", "x",
                  "--clear", "text"),
                 "--text and --clear text can't go together."),
                (("1", "birth", "--source", "1", "--text", "x", "--remove"),
                 "--remove can't go with"),
                (("1", "father", "--source", "1", "--text", "x"),
                 "Source 1 is cited 2 times for William Hadley (2) as father "
                 "of William Hadley (1); say which with --ref: entry 312, "
                 "entry 313."),
                (("1", "mother", "--source", "1", "--clear", "text"),
                 "Source 1 isn't cited for Hannah Bate (3) as mother of "
                 "William Hadley (1), so there is nothing to clear.")]:
            with self.subTest(argv):
                self.assertIn(message, self.fails("cite", *argv))


class UnsourcedTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        self.ok("init")
        for argv in [
                ("William Hadley", "--birth-date", "about 1842",
                 "--baptism-date", "6 Mar 1842",
                 "--baptism-place", "All Saints, Sedgley"),            # 1
                ("William Hadley", "--birth-date", "1815",
                 "--death-date", "1880"),                             # 2
                ("Hannah Bate", "--birth-date", "1818"),              # 3
                ("Seán O’Donovan", "--birth-place", "Castlehaven"),   # 4
                ("Mary Smith",)]:                                     # 5
            self.ok("add", *argv)
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("marriage", "--husband", "2", "--wife", "3",
                "--date", "25 Dec 1840", "--place", "Sedgley")
        self.ok("source", "add", "All Saints baptism register")
        self.ok("cite", "1", "baptism", "--source", "1")
        self.ok("cite", "1", "father", "--source", "1")

    def test_lists_every_fact_with_no_source_and_counts_them(self):
        self.assertEqual(
            self.ok("unsourced"),
            "   Name            Fact                      Date         Place\n"
            "3  Hannah Bate     Born                      1818\n"
            "2  William Hadley  Born                      1815\n"
            "2  William Hadley  Married: Hannah Bate (3)  25 Dec 1840  "
            "Sedgley\n"
            "2  William Hadley  Died                      1880\n"
            "1  William Hadley  Born                      about 1842\n"
            "1  William Hadley  Mother: Hannah Bate (3)\n"
            "4  Seán O’Donovan  Born                                   "
            "Castlehaven\n"
            "\n"
            "7 of 9 facts have no source.\n")

    def test_count_goes_down_as_sources_are_cited(self):
        self.ok("cite", "2", "marriage", "--source", "1")
        self.ok("cite", "1", "mother", "--source", "1")
        out = self.ok("unsourced")
        self.assertNotIn("Married", out)
        self.assertNotIn("Mother", out)
        self.assertTrue(out.endswith("\n5 of 9 facts have no source.\n"))

    def test_narrowed_to_one_person(self):
        self.assertEqual(
            self.ok("unsourced", "--person", "1"),
            "   Name            Fact                     Date        Place\n"
            "1  William Hadley  Born                     about 1842\n"
            "1  William Hadley  Mother: Hannah Bate (3)\n"
            "\n"
            "2 of 4 facts for William Hadley (1) have no source.\n")
        # A wife's marriage is listed under her.
        self.assertIn("3  Hannah Bate  Married: William Hadley (2)  "
                      "25 Dec 1840  Sedgley\n",
                      self.ok("unsourced", "--person", "3"))

    def test_narrowed_to_one_surname(self):
        out = self.ok("unsourced", "--surname", "HADLEY")
        self.assertNotIn("Hannah Bate  ", out)
        self.assertIn("Married: Hannah Bate (3)", out)
        self.assertTrue(out.endswith(
            "\n5 of 7 facts for the surname Hadley have no source.\n"))
        self.assertTrue(self.ok("unsourced", "--surname", "odonovan")
                        .endswith("\n1 of 1 fact for the surname O’Donovan "
                                  "has no source.\n"))

    def test_when_everything_has_a_source(self):
        self.ok("cite", "4", "birth", "--source", "1")
        self.assertEqual(self.ok("unsourced", "--person", "4"),
                         "The 1 fact for Seán O’Donovan (4) has a source.\n")
        self.assertEqual(self.ok("unsourced", "--person", "5"),
                         "No facts are recorded for Mary Smith (5).\n")

    def test_refusals(self):
        self.assertIn("There is no person 9.",
                      self.fails("unsourced", "--person", "9"))
        self.assertIn("No one with a fact recorded has the surname Jones.",
                      self.fails("unsourced", "--surname", "Jones"))
        self.assertIn("The surname is empty.",
                      self.fails("unsourced", "--surname", " "))

    def test_empty_database(self):
        self.ok("init", "--db", str(self.folder / "new.db"))
        self.assertEqual(
            self.ok("unsourced", "--db", str(self.folder / "new.db")),
            "No facts are recorded.\n")


class UpgradeTest(KindredTestCase):

    def test_first_format_database_is_upgraded_and_kept(self):
        conn = sqlite3.connect(self.db)
        conn.executescript(db._SCHEMA_V1 + """
            PRAGMA user_version = 1;
            INSERT INTO person (id, name) VALUES (1, 'Ann Hadley'),
                                                 (2, 'Mary Ann Round');
            INSERT INTO event (person_id, kind, date, date_sort)
                VALUES (1, 'birth', 'Mar 1845', 18450300);
        """)
        conn.close()

        page = self.ok("parents", "--db", self.db, "1", "--mother", "2")
        self.assertIn("Born  Mar 1845", page)
        self.assertIn("Mother  2  Mary Ann Round", page)
        self.assertTrue(self.ok("add", "--db", self.db, "Ann Briggs")
                        .startswith("Added person 3."))
        self.ok("source", "add", "--db", self.db, "1851 census of Sedgley")
        self.assertIn("  Born          Mar 1845\n"
                      "      Source 1            1851 census of Sedgley",
                      self.ok("cite", "--db", self.db, "1", "birth",
                              "--source", "1"))
        self.assertIn("  Mother  2  Mary Ann Round\n"
                      "      Source 1  1851 census of Sedgley\n",
                      self.ok("cite", "--db", self.db, "1", "mother",
                              "--source", "1"))
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         db.SCHEMA_VERSION)
        conn.close()

    def test_citations_from_before_sources_gave_dates_are_kept(self):
        conn = sqlite3.connect(self.db)
        conn.executescript(db._SCHEMA_V1 + "".join(db._UPGRADES[:4]) + """
            PRAGMA user_version = 5;
            INSERT INTO person (id, name) VALUES (1, 'Ellen Whitehouse');
            INSERT INTO event (id, person_id, kind, date, date_sort)
                VALUES (1, 1, 'birth', '1870', 18700000);
            INSERT INTO source (id, title) VALUES (1, '1939 Register');
            INSERT INTO citation (source_id, event_id, reference)
                VALUES (1, 1, 'RG 101/5432C');
        """)
        conn.close()

        out = self.ok("cite", "--db", self.db, "1", "birth", "--source", "1",
                      "--date", "3 Feb 1871", "--believe", "date")
        self.assertTrue(out.startswith(
            "Added the date source 1 gives for the birth of Ellen Whitehouse "
            "(1): 3 Feb 1871.\n"
            "Believed source 1 (1939 Register) for the date of the birth of "
            "Ellen Whitehouse (1).\n"
            "Changed the birth date from 1870 to 3 Feb 1871.\n"))
        self.assertIn("      Source 1  3 Feb 1871 \u2713  1939 Register, "
                      "RG 101/5432C\n", out)

    def test_believed_sources_are_kept_for_what_they_give(self):
        conn = sqlite3.connect(self.db)
        conn.executescript(db._SCHEMA_V1 + "".join(db._UPGRADES[:5]) + """
            PRAGMA user_version = 6;
            INSERT INTO person (id, name) VALUES (1, 'Ellen Whitehouse');
            INSERT INTO event (id, person_id, kind, date, date_sort, place)
                VALUES (1, 1, 'birth', 'Mar 1871', 18710300,
                        'Dudley registration district'),
                       (2, 1, 'death', '1950', 19500000, NULL);
            INSERT INTO source (id, title) VALUES (1, 'Birth index'),
                                                  (2, 'Burial register');
            INSERT INTO citation (source_id, event_id, date, place, believed)
                VALUES (1, 1, 'Mar 1871', 'Dudley registration district', 1),
                       (2, 2, '1950', NULL, 1);
        """)
        conn.close()

        page = self.ok("show", "--db", self.db, "1")
        self.assertIn("      Source 1  Mar 1871 \u2713  Dudley registration "
                      "district \u2713  Birth index\n", page)
        self.assertIn("      Source 2  1950 \u2713" + " " * 38 +
                      "Burial register\n", page)

        out = self.ok("edit", "--db", self.db, "1", "--birth-place", "Tipton")
        self.assertIn("The birth place no longer follows source 1 (Birth "
                      "index), which gives Dudley registration district.\n",
                      out)
        self.assertIn("Mar 1871 \u2713  Dudley registration district  "
                      "Birth index", out)

    def test_newer_database_is_refused(self):
        self.ok("init", "--db", self.db)
        conn = sqlite3.connect(self.db)
        conn.execute(f"PRAGMA user_version = {db.SCHEMA_VERSION + 1}")
        conn.close()
        code, _, err = self.run_kindred("list", "--db", self.db)
        self.assertEqual(code, 1)
        self.assertIn("newer version of Kindred", err)


if __name__ == "__main__":
    unittest.main()
