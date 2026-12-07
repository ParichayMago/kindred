"""Dates written the way a researcher actually knows them.

Accepted forms (case-insensitive, abbreviations with or without a full stop):

    1931                    a year
    Mar 1921                a month and year
    Sep quarter 1870        a registration quarter, named after its last
                            month (also "Sep qtr 1870", "Q3 1870", "1870 Q3")
    9 Aug 1868              a full date (also "Aug 9, 1868", "9th August 1868",
                            "1868-08-09")
    about 1842              also abt, circa, c., ca.
    before 1871             also bef
    after 1900              also aft
    between 1840 and 1845   also bet

A qualifier can go with any of the plain forms, e.g. "before 9 Aug 1868".
"""

import re
from dataclasses import dataclass

MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

_FULL_MONTH_NAMES = ["january", "february", "march", "april", "may", "june",
                     "july", "august", "september", "october", "november",
                     "december"]

_MONTHS = {}
for _number, (_short, _full) in enumerate(zip(MONTH_NAMES, _FULL_MONTH_NAMES), 1):
    _MONTHS[_short.lower()] = _number
    _MONTHS[_full] = _number
_MONTHS["sept"] = 9

_QUALIFIERS = {
    "about": "about", "abt": "about", "circa": "about", "c": "about",
    "ca": "about",
    "before": "before", "bef": "before",
    "after": "after", "aft": "after",
    "between": "between", "bet": "between", "btw": "between",
}

# 29 Feb is allowed in every fourth year: under the Julian calendar, still in
# use in many places into the 1700s (and Russia until 1918), 1700, 1800 and
# 1900 all had one.
_DAYS_IN_MONTH = [31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]

_QUARTER_WORDS = {"quarter", "qtr", "qr"}

EXAMPLES = '"1931", "Mar 1921", "Sep quarter 1870", "9 Aug 1868", ' \
           '"about 1842", "before 1871", "after 1900" or ' \
           '"between 1840 and 1845"'


class DateError(ValueError):
    pass


@dataclass(frozen=True)
class SimpleDate:
    """A year, optionally narrowed to a month and then a day, or instead to
    a quarter: 1 for the Mar quarter (Jan to Mar) up to 4 for the Dec
    quarter, as civil registration indexes give."""

    year: int
    month: int | None = None
    day: int | None = None
    quarter: int | None = None

    def __str__(self):
        if self.quarter is not None:
            return f"{MONTH_NAMES[self.quarter * 3 - 1]} quarter {self.year}"
        parts = []
        if self.day is not None:
            parts.append(str(self.day))
        if self.month is not None:
            parts.append(MONTH_NAMES[self.month - 1])
        parts.append(str(self.year))
        return " ".join(parts)

    @property
    def sort_key(self):
        """YYYYMMDD, with 00 for an unknown month or day. A quarter sorts
        as its first month."""
        month = self.month or 0
        if self.quarter is not None:
            month = self.quarter * 3 - 2
        return self.year * 10000 + month * 100 + (self.day or 0)


@dataclass(frozen=True)
class Date:
    """A plain date, or one qualified by about / before / after / between."""

    start: SimpleDate
    qualifier: str | None = None
    end: SimpleDate | None = None  # only for "between"

    def __str__(self):
        if self.qualifier == "between":
            return f"between {self.start} and {self.end}"
        if self.qualifier:
            return f"{self.qualifier} {self.start}"
        return str(self.start)

    @property
    def sort_key(self):
        return self.start.sort_key

    @property
    def year_text(self):
        """Just the year, keeping the qualifier: "abt 1842", "1840/1845"."""
        if self.qualifier == "between":
            if self.start.year == self.end.year:
                return str(self.start.year)
            return f"{self.start.year}/{self.end.year}"
        short = {"about": "abt ", "before": "bef ", "after": "aft "}
        return f"{short.get(self.qualifier, '')}{self.start.year}"


