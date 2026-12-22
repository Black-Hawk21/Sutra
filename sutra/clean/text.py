"""From a raw body to tidy text in its original language, with quality flags."""
import html
import re
import unicodedata
import warnings
from html.parser import HTMLParser

from .units import LETTER, ascii_digits

with warnings.catch_warnings():        # it warns about an optional proxy library
    warnings.simplefilter("ignore")
    import trafilatura

WHOLE_PAGE = re.compile(r"<!doctype html|<html\b|<body\b", re.IGNORECASE)
ANY_TAG = re.compile(r"</?(p|div|br|span|a|b|i|strong|em|ul|ol|li|h[1-6]|table|img|article|"
                     r"section|blockquote|figure)\b[^>]*>", re.IGNORECASE)
CUT = re.compile(r"(?:…|\.\.\.)?\s*\[\+\d+ chars\]\s*$")          # NewsAPI
BOILERPLATE = re.compile(r"^(advertisement|also read|read more|read also|subscribe|follow us|"
                         r"click here|download (the|our) app|sign up|share this|recommended)\b",
                         re.IGNORECASE)
WORD = re.compile(rf"[{LETTER}]+")
# Indian scripts by Unicode block. Several languages share Devanagari, so "hi"
# here means "text in Devanagari" unless the source named the language.
SCRIPTS = [(0x0900, 0x097F, "hi"), (0x0980, 0x09FF, "bn"), (0x0A00, 0x0A7F, "pa"),
           (0x0A80, 0x0AFF, "gu"), (0x0B00, 0x0B7F, "or"), (0x0B80, 0x0BFF, "ta"),
           (0x0C00, 0x0C7F, "te"), (0x0C80, 0x0CFF, "kn"), (0x0D00, 0x0D7F, "ml"),
           (0x0600, 0x06FF, "ur")]
# Hindi written in Latin letters, common in market talk (Section 8.14).
HINDI_IN_LATIN = set("hai hain nahi nahin mein kya kyu kyon aur lekin par gira girega badhega "
                     "mast bahut accha acha yeh woh abhi karo hoga raha rahi rahe wala bhai "
                     "paisa ka ki ke ko se toh bhi".split())


class _Strip(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "blockquote",
             "article", "section"}
    HIDE = {"script", "style", "noscript", "template"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        self.hidden += tag in self.HIDE
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        self.hidden = max(0, self.hidden - (tag in self.HIDE))
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def tidy(body, partial=False):
    """(text, flags). An empty text means nothing readable was found."""
    flags = ["partial"] if partial else []
    if WHOLE_PAGE.search(body):
        text = trafilatura.extract(body, include_comments=False, deduplicate=False) or ""
        about = trafilatura.extract_metadata(body)
        if len(WORD.findall(text)) < 20:              # a menu or a log-in page
            flags.append("no_main_text")
        elif about and about.title and about.title not in text[:300]:
            text = f"{about.title}\n{text}"
    elif ANY_TAG.search(body):
        parser = _Strip()
        parser.feed(body)
        parser.close()
        text = "".join(parser.parts)
    else:
        text = html.unescape(body)
    text, cut = CUT.subn("", text)
    if cut:
        flags.append("partial")
    text = normalise(text)
    if len(WORD.findall(text)) < 5:
        flags.append("very_short")
    return text, sorted(set(flags))


def normalise(text):
    """Unicode forms, digits, spaces and advert lines. Joiners used inside
    Indian scripts are kept: removing them changes words."""
    text = ascii_digits(unicodedata.normalize("NFC", text))
    text = re.sub("[\u200b\u2060\ufeff\u00ad]", "", text)
    lines = [re.sub(r"\s+", " ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line and not
                     (BOILERPLATE.match(line) and len(line.split()) <= 15))


def language(text, claimed=None):
    letters = [ord(c) for c in text if c.isalpha()]
    if not letters:
        return "und"
    for low, high, code in SCRIPTS:
        if sum(low <= c <= high for c in letters) > 0.3 * len(letters):
            shares_script = code == "hi" and claimed in ("mr", "ne", "sa", "kok")
            return claimed if shares_script else code
    if claimed and re.fullmatch(r"[a-z]{2}(-\w+)?", claimed.lower()) and claimed[:2] != "en" \
            and claimed[:2].lower() not in {code for *_, code in SCRIPTS}:
        return claimed.lower()
    words = [w.lower() for w in WORD.findall(text)]
    hindi = [w for w in words if w in HINDI_IN_LATIN]
    if len(set(hindi)) >= 2 and len(hindi) >= 0.1 * len(words):
        return "hi-Latn"
    return "en"


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?।])\s+(?=\S)|\n", text) if s.strip()]


def passages(text, low=200, high=400):
    """Pieces of about low to high words. Each starts with the last sentence of
    the one before. A single sentence longer than high is cut."""
    parts = []
    for sentence in sentences(text):
        words = sentence.split()
        parts += [" ".join(words[i:i + high]) for i in range(0, len(words), high)]
    pieces, current, size = [], [], 0
    for part in parts:
        length = len(part.split())
        if current and (size >= low or size + length > high):
            pieces.append(" ".join(current))
            last = current[-1]
            fits = len(last.split()) + length <= high and len(current) > 1
            current, size = ([last], len(last.split())) if fits else ([], 0)
        current.append(part)
        size += length
    if current:
        pieces.append(" ".join(current))
    return pieces
