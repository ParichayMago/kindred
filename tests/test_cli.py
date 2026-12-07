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

    def run_kindred(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        code = main(list(argv), out, err)
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.run_kindred(*argv)
        self.assertEqual(code, 0, err)
        return out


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
        self.assertIn("No birth or death recorded.",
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

    def fails(self, *argv):
        code, out, err = self.run_kindred(*argv)
        self.assertEqual(code, 1, out)
        return err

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
        children = ("\n"
                    "Children\n"
                    "  1  William Hadley  abt 1842–1868\n"
                    "  4  Ann Hadley      b. 1845\n"
                    "  6  Sarah Hadley    d. bef 1841\n"
                    "  5  Thomas Hadley\n")
        self.assertTrue(self.ok("show", "2").endswith(children))
        self.assertTrue(self.ok("show", "3").endswith(children))

    def test_only_the_mother(self):
        self.ok("parents", "4", "--mother", "3")
        page = self.ok("show", "4")
        self.assertIn("Parents\n  Mother  3  Mary Ann Round", page)
        self.assertNotIn("Father", page)
        self.assertIn("Children\n  4  Ann Hadley", self.ok("show", "3"))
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
             "Mary Ann Round (3) is already William Hadley (1)'s mother"),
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
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0],
                         db.SCHEMA_VERSION)
        conn.close()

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
