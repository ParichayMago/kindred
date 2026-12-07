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

A baptism and a burial can be recorded the same way, with `--baptism-date`,
`--baptism-place`, `--burial-date` and `--burial-place`, and appear on the page
beside the birth and death:

    kindred add "William Hadley" --birth-date "about 1842" \
        --baptism-date "6 Mar 1842" --baptism-place "All Saints, Sedgley"

      Born      about 1842
      Baptised  6 Mar 1842  All Saints, Sedgley

Say who someone's parents are, by number. Give both, or just the one you know:

    kindred parents 14 --father 24 --mother 25
    kindred parents 31 --mother 25

The person's page then shows their father and mother:

    William Hadley
    Person 14

      Born  about 1842  Leeds, Yorkshire, England
      Died  9 Aug 1868  Bradford, Yorkshire, England

    Parents
      Father  24  William Hadley  1815–1880
      Mother  25  Mary Ann Round  b. abt 1818

Running `parents` again with a different father or mother replaces the one
recorded, and says so.

Record a marriage, with its date and place if you know them:

    kindred marriage --husband 24 --wife 25 --date "25 Dec 1863" --place Sedgley
    kindred marriage --husband 24 --wife 40 --date 1874

Running `marriage` again for the same couple changes the date or place you
give, keeps the one you leave out, and says what changed.

A parent's page shows each spouse, in order of marriage, with the children
they had together underneath, oldest first (children with no birth date come
last). Children whose other parent has no marriage recorded are grouped under
that parent, and children whose other parent isn't recorded come at the end:

    Wife  25  Mary Ann Round  abt 1818–1870
      Married  25 Dec 1863  Sedgley
      Children
        14  William Hadley  abt 1842–1868
        15  Ann Hadley      b. 1845

    Wife  40  Emma Bate  b. 1840
      Married  1874
      Children
        41  Thomas Hadley  b. 1875

    Mother not recorded
      Children
        52  Lucy Hadley  b. 1852

Kindred refuses links that can't be right: someone as their own parent or
ancestor, someone married to their own ancestor, or one person in both a man's
role (father, husband) and a woman's role (mother, wife). When it refuses,
nothing is changed.

`kindred list` shows everyone with their numbers and the years they were born
and died, sorted by surname and then oldest first, so each family sits
together:

        Name            Born       Died
     6  Daniel Donovan  1820/1825
     2  Daniel Donovan  1850       bef 1901
     3  William Hadley  abt 1842   1868
     1  William Hadley  1871
     5  William Hadley             1930

The years keep a short form of any qualifier: `abt`, `bef`, `aft`, and
`1820/1825` for "between 1820 and 1825". When there is no birth date the
baptism year is shown instead, marked `bap 1842`, and when there is no death
date the burial year, marked `bur 1890`; the same goes for the years beside
parents, spouses and children on a page. The surname is taken to be the last
word of the name, skipping Jr, Sr, II, III and IV and keeping particles such as
"van der" or "Le" with it. Oldest first goes by the birth date, or the baptism
date when there is no birth date. People with neither come after the rest of
their surname, and people with a one-word name such as "Mary" come at the very
end.

## Ancestors

See a person's ancestors as a chart: their parents, grandparents and so on,
as far back as they are recorded, each with the years they were born and
died. Each father is above his child and each mother below, joined by lines.
Where one parent is recorded and the other isn't, the gap is marked:

    kindred ancestors 1

        ┌── William Hadley (4)  1871–1930
    ┌── Arthur Hadley (2)  abt 1898–1962
    │   │   ┌── Father not recorded
    │   └── Lucy Bate (5)  bap 1873
    │       └── Hannah Bate (7)
    Helen Margaret Hadley (1)  b. 1931
    │   ┌── Thomas Parkes (6)  b. 1870
    └── Edith Annie Parkes (3)  1901–1975
        └── Mother not recorded

