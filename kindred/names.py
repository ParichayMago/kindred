"""Working out a surname from a name written as one piece of text."""

_SUFFIXES = {"jr", "jnr", "junior", "sr", "snr", "senior",
             "ii", "iii", "iv"}

_PARTICLES = {"van", "von", "der", "den", "de", "del", "della", "di", "da",
              "du", "le", "la", "ten", "ter"}


def surname(name):
    """The surname, or "" for a one-word name such as "Mary".

    The surname is the last word, skipping Jr, Sr, III and so on, together
    with any particles before it ("van der Berg", "Le Fevre"). The first word
    is always taken as a given name.
    """
    words = name.split()
    while len(words) > 1 and words[-1].lower().rstrip(".,") in _SUFFIXES:
        words.pop()
    if len(words) < 2:
        return ""
    start = len(words) - 1
    while start > 1 and words[start - 1].lower() in _PARTICLES:
        start -= 1
    return " ".join(words[start:]).rstrip(",")
