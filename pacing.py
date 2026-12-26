"""Words, timing and focus letter. No window code, so it can be tested alone."""
import re
from collections import namedtuple

MIN_WPM, MAX_WPM = 60, 1000

# line and columns match the text box: line counts from 1, columns from 0.
Word = namedtuple("Word", "text line start end para_end")

_TOKEN = re.compile(r"[^\s\u2014]+\u2014*|\u2014+")
_ONLY_MARKS = re.compile(r"^[\u2014\u2013\-\u2022\u00b7*|_]+$")
_ABBREVIATION = re.compile(r"^(?:mr|mrs|ms|dr|prof|st|vs|e\.g|i\.e|[a-z])\.$", re.I)


def split_words(text):
    words = []
    for number, line in enumerate(text.split("\n"), 1):
        found = [m for m in _TOKEN.finditer(line) if not _ONLY_MARKS.match(m.group())]
        for m in found:
            words.append(Word(m.group(), number, m.start(), m.end(), m is found[-1]))
    return words


def ends_sentence(word):
    core = word.text.rstrip("\"')]\u201d\u2019")
    return core.endswith((".", "!", "?", "\u2026")) and not _ABBREVIATION.match(core)


def beats(word, natural):
    """How long a word stays up, counted in words at the chosen speed.

    With natural pauses on, a sentence end adds one extra beat and a paragraph
    end two; long words and numbers get up to half a beat more. Everything is
    relative, so the pauses shrink and grow with the words per minute.
    """
    if not natural:
        return 1.0
    extra = min(0.5, 0.06 * max(0, sum(c.isalnum() for c in word.text) - 7))
    if any(c.isdigit() for c in word.text):
        extra = max(extra, 0.4)
    return 1 + extra + (2 if word.para_end else 1 if ends_sentence(word) else 0)


def gentle_speed(wpm, words_shown, ramp=20):
    """Speed for the first words after pressing Play: 60% rising to the full speed."""
    return wpm * min(1.0, 0.6 + 0.4 * words_shown / ramp)


def focus_index(text):
    """Index of the letter the eye should rest on, a little left of the middle."""
    letters = [i for i, c in enumerate(text) if c.isalnum()]
    if not letters:
        return len(text) // 2
    n = len(letters)
    return letters[0 if n == 1 else 1 if n <= 5 else 2 if n <= 9 else 3 if n <= 13 else 4]


def sentence_start(words, index):
    """Start of this sentence, or of the one before if already at the start."""
    i = max(0, index - 1)
    while i > 0 and not (ends_sentence(words[i - 1]) or words[i - 1].para_end):
        i -= 1
    return i


def next_sentence(words, index):
    for i in range(index, len(words) - 1):
        if ends_sentence(words[i]) or words[i].para_end:
            return i + 1
    return len(words) - 1


def snippet(words, index, size=6):
    return " ".join(w.text for w in words[index:index + size])


def find_snippet(words, index, wanted):
    """Where the remembered words are now, allowing for text trimmed or added before them."""
    if not wanted:
        return 0
    size = len(wanted.split(" "))
    for i in sorted(range(len(words)), key=lambda i: abs(i - index)):
        if words[i].text == wanted.split(" ", 1)[0] and snippet(words, i, size) == wanted:
            return i
    return 0