A line ends at someone with no parents recorded. The years are given as in
`list`. Someone descended from by more than one line, as when cousins marry,
is shown each time, but their ancestors only the first time, marked
"(ancestors shown above)" after that. Like `show`, `ancestors` takes a name
as well as a number.

To show fewer generations, give how many with `--generations`, counting the
person as the first: 4 goes back to their great-grandparents. Anyone in the
last generation shown who has parents recorded is marked, so you know the
line carries on:

    kindred ancestors 1 --generations 3

        ┌── William Hadley (4)  1871–1930
    ┌── Arthur Hadley (2)  abt 1898–1962
    │   └── Lucy Bate (5)  bap 1873  (mother not shown)
    Helen Margaret Hadley (1)  b. 1931
    │   ┌── Thomas Parkes (6)  b. 1870
    └── Edith Annie Parkes (3)  1901–1975
        └── Mother not recorded

The mark says which are left out: "(parents not shown)", or "(father not
shown)" or "(mother not shown)" when only one is recorded. Run `ancestors`
for that person to see further back.

## Descendants

Set out everyone descended from a person: their children, grandchildren and
so on, as far down as they are recorded, numbered by generation and each with
the years they were born and died. Under each person come their husbands or
wives, with the year they married, and under each of those the children they
had together, oldest first, so the families of two marriages are kept apart:

    kindred descendants 1

    1 William Hadley (1)  1815–1880
      + Hannah Bate (2)  b. 1818  m. 1840
        2 William Hadley (3)  abt 1842–1900
          + Mary Ann Round (4)  1840–1870  m. 1863
            3 Ann Hadley (5)  b. 1865
          + Emma Bate (6)  b. 1840  m. 1874
            3 Thomas Hadley (7)  1875–1940
              + Ellen Whitehouse (10)  1872–1950  m. 1898
                4 Lucy Hadley (11)  b. 1899
                4 Harold Hadley (12)  b. 1902
                  + Edith Parkes (13)  m. date not recorded
                  + Mother not recorded
                    5 Jane Hadley (14)  b. 1930
        2 Sarah Hadley (8)  b. 1845
          + Joseph Whitehouse (9)  b. 1843  m. abt 1870
            3 Ellen Whitehouse (10)  1872–1950
              + Thomas Hadley (7)  1875–1940  m. 1898
                Their children are set out above, under Thomas Hadley (7), generation 3.

The other parent of children whose parents have no marriage recorded is shown
with "no marriage recorded", and children whose other parent isn't recorded
come last, under "Mother not recorded" or "Father not recorded". When a
husband and wife are both descended from the person, as when cousins marry,
their children are set out under whichever of them comes first, and the second
time the reader is pointed back to them. `descendants` takes a name as well as
a number.

`--generations` works here too, counting the person as the first: 4 comes
down to their great-grandchildren. People in the last generation shown still
have their husbands and wives, and where children of theirs are left out, the
number is given beside the other parent:

    kindred descendants 35 --generations 2

    1 William Hadley (35)  1815–1880
      + Hannah Bate (36)  b. 1818  m. 1840
        2 William Hadley (24)  abt 1842–1868
          + Mary Ann Round (25)  abt 1818–1870  m. 1863  (2 children not shown)
          + Emma Bate (40)  b. 1840  m. 1874  (1 child not shown)

With `--pdf`, the number of generations goes in the title, such as
"Descendants of William Hadley (35), 4 generations".

## Family sheets