def parse_date(text):
    """Read a date as typed. Raises DateError with a readable message."""
    original = text.strip()
    if not original:
        raise DateError("The date is empty.")

    cleaned = original.lower()
    cleaned = re.sub(r"\b(c|ca)(?=\d)", r"\1 ", cleaned)  # "c1842", "c.1842"
    cleaned = re.sub(r"[.,]", " ", cleaned)
    words = cleaned.split()

    qualifier = _QUALIFIERS.get(words[0])
    if qualifier:
        words = words[1:]
        if not words:
            raise DateError(f'"{original}" needs a date after "{qualifier}".')

    if qualifier == "between":
        if "and" not in words:
            raise DateError(
                f'"{original}": write a range as "between 1840 and 1845".')
        split = words.index("and")
        start = _parse_simple(words[:split], original)
        end = _parse_simple(words[split + 1:], original)
        if end.sort_key <= start.sort_key:
            raise DateError(
                f'"{original}": the second date must be later than the first.')
        return Date(start, "between", end)

    return Date(_parse_simple(words, original), qualifier)


def _parse_simple(words, original):
    if len(words) == 1 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", words[0]):
        year, month, day = (int(n) for n in words[0].split("-"))
        if not 1 <= month <= 12:
            raise DateError(f'"{original}": there is no month {month}.')
        return _checked(year, month, day, original)

    quarter = _quarter(words, original)
    if quarter:
        return quarter

    if len(words) == 1:
        return SimpleDate(_year(words[0], original))

    if len(words) == 2:
        return SimpleDate(_year(words[1], original), _month(words[0], original))

    if len(words) == 3:
        if words[0] in _MONTHS:  # "Aug 9 1868"
            month, day = words[0], words[1]
        else:  # "9 Aug 1868"
            day, month = words[0], words[1]
        return _checked(_year(words[2], original), _month(month, original),
                        _day(day, original), original)

    raise _unreadable(original)


def _quarter(words, original):
    """A quarter, as "sep quarter 1870", "q3 1870" or "1870 q3", or None."""
    if len(words) == 3 and words[1] in _QUARTER_WORDS:
        month = _month(words[0], original)
        if month % 3:
            raise DateError(
                f'"{original}": quarters are named after the month they '
                f'end with: Mar, Jun, Sep or Dec.')
        return SimpleDate(_year(words[2], original), quarter=month // 3)
    if len(words) == 2:
        for q_word, year_word in (words, reversed(words)):
            match = re.fullmatch(r"q(\d+)", q_word)
            if match:
                number = int(match.group(1))
                if not 1 <= number <= 4:
                    raise DateError(f'"{original}": there are only four '
                                    f'quarters, Q1 to Q4.')
                return SimpleDate(_year(year_word, original), quarter=number)
    return None


def _year(word, original):
    if re.fullmatch(r"\d{4}", word):
        return int(word)
    if re.fullmatch(r"\d{4}-\d{4}", word):
        first, second = word.split("-")
        raise DateError(f'"{original}": for a range, write '
                        f'"between {first} and {second}".')
    if re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}", word):
        raise DateError(f'"{original}": write the month as a word, '
                        f'like "9 Aug 1868", so day and month can\'t be '
                        f'mixed up.')
    if re.fullmatch(r"\d{1,3}", word):
        raise DateError(f'"{original}": write the year in full, '
                        f'with four digits.')
    raise _unreadable(original)


def _month(word, original):
    if word in _MONTHS:
        return _MONTHS[word]
    raise DateError(f'"{original}": "{word}" is not a month I know. '
                    f'Use a name like "Mar" or "March".')


def _day(word, original):
    match = re.fullmatch(r"(\d{1,2})(st|nd|rd|th)?", word)
    if not match:
        raise _unreadable(original)
    return int(match.group(1))


def _checked(year, month, day, original):
    longest = _DAYS_IN_MONTH[month - 1]
    if month == 2 and day == 29 and year % 4 != 0:
        raise DateError(f'"{original}": {year} was not a leap year.')
    if not 1 <= day <= longest:
        raise DateError(f'"{original}": {MONTH_NAMES[month - 1]} has no '
                        f'day {day}.')
    return SimpleDate(year, month, day)


def _unreadable(original):
    return DateError(f'"{original}" is not a date I can read. '
                     f'Try forms like {EXAMPLES}.')
