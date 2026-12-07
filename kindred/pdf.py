"""Printing charts to PDF, on A4, with nothing but the standard library.

The text is set in Courier, one of the fonts every PDF reader has, so no font
is embedded. Every character is the same width, so a chart lines up as it
does in the terminal. Courier has no box-drawing characters, so the lines
joining a chart are drawn instead, each filling its character's cell so they
meet the lines above and below.
"""

import math
import textwrap
import unicodedata
import zlib
from datetime import datetime, timezone
from pathlib import Path

PAGE_WIDTH, PAGE_HEIGHT = 595.28, 841.89  # A4, in points
SIDE_MARGIN = 42.5  # 15 mm
TOP_MARGIN = 50
BOTTOM_MARGIN = 56
FOOTER_BASELINE = 30

TEXT_WIDTH = PAGE_WIDTH - 2 * SIDE_MARGIN
ADVANCE = 0.6  # Courier's width per character, as a fraction of its size
LEADING = 1.25  # line spacing, as a multiple of the size

LARGEST, SMALLEST = 10, 7  # body text sizes, shrunk to fit the widest line
TITLE_SIZE, MADE_SIZE, FOOTER_SIZE = 14, 9, 8
# A wrapped line keeps at least this many characters beside its tree lines,
# shrinking the text below SMALLEST if a chart is deep enough to need it.
MIN_TEXT = 24

# Each box-drawing character as the parts of its cell its lines reach:
# up, down, left and right from the centre.
_BOX = {"\u2502": "ud", "\u2500": "lr", "\u250c": "dr", "\u2514": "ur",
        "\u251c": "udr"}
_CONTINUES_UP = {c for c, parts in _BOX.items() if "u" in parts}

# Letters Courier lacks that don't come apart into a letter and an accent.
_PLAIN = {"\u0141": "L", "\u0142": "l", "\u0110": "D", "\u0111": "d",
          "\u0126": "H", "\u0127": "h", "\u0131": "i", "\u0166": "T",
          "\u0167": "t"}


class PdfError(Exception):
    pass


def write(path, title, made, lines, outline=False):
    """Write lines of monospaced text, such as a chart, to a PDF at path, with
    the title and made (e.g. "Made 7 Dec 2026") at the top of the first page
    and the title and page number at the foot of each. Returns the number of
    pages.

    With outline, each line belongs to the line before it that is indented
    less, as a child belongs to its parents. A page that starts part way
    through begins by repeating the lines its first line belongs to, marked
    as continued, so that it can be read without turning back.

    Refuses to overwrite anything but a PDF, so a mistyped name can't wipe
    out a database.
    """
    path = Path(path)
    if path.is_dir():
        raise PdfError(f"{path} is a folder; give a file name, such as "
                       f"{path / 'chart.pdf'}")
    if not path.parent.is_dir():
        raise PdfError(f"The folder {path.parent} doesn't exist.")
    if path.exists():
        with open(path, "rb") as f:
            if f.read(5) != b"%PDF-":
                raise PdfError(f"{path} already exists and isn't a PDF; "
                               f"I won't overwrite it.")
    pages = layout(title, made, lines, outline)
    path.write_bytes(_document(title, pages))
    return len(pages)


def layout(title, made, lines, outline=False):
    """The pages, each a list of (font, size, x, y, text) to set, where font
    is "regular" or "bold" and y is the baseline from the foot of the page.
    Box-drawing characters in the text are to be drawn as lines. For
    outline, see write."""
    lines = [printable(line) for line in lines]
    size = body_size(lines)
    columns = int(TEXT_WIDTH / (ADVANCE * size) + 1e-9)
    blocks = _wrapped(lines, columns)
    leading = LEADING * size
    top = PAGE_HEIGHT - TOP_MARGIN - size
    page_lines = int((top - BOTTOM_MARGIN) / leading + 1e-9) + 1

    page = []
    y = PAGE_HEIGHT - TOP_MARGIN
    title_columns = int(TEXT_WIDTH / (ADVANCE * TITLE_SIZE))
    for i, part in enumerate(textwrap.wrap(printable(title), title_columns,
                                           break_on_hyphens=False)):
        y -= TITLE_SIZE if i == 0 else LEADING * TITLE_SIZE
        page.append(("bold", TITLE_SIZE, SIDE_MARGIN, y, part))
    y -= LEADING * MADE_SIZE + 2
    page.append(("regular", MADE_SIZE, SIDE_MARGIN, y, printable(made)))
    y -= 2 * leading

    pages = [page]

    def room():
        if y < BOTTOM_MARGIN:
            return 0
        return int((y - BOTTOM_MARGIN) / leading + 1e-9) + 1

    def put(line):
        nonlocal y
        page.append(("regular", size, SIDE_MARGIN, y, line))
        y -= leading

    def new_page(i, part_way):
        """Start a page with the lines line i belongs to, and line i itself
        if the page starts part way through it."""
        nonlocal page, y
        page = []
        pages.append(page)
        y = top
        if outline:
            for j in _belongs_to(lines, i) + ([i] if part_way else []):
                for part in _wrapped([lines[j] + "  (continued)"],
                                     columns)[0]:
                    put(part)

    for i, parts in enumerate(blocks):
        if not lines[i].strip() and (y == top or not room()):
            continue  # no blank line at the top of a page
        if outline and room() < _with_first_belonging(blocks, lines, i) \
                <= page_lines // 2:
            new_page(i, False)
        for k, part in enumerate(parts):
            if not room():
                new_page(i, k > 0)
            put(part)

    footer_columns = int(TEXT_WIDTH / (ADVANCE * FOOTER_SIZE))
    for number, page in enumerate(pages, 1):
        numbering = f"Page {number} of {len(pages)}"
        room = footer_columns - len(numbering) - 3
        left = printable(title)
        if len(left) > room:
            left = left[:room - 1].rstrip() + "\u2026"
        page.append(("regular", FOOTER_SIZE, SIDE_MARGIN, FOOTER_BASELINE,
                     left))
        page.append(("regular", FOOTER_SIZE,
                     PAGE_WIDTH - SIDE_MARGIN
                     - len(numbering) * ADVANCE * FOOTER_SIZE,
                     FOOTER_BASELINE, numbering))
    return pages


