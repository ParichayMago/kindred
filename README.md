Kindred: a research database for my family history.

Kindred runs from the terminal and keeps everything in one SQLite file, kept
wherever you choose. It needs Python 3.10 or later and nothing else.

## Install

    pip install --user /path/to/kindred      # or: pipx install /path/to/kindred

That gives you a `kindred` command. Without installing, run
`python3 -m kindred` from this folder instead.

## Use

Point Kindred at your database with `--db PATH`, or set `KINDRED_DB` once in
your shell so you don't have to type it each time:

    export KINDRED_DB=~/Research/family.db

Start a new database (Kindred never overwrites an existing file):

    kindred init --db ~/Research/family.db

Add a person, with their birth and death where known:

    kindred add "Mary Ann Hale" \
        --birth-date "about 1842" --birth-place "Leeds, Yorkshire, England" \
        --death-date "9 Aug 1868" --death-place "Bradford, Yorkshire, England"

Look at their page, using the number `add` printed:

    kindred show 1

    Mary Ann Hale
    Person 1

      Born  about 1842  Leeds, Yorkshire, England
      Died  9 Aug 1868  Bradford, Yorkshire, England

`kindred list` shows everyone with their numbers.

## Dates

Write dates the way you know them:

| You know        | Write                   | Also accepted                      |
|-----------------|-------------------------|------------------------------------|
| the year        | `1931`                  |                                    |
| month and year  | `Mar 1921`              | `March 1921`, `Sept 1921`          |
| the full date   | `9 Aug 1868`            | `9th August 1868`, `Aug 9, 1868`, `1868-08-09` |
| roughly         | `about 1842`            | `abt`, `circa`, `c.`, `c1842`, `ca` |
| an upper limit  | `before 1871`           | `bef`                              |
| a lower limit   | `after 1900`            | `aft`                              |
| a range         | `between 1840 and 1845` | `bet`                              |

`about`, `before` and `after` work with any of the first three forms, e.g.
`before 9 Aug 1868`. Years must have four digits, and the month must be a word,
so `9/8/1868` (9 August or 8 September?) is refused. Impossible dates such as
`31 Apr 1868` are refused too. 29 February is accepted in any year divisible
by four, because the Julian calendar, still used in many places in the 1700s
and later, had a leap day in 1700, 1800 and 1900.

## Tests

    python3 -m unittest
