"""The Markdown the note understands, with no GTK in it.

The note shows only the result: markers are turned into styles and removed.
Positions are character offsets, the same ones a GtkTextBuffer counts.
"""
import json
import re

STYLES = ("bold", "italic", "underline", "strike", "code", "heading")

# (styles, pattern): group 1 opens, group 2 is the text, group 3 closes
RULES = [
    (("bold", "italic"), r"(\*\*\*)(?=\S)(.+?)(?<=\S)(\*\*\*)"),
    (("bold",), r"(?<!\*)(\*\*)(?=[^\s*])(.+?)(?<=[^\s*])(\*\*)(?!\*)"),
    (("italic",), r"(?<!\*)(\*)(?=[^\s*])([^*\n]+?)(?<=[^\s])(\*)(?!\*)"),
    (("strike",), r"(~~)(?=\S)(.+?)(?<=\S)(~~)"),
    (("code",), r"(`)([^`\n]+)(`)"),
]
HEADING = r"(?m)^(#{1,3} )"


def typed(text, cursor):
    """What the character just typed before `cursor` completed, or None.

    Returns (styles, start, inner start, inner end): the markers are
    text[start:inner start] and text[inner end:cursor].
    """
    line = text.rfind("\n", 0, cursor) + 1
    if re.fullmatch(r"#{1,3} ", text[line:cursor]):
        return ("heading",), line, cursor, cursor
    for styles, pattern in RULES:
        for match in re.finditer(pattern, text[line:cursor]):
            if match.end() == cursor - line:
                return styles, line + match.start(), line + match.start(2), line + match.end(2)
    return None


def parse(source):
    """Markdown to (plain text, [(style, start, end)])."""
    removed, found = set(), []
    for styles, pattern in RULES:
        for match in re.finditer(pattern, source):
            if removed.intersection(range(*match.span(1))):
                continue
            found += [(style, *match.span(2)) for style in styles]
            removed.update(range(*match.span(1)), range(*match.span(3)))
    for match in re.finditer(HEADING, source):
        end = source.find("\n", match.end())
        found.append(("heading", match.end(), len(source) if end < 0 else end))
        removed.update(range(*match.span(1)))
    plain = "".join(c for i, c in enumerate(source) if i not in removed)

    def moved(position):
        return position - sum(1 for i in removed if i < position)

    return plain, [(style, moved(start), moved(end)) for style, start, end in found]


def load(content):
    """The stored note; anything that is not ours is read as Markdown."""
    try:
        data = json.loads(content)
        return data["text"], [tuple(span) for span in data["spans"]]
    except (ValueError, KeyError, TypeError):
        return parse(content)


def dump(text, spans):
    return json.dumps({"text": text, "spans": spans})
