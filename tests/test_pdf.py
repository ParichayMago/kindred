import datetime
import os
import re
import zlib
from pathlib import Path
from unittest import mock

from kindred import db, pdf
from tests.test_cli import KindredTestCase


def read_pdf(path):
    """The pages of a PDF Kindred wrote, each as the text set on it, as
    (size, x, y, text), and the lines drawn, as (x1, y1, x2, y2). Checks that
    the cross-reference table points at each object."""
    data = Path(path).read_bytes()
    assert data.startswith(b"%PDF-1.4\n")
    xref = int(re.search(rb"startxref\n(\d+)\n%%EOF\n$", data).group(1))
    rows = data[xref:].split(b"\n")
    assert rows[0] == b"xref"
    count = int(rows[1].split()[1])
    objects = {}
    for number, row in enumerate(rows[3:3 + count - 1], 1):
        assert len(row) == 19 and row.endswith(b" n "), row
        offset = int(row[:10])
        assert data[offset:].startswith(b"%d 0 obj\n" % number)
        objects[number] = data[offset:data.index(b"\nendobj", offset)]
    root = int(re.search(rb"/Root (\d+) 0 R", data).group(1))
    tree = int(re.search(rb"/Pages (\d+) 0 R", objects[root]).group(1))
    assert b"/MediaBox [0 0 595.28 841.89]" in objects[tree]
    kids = re.search(rb"/Kids \[([^]]*)\]", objects[tree]).group(1)

    pages = []
    for kid in re.findall(rb"(\d+) 0 R", kids):
        contents = int(re.search(rb"/Contents (\d+) 0 R",
                                 objects[int(kid)]).group(1))
        stream = objects[contents]
        length = int(re.search(rb"/Length (\d+)", stream).group(1))
        start = stream.index(b"stream\n") + 7
        assert stream[start + length:] == b"\nendstream"
        content = zlib.decompress(stream[start:start + length]).decode(
            "latin-1")
        texts, lines = [], []
        for size, x, y, text in re.findall(
                r"BT /\w+ ([\d.]+) Tf ([\d.]+) ([\d.]+) Td \((.*)\) Tj ET",
                content):
            text = re.sub(r"\\([0-7]{3})",
                          lambda m: chr(int(m.group(1), 8)), text)
            text = re.sub(r"\\(.)", r"\1", text)
            text = text.encode("latin-1").decode("cp1252")
            texts.append((float(size), float(x), float(y), text))
        for segment in re.findall(
                r"([\d.]+) ([\d.]+) m ([\d.]+) ([\d.]+) l", content):
            lines.append(tuple(map(float, segment)))
        pages.append((texts, lines))
    return pages


def page_text(page):
    """The text of a page, line by line from the top, ignoring the tree
    lines drawn between."""
    rows = {}
    for size, x, y, text in page[0]:
        rows.setdefault(-y, []).append((x, text))
    return [" ".join(text.strip() for _, text in sorted(row))
            for _, row in sorted(rows.items())]


def body_sizes(pages):
    """The sizes of the text of the chart itself."""
    return {size for texts, _ in pages for size, _, y, text in texts
            if y != pdf.FOOTER_BASELINE and size < pdf.TITLE_SIZE
            and not text.startswith("Made ")}


def body(page):
    """The lines of a laid-out page, without its title, date or footer."""
    return [text for _, _, _, y, text in page
            if y != pdf.FOOTER_BASELINE and text not in ("Title", "Made today")]


def first_page_lines(widest=""):
    """How many short lines fit on the first page, when the widest line is
    as given."""
    pages = pdf.layout("Title", "Made today", ["1 Line"] * 200 + [widest])
    return len(body(pages[0]))