def printable(text):
    """The text with each character one that Courier can show, so that each
    takes one column: accents are kept where the font has the letter, and
    otherwise dropped (ŵ becomes w, ł becomes l); anything else becomes
    ?."""
    result = []
    for ch in unicodedata.normalize("NFC", text):
        if unicodedata.combining(ch):
            continue
        if ch in _BOX or _encodable(ch):
            result.append(ch)
            continue
        plain = _PLAIN.get(ch) or "".join(
            c for c in unicodedata.normalize("NFKD", ch)
            if not unicodedata.combining(c))
        result.append(plain if plain and all(map(_encodable, plain))
                      else "?")
    return "".join(result)


def _encodable(ch):
    try:
        ch.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return ch.isprintable()


def body_size(lines):
    """The largest size, down to SMALLEST, at which the widest line fits
    across the page, and small enough that the deepest tree lines leave room
    for MIN_TEXT characters beside them."""
    widest = max((len(line) for line in lines), default=0)
    deepest = max((len(_tree_part(line)) for line in lines), default=0)
    size = LARGEST
    if widest:
        size = min(size, max(SMALLEST, TEXT_WIDTH / (ADVANCE * widest)))
    size = min(size, TEXT_WIDTH / (ADVANCE * (deepest + MIN_TEXT)))
    return math.floor(size * 100) / 100  # as written in the PDF


def _tree_part(line):
    """The spaces and tree lines a line starts with."""
    return line[:len(line) - len(line.lstrip(" " + "".join(_BOX)))]


def _belongs_to(lines, i):
    """The numbers of the lines line i belongs to in an outline, from the
    least indented: each is the nearest line before that is indented less."""
    indent = _indent(lines[i])
    found = []
    for j in range(i - 1, -1, -1):
        if indent == 0:
            break
        if lines[j].strip() and _indent(lines[j]) < indent:
            found.append(j)
            indent = _indent(lines[j])
    return found[::-1]


def _with_first_belonging(blocks, lines, i):
    """How many lines line i takes, wrapped, with the line after it if that
    belongs to it, and so on down to a line nothing belongs to. A page that
    ends with line i should end with these too, so that it doesn't stop at
    lines whose belongings are all overleaf, nor part way through a wrapped
    line."""
    count = len(blocks[i])
    for j in range(i + 1, len(lines)):
        if not lines[j].strip():
            continue
        if _indent(lines[j]) <= _indent(lines[i]):
            break
        count += len(blocks[j])
        i = j
    return count


def _indent(line):
    return len(line) - len(line.lstrip(" "))


def wrap(lines, columns):
    """The lines, with any longer than columns wrapped at spaces. Wrapped text
    stays to the right of the line's tree lines, and any tree line running on
    down to the next line is carried past the wrapped part."""
    return [part for parts in _wrapped(lines, columns) for part in parts]


def _wrapped(lines, columns):
    """Each line as the list of lines it is wrapped into; see wrap."""
    result = []
    for i, line in enumerate(lines):
        if len(line) <= columns:
            result.append([line])
            continue
        tree = _tree_part(line)
        text = line[len(tree):]
        first_word = text.split(" ", 1)[0]
        if first_word == "+" or first_word.isdigit():
            hang = len(first_word) + 1  # under the text after the marker
        else:
            hang = 4
        below = lines[i + 1] if i + 1 < len(lines) else ""
        carried = "".join(
            "\u2502" if j < len(below) and below[j] in _CONTINUES_UP else " "
            for j in range(len(tree) + hang))
        parts = _fill(text, columns - len(tree), columns - len(carried))
        result.append([tree + parts[0]]
                      + [carried + part for part in parts[1:]])
    return result