A family sheet sets out one couple and their children, with the sources
behind each line. Give either of the couple:

    kindred family 24

    Husband  William Hadley (24)  abt 1842–1868
      Born          about 1842  Sedgley              [1, 2]
      Baptised      6 Mar 1842  All Saints, Sedgley  [2]
      Died          9 Aug 1868  Bradford, Yorkshire
      Buried        not recorded
      Father        William Hadley (35)  1815–1880   [2]
      Mother        Hannah Bate (36)  b. 1818        [2]
      Also married  Emma Bate (40)  1874

    Wife  Mary Ann Round (25)  b. abt 1843
      Born      about 1843  Coseley, Staffordshire  [3]
      Baptised  not recorded
      Died      not recorded
      Buried    not recorded
      Father    not recorded
      Mother    not recorded

    Married  25 Dec 1863  St Mary, Sedgley  [4]

    Children
      1  Ann Hadley (15)  b. 1865
           Born     Mar 1865  Sedgley
           Died     not recorded
           Married  John Kelly (52)  1885  Dudley  [5]
      2  Thomas Hadley (16)  bap 1867–bur 1867
           Baptised  2 Feb 1867
           Buried    1867

    Sources
      [1]  1851 census of Sedgley, HO 107/2029 folio 112 page 14
      [2]  All Saints baptism register, entry 312
      [3]  1851 census of Sedgley, HO 107/2029 folio 118 page 3
      [4]  St Mary marriage register, entry 41
      [5]  St Mary marriage register, entry 210

The numbers in brackets say which sources each line rests on. They are
numbered for this sheet, in the order they first appear, and are not the
sources' numbers in `kindred source list`. Each entry in a source gets its own
number, so two pages of the same census are listed apart. A line with no
number has no source.

