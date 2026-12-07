import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kindred.cli import main


class CliTest(unittest.TestCase):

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


if __name__ == "__main__":
    unittest.main()