class PdfTest(KindredTestCase):

    def setUp(self):
        super().setUp()
        os.environ["KINDRED_DB"] = self.db
        today = mock.patch("kindred.cli._today",
                           return_value=datetime.date(2026, 12, 7))
        today.start()
        self.addCleanup(today.stop)
        self.ok("init")
        for argv in [
                ("Helen Margaret Hadley", "--birth-date", "1931"),    # 1
                ("Arthur Hadley", "--birth-date", "about 1898",
                 "--death-date", "1962"),                             # 2
                ("Edith Annie Parkes", "--birth-date", "1901"),       # 3
                ("Seán Łukasz Ŵyn",)]:                               # 4
            self.ok("add", *argv)
        self.ok("parents", "1", "--father", "2", "--mother", "3")
        self.ok("parents", "2", "--father", "4")
        self.ok("marriage", "--husband", "2", "--wife", "3",
                "--date", "1925")
        self.out = str(self.folder / "chart.pdf")

    def assert_within_margins(self, pages):
        right = pdf.PAGE_WIDTH - pdf.SIDE_MARGIN + 0.01
        for texts, lines in pages:
            for size, x, y, text in texts:
                self.assertGreaterEqual(x, pdf.SIDE_MARGIN - 0.01)
                self.assertLessEqual(x + len(text) * 0.6 * size, right, text)
                self.assertGreater(y, 0)
            for x1, _, x2, _ in lines:
                self.assertLessEqual(max(x1, x2), right)

    def test_ancestors(self):
        out = self.ok("ancestors", "1", "--pdf", self.out)
        self.assertEqual(out, f"Saved the ancestors of Helen Margaret Hadley "
                              f"(1) to {self.out} (1 page).\n")
        [page] = read_pdf(self.out)
        self.assertEqual(page_text(page), [
            "Ancestors of Helen Margaret Hadley (1)",
            "Made 7 Dec 2026",
            "Seán Lukasz Wyn (4)",
            "Arthur Hadley (2)  abt 1898–1962",
            "Mother not recorded",
            "Helen Margaret Hadley (1)  b. 1931",
            "Edith Annie Parkes (3)  b. 1901",
            "Ancestors of Helen Margaret Hadley (1) Page 1 of 1"])
        # The tree's lines are drawn, as Courier has no box characters.
        self.assertTrue(page[1])
        self.assert_within_margins([page])

    def test_descendants(self):
        self.ok("descendants", "4", "--pdf", self.out)
        [page] = read_pdf(self.out)
        self.assertEqual(page_text(page), [
            "Descendants of Seán Lukasz Wyn (4)",
            "Made 7 Dec 2026",
            "1 Seán Lukasz Wyn (4)",
            "+ Mother not recorded",
            "2 Arthur Hadley (2)  abt 1898–1962",
            "+ Edith Annie Parkes (3)  b. 1901  m. 1925",
            "3 Helen Margaret Hadley (1)  b. 1931",
            "Descendants of Seán Lukasz Wyn (4) Page 1 of 1"])
        self.assertEqual(page[1], [])

    def test_deep_charts_shrink_to_fit_and_long_lines_wrap(self):
        long_name = ("Bartholomew Augustus Montgomery-Fitzwilliam "
                     "Hadley-Whitehouse de la Tour d'Auvergne Smythe")
        conn = db.open_existing(self.db)
        child = 4
        for generation in range(40):
            with conn:
                father = db.add_person(conn, long_name)
            db.set_parents(conn, child, {"father": father})
            child = father
        conn.close()
        self.ok("descendants", str(child), "--pdf", self.out)
        pages = read_pdf(self.out)
        lines = page_text(pages[0])
        # The title is too long for one line, so it wraps.
        self.assertEqual(lines[:2], [
            "Descendants of Bartholomew Augustus Montgomery-Fitzwilliam",
            f"Hadley-Whitehouse de la Tour d'Auvergne Smythe ({child})"])
        [size] = body_sizes(pages)
        self.assertLess(size, pdf.SMALLEST)
        self.assert_within_margins(pages)
        # Lines too long beside 41 generations of indenting carry on beneath.
        at = lines.index("42 Arthur Hadley (2)")
        self.assertEqual(lines[at + 1], "abt 1898\u20131962")

        self.ok("ancestors", "1", "--pdf", self.out)
        self.assert_within_margins(read_pdf(self.out))

    def test_long_charts_run_onto_numbered_pages(self):
        conn = db.open_existing(self.db)
        for n in range(150):
            with conn:
                child = db.add_person(conn, f"Child {n:03} Hadley")
            db.set_parents(conn, child, {"father": 2, "mother": 3})
        conn.close()
        self.ok("descendants", "2", "--pdf", self.out)
        pages = read_pdf(self.out)
        self.assertEqual(len(pages), 3)
        for number, page in enumerate(pages, 1):
            self.assertEqual(page_text(page)[-1],
                             f"Descendants of Arthur Hadley (2) Page "
                             f"{number} of 3")
        children = [line for page in pages for line in page_text(page)
                    if line.startswith("2 Child")]
        self.assertEqual(children, [f"2 Child {n:03} Hadley ({n + 5})"
                                    for n in range(150)])
        self.assertEqual(body_sizes(pages), {pdf.LARGEST})
        self.assert_within_margins(pages)

    def test_each_page_repeats_the_parents_its_first_line_hangs_from(self):
        conn = db.open_existing(self.db)
        with conn:
            peter = db.add_person(conn, "Peter Hadley")               # 5
        db.set_parents(conn, peter, {"father": 2, "mother": 3})
        for n in range(150):
            with conn:
                child = db.add_person(conn, f"Grandchild {n:03} Hadley")
            db.set_parents(conn, child, {"father": peter})
        conn.close()
        self.ok("descendants", "2", "--pdf", self.out)
        pages = [page_text(page)[:-1] for page in read_pdf(self.out)]
        self.assertEqual(len(pages), 3)
        for page in pages[1:]:
            self.assertEqual(page[:4], [
                "1 Arthur Hadley (2)  abt 1898\u20131962  (continued)",
                "+ Edith Annie Parkes (3)  b. 1901  m. 1925  (continued)",
                "2 Peter Hadley (5)  (continued)",
                "+ Mother not recorded  (continued)"])
            self.assertTrue(page[4].startswith("3 Grandchild"))
        everything = [line for page in pages for line in page]
        self.assertEqual(
            [line for line in everything if line.startswith("3 Grandchild")],
            [f"3 Grandchild {n:03} Hadley ({n + 6})" for n in range(150)])
        self.assertEqual(everything.count("2 Peter Hadley (5)"), 1)

    def test_a_page_does_not_end_before_what_hangs_from_its_last_line(self):
        fillers = [f"1 Filler {n}" for n in range(first_page_lines() - 2)]
        pages = pdf.layout("Title", "Made today", fillers + [
            "1 Parent", "  + Spouse", "    2 Child", "1 Next"], outline=True)
        self.assertEqual(body(pages[0]), fillers)
        self.assertEqual(body(pages[1]),
                         ["1 Parent", "  + Spouse", "    2 Child", "1 Next"])

    def test_a_wrapped_line_is_kept_together(self):
        long = "1 " + " ".join(["word"] * 40)
        fillers = [f"1 Filler {n}"
                   for n in range(first_page_lines(long) - 1)]
        pages = pdf.layout("Title", "Made today",
                           fillers + [long, "", "1 After"], outline=True)
        self.assertEqual(body(pages[0]), fillers)
        self.assertEqual(" ".join(part.strip()
                                  for part in body(pages[1])[:-2]), long)
        self.assertEqual(body(pages[1])[-2:], ["", "1 After"])

    def test_no_blank_line_at_the_top_of_a_page(self):
        fillers = [f"1 Filler {n}" for n in range(first_page_lines())]
        pages = pdf.layout("Title", "Made today", fillers + ["", "1 After"],
                           outline=True)
        self.assertEqual(body(pages[1]), ["1 After"])

    def test_family_sheet_pages_repeat_the_heading_and_child(self):
        conn = db.open_existing(self.db)
        for n in range(40):
            with conn:
                child = db.add_person(conn, f"Child {n:02} Hadley", [
                    db.Event("birth", None, "Sedgley")])
            db.set_parents(conn, child, {"father": 2, "mother": 3})
        conn.close()
        self.ok("family", "2", "--pdf", self.out)
        pages = [page_text(page)[:-1] for page in read_pdf(self.out)]
        self.assertGreater(len(pages), 1)
        for page in pages[1:]:
            self.assertEqual(page[0], "Children  (continued)")
            self.assertRegex(page[1], r"^\d+  Child \d\d Hadley \(\d+\)$")

    def test_family_sheet(self):
        self.ok("source", "add", "St Mary marriage register")
        self.ok("cite", "2", "marriage", "--source", "1", "--ref", "entry 41")
        out = self.ok("family", "2", "--pdf", self.out)
        self.assertEqual(out, f"Saved the family of Arthur Hadley (2) and "
                              f"Edith Annie Parkes (3) to {self.out} "
                              f"(1 page).\n")
        [page] = read_pdf(self.out)
        lines = page_text(page)
        self.assertEqual(lines[:3], [
            "Family of Arthur Hadley (2) and Edith Annie Parkes (3)",
            "Made 7 Dec 2026",
            "Husband  Arthur Hadley (2)  abt 1898\u20131962"])
        self.assertIn("Married  1925  [1]", lines)
        self.assertIn("1  Helen Margaret Hadley (1)  b. 1931", lines)
        self.assertEqual(lines[-3:], [
            "Sources", "[1]  St Mary marriage register, entry 41",
            "Family of Arthur Hadley (2) and Edith Annie Parkes (3) "
            "Page 1 of 1"])
        self.assert_within_margins([page])

    def test_replaces_a_pdf_but_nothing_else(self):
        Path(self.out).write_bytes(b"%PDF-1.7 an old chart")
        self.ok("ancestors", "1", "--pdf", self.out)
        self.assertIn("Edith Annie Parkes (3)",
                      " ".join(page_text(read_pdf(self.out)[0])))

        self.assertIn("isn't a PDF; I won't overwrite it",
                      self.fails("ancestors", "1", "--pdf", self.db))
        self.ok("show", "1")
        notes = self.folder / "notes.txt"
        notes.write_text("my notes")
        self.fails("descendants", "4", "--pdf", str(notes))
        self.assertEqual(notes.read_text(), "my notes")

    def test_bad_places_to_save(self):
        self.assertIn("doesn't exist", self.fails(
            "ancestors", "1", "--pdf", str(self.folder / "no" / "a.pdf")))
        self.assertIn("is a folder", self.fails(
            "ancestors", "1", "--pdf", str(self.folder)))

    def test_nothing_to_save(self):
        self.assertIn("No parents are recorded for Seán Łukasz Ŵyn (4), so "
                      "there is nothing to save.",
                      self.fails("ancestors", "4", "--pdf", self.out))
        self.assertIn("No children are recorded",
                      self.fails("descendants", "1", "--pdf", self.out))
        self.assertFalse(Path(self.out).exists())