The husband (or father) comes first and the wife (or mother) second. Anything
not yet recorded about either of them is shown as "not recorded", as a
reminder of what to look for. So that the sheet doesn't read as their only
family, each of them also has a line for every other marriage, with the name
and year, and for the other parent of any other children of theirs, marked
"Other family". Each child, oldest first, has their birth (or
baptism, when there's no birth) and death (or burial), and every marriage,
by date. If the person you give has more than one husband, wife or partner,
Kindred lists them; choose one with `--spouse`:

    kindred family 24 --spouse 25

A couple with children but no marriage recorded is headed Father and Mother
instead, with "No marriage recorded".

## Printing charts

Save either chart, or a family sheet, as a PDF on A4, ready to print, with
`--pdf` and the file name you want:

    kindred ancestors 1 --pdf ~/Research/helen-ancestors.pdf
    kindred descendants 35 --pdf ~/Research/william-descendants.pdf
    kindred family 24 --spouse 25 --pdf ~/Research/hadley-round.pdf

The first page is headed with whose chart it is, such as "Ancestors of Helen
Margaret Hadley (1)", and the date it was made. Each page has that title and
"Page 2 of 5" at the foot. A long chart runs on over as many pages as it
needs.

In descendants and on family sheets, a page that starts part way through a
family begins by repeating the people its first entry hangs from, generation
by generation, each marked "(continued)", so you needn't turn back to see
whose children they are:

    1 William Hadley (35)  1815–1880  (continued)
      + Hannah Bate (36)  b. 1818  m. 1840  (continued)
        2 William Hadley (24)  abt 1842–1868  (continued)
          + Emma Bate (40)  b. 1840  m. 1874  (continued)
            3 Thomas Hadley (41)  b. 1875

On a family sheet the same goes for a heading such as "Children" and the
child whose details run over. A page never ends with someone whose family is
all overleaf, and an entry too long for one line is never split between two
pages.

Nothing is cut off at the right-hand edge. When the widest line won't fit
across the page, the text is made smaller to fit, down to 7 points. A line
that still won't fit carries on beneath, indented, with the chart's lines
continuing past it. (A very deep chart is made smaller still, so that
every line has room for its text.)

The PDF uses Courier, which every PDF reader has, so it needs nothing
installed. Courier has the accented letters of western European languages,
such as é and ó. Letters it lacks lose their accent or stroke, so Ŵ is
printed as W and Ł as L, and anything else, such as Chinese characters, is
printed as ?.

Kindred replaces a PDF already at that name, but refuses to overwrite any
other kind of file, so a mistyped name can't wipe out your database.

## Finding people

Find people by any part of their name. Capitals, accents and apostrophes don't
matter, so `sean` finds Seán and `odonovan` finds O’Donovan, and when you give
several words every one has to match:

    kindred find hadley
    kindred find harold hadley

Find everyone with a birth, baptism, marriage, death or burial recorded at a
place, matched the same way:

    kindred find --place castlehaven

       Name                    Event    Date        Place
    5  William Hadley          Died                 Castlehaven
    1  Seán O’Donovan          Born     about 1820  Castlehaven, Co. Cork
    1  Seán O’Donovan          Married  1845        St Barrahane, Castlehaven

`show` takes a name as well as a number. If only one person matches, or only
one has exactly that name, their page is shown; otherwise the matches are
listed so you can choose by number:

    kindred show harold hadley

## Sources

Keep a list of the sources you take facts from, then say which source each
fact rests on and what it says. Add a source by its title; `source add` prints
its number:

    kindred source add "1851 census of Sedgley"
    kindred source add "All Saints baptism register"

Cite a source for a person's birth, baptism, marriage, death or burial, with
the exact reference within it and the date and place the source gives for the
fact, written the same way as any other date and place:

    kindred cite 14 birth --source 1 --ref "HO 107/2029 folio 112 page 14" \
        --date "about 1842" --place "Sedgley, Staffordshire"
    kindred cite 14 birth --source 4 --ref "RG 9/1985 folio 40 page 3" \
        --date "about 1843" --place Sedgley
    kindred cite 14 birth --source 5 --ref "Dudley 6c 45" --date "about 1841"
    kindred cite 14 baptism --source 2 --ref "entry 312" \
        --date "6 Mar 1842" --place "All Saints, Sedgley"

A fact can rest on more than one source, and sources often disagree. The
person's page shows each source under the fact, with the date and place it
gives lined up under the fact's own, so differences stand out:

    William Hadley
    Person 14

      Born          about 1842  Sedgley
          Source 1  about 1842  Sedgley, Staffordshire  1851 census of Sedgley, HO 107/2029 folio 112 page 14
          Source 4  about 1843  Sedgley                 1861 census of Sedgley, RG 9/1985 folio 40 page 3
          Source 5  about 1841                          Death certificate of William Hadley, Dudley 6c 45
      Baptised      6 Mar 1842  All Saints, Sedgley
          Source 2  6 Mar 1842  All Saints, Sedgley     All Saints baptism register, entry 312

Leave out `--date` or `--place` when the source doesn't give one, and `--ref`
when it has no reference, such as a family Bible. Citing a source again for the
same fact changes the date or place it gives, keeping the one you leave out;
`--clear date` or `--clear place` forgets one. When a fact has the same source
more than once, under different references, say which with `--ref`.

Keep the exact wording of the entry with `--text`. It shows in quotation marks
under the citation, on the person's page and on the source's:

    kindred cite 14 birth --source 1 \
        --text "William Hadley, head, 36, nail maker, born Sedgley"

      Born          about 1842  Sedgley, Staffordshire
          Source 1  about 1842  Sedgley, Staffordshire  1851 census of Sedgley, HO 107/2029 folio 112 page 14
                    “William Hadley, head, 36, nail maker, born Sedgley”

Giving `--text` again replaces the wording, and `--clear text` removes it.

### Choosing the source you believe

Say which source you believe for a fact's date with `--believe date`, and for
its place with `--believe place`. They can be different sources, and either can
be none. The fact takes what that source gives, and that is the date and place
used everywhere else: in `kindred list`, in sorting, and beside the person's
name on their relatives' pages. A ✓ marks each date or place you believe:

    kindred cite 14 birth --source 5 --believe date
    kindred cite 14 birth --source 1 --believe place

    Believed source 1 (1851 census of Sedgley) for the place of the birth of William Hadley (14).
    Changed the birth place from Sedgley to Sedgley, Staffordshire.

    William Hadley
    Person 14

      Born          about 1841    Sedgley, Staffordshire
          Source 1  about 1842    Sedgley, Staffordshire ✓  1851 census of Sedgley, HO 107/2029 folio 112 page 14
          Source 4  about 1843    Sedgley                   1861 census of Sedgley, RG 9/1985 folio 40 page 3
          Source 5  about 1841 ✓                            Death certificate of William Hadley, Dudley 6c 45

Give `--believe date --believe place` to believe one source for both. Either
can go in the same command as `--date` and `--place`. Believing another source
for the date or place moves its ✓ to that source. Correcting what a believed
source gives corrects the fact too, but only the part you believe it for. A
birth, baptism, death or burial that isn't recorded yet is recorded from what
you believe, so
`kindred cite 14 death --source 5 --date "Mar 1880" --believe date` works on
its own. Otherwise the fact has to be recorded first.

To have a date or place that no source gives, such as a fuller place than a
census records, set it with `edit` (or `marriage` for a marriage). If it no
longer agrees with the source you believed for it, that ✓ comes off and Kindred
says so. The ✓ on the other part stays:

    kindred edit 14 --birth-place "Coseley, Staffordshire"

    Changed the birth place from Sedgley, Staffordshire to Coseley, Staffordshire.
    The birth place no longer follows source 1 (1851 census of Sedgley), which gives Sedgley, Staffordshire.

### Parents

Cite a source for who someone's father and mother are, such as a baptism entry
naming both parents, with `father`, `mother`, or `parents` for both recorded
parents at once. Record the parents with `kindred parents` first:

    kindred cite 24 parents --source 2 --ref "entry 312"

The page shows each source under the parent it names:

    Parents
      Father  35  William Hadley  1815–1880
          Source 2  All Saints baptism register, entry 312
      Mother  36  Hannah Bate     b. 1818
          Source 2  All Saints baptism register, entry 312

A source for a parent has no date or place of its own, so `--date`, `--place`
and `--believe` don't go with these. `--ref`, `--text` and `--remove` work as
they do for facts, so the entry's wording can sit under each parent it names:

    kindred cite 24 parents --source 2 --ref "entry 312" \
        --text "William son of William and Hannah Hadley, nailer"

A citation names one particular father or mother: replacing or removing that
parent with `kindred parents` removes its citations too, and Kindred says
which went.

### Marriages and sources used for many people

A marriage is cited from either spouse, and its sources show on both their
pages, under the `Married` line. When someone has more than one marriage, say
which with `--spouse`:

    kindred cite 24 marriage --spouse 25 --source 3 --ref "entry 41" \
        --date "25 Dec 1863" --place "St Giles, Sedgley"

One source can be cited for any number of people. `kindred source list` shows
every source with its number and how many facts it's cited for, and
`kindred source show 1` shows every fact that rests on it, with what it gives
and ✓ on what you believe it for. A parent it names is shown as, say,
`Father: William Hadley (35)`:

    1851 census of Sedgley
    Source 1

      14  William Hadley  Born  about 1842    Sedgley, Staffordshire  HO 107/2029 folio 112 page 14
      25  Mary Ann Round  Born  about 1819 ✓                          HO 107/2029 folio 112 page 14

Kindred refuses a second source with the same title, matched the same way as
`find`, so that each source is kept once and cited by its number.

### Facts with no source

`kindred unsourced` lists every birth, baptism, marriage, death, burial, father
and mother that has no source cited, by surname and then oldest first, and
counts them, so you can watch the number go down:

    kindred unsourced

       Name            Fact                      Date         Place
    3  Hannah Bate     Born                      1818
    2  William Hadley  Born                      1815
    2  William Hadley  Married: Hannah Bate (3)  25 Dec 1840  Sedgley
    2  William Hadley  Died                      1880
    1  William Hadley  Born                      about 1842
    1  William Hadley  Mother: Hannah Bate (3)
    4  Seán O’Donovan  Born                                   Castlehaven

    7 of 9 facts have no source.

A marriage counts once and is listed under the husband. Narrow the list to one
person, or to everyone with one surname (matched like `find`: capitals,
accents and apostrophes don't matter). A marriage then shows under whichever
spouse is wanted:

    kindred unsourced --person 24
    kindred unsourced --surname hadley

    5 of 7 facts for the surname Hadley have no source.

## Corrections

Each of these says what it changed and shows the page afterwards.

Correct a person's name, dates or places. Anything you leave out is kept;
`--clear` removes a date or place that shouldn't be there (such as
`birth-date`, `baptism-place`, `death-date` or `burial-place`, as many times
as needed):

    kindred edit 9 --name "Edith Annie Parkes" --birth-date "3 Mar 1871"
    kindred edit 9 --clear death-date --clear death-place

Correcting a fact's date or place keeps its sources. Clearing both the date and
the place removes the fact, along with its citations, and says which went.
Removing a marriage removes its citations in the same way.

Take a source off a fact. With `--ref`, only that citation is removed;
without it, every citation of that source for the fact. The fact keeps its date
and place, even if they came from the source you believed:

    kindred cite 14 birth --source 1 --ref "HO 107/2029 folio 112 page 41" --remove

Correct a source's title, or remove a source. Kindred shows the facts that
rest on it and asks before removing it; the facts stay, and only their
citations of that source go. Like a person's number, a removed source's number
is never given to another source:

    kindred source edit 1 --title "1851 census, Sedgley"
    kindred source remove 4

Take off a parent who shouldn't be there. Any citations for that parent go
too:

    kindred parents 9 --remove-father

Remove a marriage, or clear its date or place:

    kindred marriage --husband 38 --wife 36 --remove
    kindred marriage --husband 24 --wife 25 --clear place

Remove a person, such as someone added twice. Kindred shows their page and asks
before removing anything; `--yes` skips the question. Their birth, death and
links to parents, children and spouses go with them, along with the citations
of those facts, but the people they were linked to and the sources stay. A
removed person's number is never given to anyone else, so a number in your
notes can't come to mean someone new:

    kindred remove 67

## Dates

Write dates the way you know them:

| You know        | Write                   | Also accepted                      |
|-----------------|-------------------------|------------------------------------|
| the year        | `1931`                  |                                    |
| month and year  | `Mar 1921`              | `March 1921`, `Sept 1921`          |
| the quarter     | `Sep quarter 1870`      | `Sep qtr 1870`, `Q3 1870`, `1870 Q3` |
| the full date   | `9 Aug 1868`            | `9th August 1868`, `Aug 9, 1868`, `1868-08-09` |
| roughly         | `about 1842`            | `abt`, `circa`, `c.`, `c1842`, `ca` |
| an upper limit  | `before 1871`           | `bef`                              |
| a lower limit   | `after 1900`            | `aft`                              |
| a range         | `between 1840 and 1845` | `bet`                              |

The quarter is the one a birth, marriage or death was registered in, as the
civil registration indexes give it. It is named after the month it ends with:
the Mar quarter is January to March, `Q3` is the Sep quarter (July to
September), and so on. It is shown as `Sep quarter 1870`, given as 1870 in
lists and beside names, and sorted as the quarter's first month, so it comes
after `1870` and `Jun 1870` and before `Aug 1870`.

`about`, `before` and `after` work with any of the first four forms, e.g.
`before 9 Aug 1868` or `before Sep quarter 1870`. Years must have four digits, and the month must be a word,
so `9/8/1868` (9 August or 8 September?) is refused. Impossible dates such as
`31 Apr 1868` are refused too. 29 February is accepted in any year divisible
by four, because the Julian calendar, still used in many places in the 1700s
and later, had a leap day in 1700, 1800 and 1900.

## Upgrading

When a new version of Kindred needs more in the database, it upgrades the file
the first time it opens it. Upgrades only add to the file, never change what is
already there, and happen all at once or not at all. Older versions of Kindred
can't open a database after it has been upgraded.

## Tests

    python3 -m unittest