def _fill(text, first, rest):
    """Text broken into lines of at most first characters, then rest. The
    parts of a line set apart by two spaces, such as a name, its years and a
    marriage, are kept whole where they fit, so \"abt 1822\" stays together;
    otherwise they are broken at spaces, and a word too long for a line is
    split."""
    lines = [""]

    def room():
        return (first if len(lines) == 1 else rest) - len(lines[-1])

    for field in text.split("  "):
        gap = "  " if lines[-1] else ""
        if len(gap + field) <= room():
            lines[-1] += gap + field
            continue
        if lines[-1] and len(field) <= rest:
            lines.append(field)
            continue
        for word in field.split(" "):
            if lines[-1]:
                if len(gap + word) <= room():
                    lines[-1] += gap + word
                    gap = " "
                    continue
                lines.append("")
            while len(word) > room():
                cut = room()
                lines[-1] += word[:cut]
                lines.append("")
                word = word[cut:]
            lines[-1] += word
            gap = " "
    return lines


def _document(title, pages):
    """The bytes of a PDF with the pages given."""
    fonts = {"regular": "Courier", "bold": "Courier-Bold"}
    objects = []  # the body of each object, numbered from 1

    def add(body):
        objects.append(body)
        return len(objects)

    catalog = add(None)
    page_tree = add(None)
    font_ids = {name: add(
        f"<< /Type /Font /Subtype /Type1 /BaseFont /{font}"
        f" /Encoding /WinAnsiEncoding >>".encode())
        for name, font in fonts.items()}
    resources = " ".join(f"/{name} {number} 0 R"
                         for name, number in font_ids.items())
    page_ids = []
    for page in pages:
        content = zlib.compress(_content(page))
        stream = add(f"<< /Length {len(content)} /Filter /FlateDecode >>\n"
                     f"stream\n".encode() + content + b"\nendstream")
        page_ids.append(add(
            f"<< /Type /Page /Parent {page_tree} 0 R"
            f" /Resources << /Font << {resources} >> >>"
            f" /Contents {stream} 0 R >>".encode()))
    objects[catalog - 1] = \
        f"<< /Type /Catalog /Pages {page_tree} 0 R >>".encode()
    kids = " ".join(f"{number} 0 R" for number in page_ids)
    objects[page_tree - 1] = (
        f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)}"
        f" /MediaBox [0 0 {PAGE_WIDTH} {PAGE_HEIGHT}] >>").encode()
    now = datetime.now(timezone.utc).strftime("D:%Y%m%d%H%M%SZ")
    info = add(f"<< /Title {_text_string(title)} /Creator (Kindred)"
               f" /CreationDate ({now}) >>".encode())

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R"
            f" /Info {info} 0 R >>\nstartxref\n{xref}\n%%EOF\n").encode()
    return bytes(out)


def _content(page):
    """The drawing instructions for a page."""
    ops = []
    for font, size, x, y, text in page:
        advance = ADVANCE * size
        start = 0
        for column, ch in enumerate(text + "\0"):
            if ch in _BOX or ch == "\0":
                run = text[start:column]
                if run.strip():
                    ops.append(f"BT /{font} {size:.2f} Tf"
                               f" {x + start * advance:.2f} {y:.2f} Td"
                               f" ({_escaped(run)}) Tj ET")
                if ch in _BOX:
                    ops.append(_box(ch, x + column * advance, y, size))
                start = column + 1
    return "\n".join(ops).encode("latin-1")


def _box(ch, left, baseline, size):
    """Lines filling a character's cell, meeting those in the cells around
    it: the cell is one line spacing high, so a vertical line meets the one
    in the line above or below."""
    advance = ADVANCE * size
    centre = left + advance / 2
    middle = baseline + 0.3 * size
    top = baseline + 0.95 * size
    bottom = top - LEADING * size
    segments = []
    parts = _BOX[ch]
    if "u" in parts:
        segments.append((centre, middle, centre, top))
    if "d" in parts:
        segments.append((centre, bottom, centre, middle))
    if "l" in parts:
        segments.append((left, middle, centre, middle))
    if "r" in parts:
        segments.append((centre, middle, left + advance, middle))
    path = " ".join(f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l"
                    for x1, y1, x2, y2 in segments)
    return f"{0.07 * size:.2f} w 0 J {path} S"


def _escaped(text):
    """Text as a PDF string in WinAnsiEncoding, without the parentheses."""
    out = []
    for byte in text.encode("cp1252"):
        if byte in b"()\\":
            out.append("\\" + chr(byte))
        elif 32 <= byte < 127:
            out.append(chr(byte))
        else:
            out.append(f"\\{byte:03o}")
    return "".join(out)


def _text_string(text):
    """Text as a PDF text string, for the document's title."""
    return "<FEFF" + text.encode("utf-16-be").hex().upper() + ">"