class WrapTest(KindredTestCase):

    def test_tree_lines_carry_on_past_a_wrapped_line(self):
        lines = ["┌── Arthur Hadley (2)  abt 1898–1962",
                 "│   └── Lucy Bate (5)",
                 "Helen Margaret Hadley (1)  b. 1931",
                 "└── Edith Annie Parkes (3)"]
        self.assertEqual(pdf.wrap(lines, 26), [
            "┌── Arthur Hadley (2)",
            "│   │   abt 1898–1962",
            "│   └── Lucy Bate (5)",
            "Helen Margaret Hadley (1)",
            "│   b. 1931",
            "└── Edith Annie Parkes (3)"])

    def test_wrapped_text_hangs_after_a_generation_or_spouse(self):
        self.assertEqual(
            pdf.wrap(["    12 William Hadley (3)  abt 1842–1900",
                      "      + Mary Ann Round (4)  abt 1840–1870  m. 1863"],
                     30),
            ["    12 William Hadley (3)",
             "       abt 1842–1900",
             "      + Mary Ann Round (4)",
             "        abt 1840–1870  m. 1863"])

    def test_long_words_are_split(self):
        self.assertEqual(pdf.wrap(["x" * 25], 10),
                         ["x" * 10, "    " + "x" * 6, "    " + "x" * 6,
                          "    " + "xxx"])

    def test_printable(self):
        self.assertEqual(pdf.printable("Seán O’Donovan Łukasz Ŵyn 李"),
                         "Seán O’Donovan Lukasz Wyn ?")
        self.assertEqual(pdf.printable("Sea\u0301n │─┌└"), "Seán │─┌└")
