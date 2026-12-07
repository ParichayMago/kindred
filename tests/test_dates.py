import unittest

from kindred.dates import Date, DateError, SimpleDate, parse_date


class ParseDateTest(unittest.TestCase):

    def assertReads(self, text, expected):
        self.assertEqual(str(parse_date(text)), expected, text)

    def assertRejected(self, text, message_part):
        with self.assertRaises(DateError) as caught:
            parse_date(text)
        self.assertIn(message_part, str(caught.exception))

    def test_year(self):
        self.assertEqual(parse_date("1931"), Date(SimpleDate(1931)))

    def test_month_and_year(self):
        self.assertEqual(parse_date("Mar 1921"), Date(SimpleDate(1921, 3)))
        self.assertReads("march 1921", "Mar 1921")
        self.assertReads("Sept. 1921", "Sep 1921")

    def test_quarter(self):
        self.assertEqual(parse_date("Sep quarter 1870"),
                         Date(SimpleDate(1870, quarter=3)))
        for text in ("sep qtr 1870", "September Quarter 1870", "Sept. qtr 1870",
                     "Q3 1870", "q3 1870", "1870 Q3"):
            self.assertReads(text, "Sep quarter 1870")
        self.assertReads("Q1 1871", "Mar quarter 1871")
        self.assertReads("Jun qr 1871", "Jun quarter 1871")
        self.assertReads("1871 q4", "Dec quarter 1871")
        self.assertReads("about Sep quarter 1870", "about Sep quarter 1870")
        self.assertReads("bet Q1 1870 and Q2 1871",
                         "between Mar quarter 1870 and Jun quarter 1871")

    def test_quarter_refusals(self):
        self.assertRejected("Aug quarter 1870", "Mar, Jun, Sep or Dec")
        self.assertRejected("Q5 1870", "only four quarters")
        self.assertRejected("Q0 1870", "only four quarters")
        self.assertRejected("Q3 70", "four digits")
        self.assertRejected("Sep quarter", "not a date I can read")

    def test_full_date(self):
        self.assertEqual(parse_date("9 Aug 1868"),
                         Date(SimpleDate(1868, 8, 9)))
        for text in ("9 August 1868", "9th Aug 1868", "Aug 9, 1868",
                     "09 AUG 1868", "1868-08-09", "  9  aug.  1868 "):
            self.assertReads(text, "9 Aug 1868")

    def test_about(self):
        self.assertEqual(parse_date("about 1842"),
                         Date(SimpleDate(1842), "about"))
        for text in ("abt 1842", "Abt. 1842", "circa 1842", "c. 1842",
                     "c.1842", "c1842", "ca 1842"):
            self.assertReads(text, "about 1842")

    def test_before_and_after(self):
        self.assertReads("before 1871", "before 1871")
        self.assertReads("bef. 1871", "before 1871")
        self.assertReads("after 1900", "after 1900")
        self.assertReads("aft Mar 1900", "after Mar 1900")
        self.assertReads("before 9 aug 1868", "before 9 Aug 1868")

    def test_between(self):
        self.assertEqual(parse_date("between 1840 and 1845"),
                         Date(SimpleDate(1840), "between", SimpleDate(1845)))
        self.assertReads("bet. Mar 1840 and 2 Jun 1840",
                         "between Mar 1840 and 2 Jun 1840")

    def test_written_form_reads_back_the_same(self):
        for text in ("1931", "Mar 1921", "Sep quarter 1870", "9 Aug 1868",
                     "about 1842",
                     "before 1871", "after 9 Aug 1868",
                     "between 1840 and 1845"):
            date = parse_date(text)
            self.assertEqual(parse_date(str(date)), date)

    def test_sort_key(self):
        self.assertEqual(parse_date("9 Aug 1868").sort_key, 18680809)
        self.assertEqual(parse_date("Mar 1921").sort_key, 19210300)
        self.assertEqual(parse_date("about 1842").sort_key, 18420000)
        # A quarter sorts as its first month: after the bare year, before
        # anything later in the year.
        self.assertEqual(parse_date("Sep quarter 1870").sort_key, 18700700)
        self.assertEqual(parse_date("Q1 1870").sort_key, 18700100)

    def test_year_text(self):
        for text, expected in [
                ("9 Aug 1868", "1868"), ("Mar 1921", "1921"),
                ("about 1842", "abt 1842"), ("before Mar 1871", "bef 1871"),
                ("after 1900", "aft 1900"),
                ("between 1840 and 1845", "1840/1845"),
                ("between Mar 1840 and Jun 1840", "1840"),
                ("Sep quarter 1870", "1870"),
                ("before Q1 1871", "bef 1871")]:
            self.assertEqual(parse_date(text).year_text, expected, text)

    def test_leap_days(self):
        self.assertReads("29 Feb 1868", "29 Feb 1868")
        self.assertReads("29 Feb 1700", "29 Feb 1700")  # Julian calendar
        self.assertRejected("29 Feb 1869", "not a leap year")

    def test_rejects_impossible_days(self):
        self.assertRejected("31 Apr 1868", "Apr has no day 31")
        self.assertRejected("0 Apr 1868", "no day 0")
        self.assertRejected("1868-13-01", "no month 13")

    def test_rejects_ambiguous_or_short_forms(self):
        self.assertRejected("9/8/1868", "month as a word")
        self.assertRejected("9 Aug 68", "four digits")
        self.assertRejected("Mar 21", "four digits")
        self.assertRejected("1840-1845", "between 1840 and 1845")

    def test_rejects_unreadable(self):
        self.assertRejected("", "empty")
        self.assertRejected("about", "needs a date")
        self.assertRejected("Marhc 1921", '"marhc" is not a month')
        self.assertRejected("sometime in spring", "not a date I can read")
        self.assertRejected("between 1840", "between 1840 and 1845")
        self.assertRejected("between 1845 and 1840", "later than the first")
        self.assertRejected("between 1840 and", "not a date I can read")


if __name__ == "__main__":
    unittest.main()
