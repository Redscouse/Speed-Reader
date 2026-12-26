"""Turn a web page, PDF, Word document or text file into plain story text."""
import io
import os
import re
from collections import Counter
from urllib.parse import unquote, urlparse

MAX_BYTES = 40 * 1024 * 1024
FILE_TYPES = (".pdf", ".docx", ".txt", ".md", ".html", ".htm")


class LoadError(Exception):
    """A problem worth showing to the reader in plain words."""


# Short stand-alone lines that sites leave inside the article body. Each must
# match the whole line, so a sentence that merely contains the words is kept.
_JUNK_LINE = re.compile(
    r"""^\W*(?:
        advert(?:isement|isment)?s? | sponsored(?:\ content)? | promoted
      | (?:story|article)\ continues\ below(?:\ advertisement)?
      | (?:scroll|continue)\ (?:down\ )?(?:to|reading)(?:\ (?:continue|below|the\ main\ story))?
      | skip\ (?:past\ )?(?:advertisement|ad|newsletter\ promotion|to\ (?:main\ )?content)
      | (?:read\ more|related|see\ also|recommended|more\ (?:on\ this|stories|from\ .{1,40}))
      | (?:read\ more|related|see\ also|recommended|most\ read)\s*:\s*.{1,160}
      | sign\ up\ (?:for|to)\ .{0,80}newsletters?.{0,60}
      | subscribe(?:\ (?:now|today|to\ .{1,60}))?
      | share(?:\ (?:this|on|via)\ .{1,40})? | copy\ link | (?:save|print)(?:\ (?:this\ )?(?:article|story))?
      | follow\ us(?:\ on\ .{1,60})?
    )\W*$""",
    re.I | re.X,
)


def looks_like_url(text):
    text = text.strip()
    if not text or re.search(r"\s", text):
        return False
    if re.match(r"https?://[^/]+", text, re.I):
        return True
    return bool(re.match(r"(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/\S*)?$", text, re.I)
                and not text.lower().endswith(FILE_TYPES + (".doc",)))


def load(source):
    """Return (title, text) for a link or a file path."""
    source = source.strip().strip('"').strip()
    if source.lower().startswith("file:"):
        from urllib.request import url2pathname
        source = url2pathname(urlparse(source).path)
    if os.path.isfile(source):
        return _load_file(source)
    if looks_like_url(source):
        if not re.match(r"https?://", source, re.I):
            source = "https://" + source
        return _load_url(source)
    raise LoadError("That is not a web link, and no file was found at that location.")


def _load_file(path):
    if os.path.getsize(path) > MAX_BYTES * 5:
        raise LoadError("That file is too large to open.")
    with open(path, "rb") as handle:
        data = handle.read()
    return _from_bytes(data, os.path.basename(path), os.path.splitext(path)[1].lower())


def _from_bytes(data, name, ext, url=None):
    stem = os.path.splitext(name)[0]
    if data[:1024].lstrip().startswith(b"%PDF"):
        title, text = stem, from_pdf(data)
    elif ext == ".docx":
        title, text = stem, from_docx(data)
    elif ext == ".doc" or data[:4] == b"\xd0\xcf\x11\xe0":
        raise LoadError("This is an older .doc file. Open it in Word, use Save As to make "
                        "a .docx, then load that.")
    elif ext in (".html", ".htm"):
        title, text = from_html(data, url)
        title = title or stem
    elif ext in (".txt", ".md", ""):
        title, text = stem, tidy(_decode(data))
    else:
        raise LoadError("That file type is not supported. Use PDF, .docx, .txt or .html.")
    if not text.strip():
        raise LoadError("No text was found in that document.")
    return title, text


def _load_url(url):
    import certifi
    import urllib3

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SpeedReader/1.0",
        "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-GB,en;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    }
    proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    options = dict(ca_certs=os.environ.get("SSL_CERT_FILE") or certifi.where(),
                   timeout=urllib3.Timeout(connect=10, read=25),
                   retries=urllib3.Retry(2, redirect=8, status=0))
    http = urllib3.ProxyManager(proxy, **options) if proxy else urllib3.PoolManager(**options)
    try:
        response = http.request("GET", url, headers=headers, preload_content=False)
        try:
            data = response.read(MAX_BYTES + 1, decode_content=True)
        finally:
            response.release_conn()
    except urllib3.exceptions.HTTPError:
        raise LoadError("Could not reach that page. Check the link and your internet connection.")
    if response.status in (401, 402, 403, 429, 451):
        raise LoadError("That site refused the request (it blocks apps or needs a sign-in). Open "
                        "the page in your browser, copy the article and paste it below.")
    if response.status >= 400:
        raise LoadError("The site answered with error %d for that link." % response.status)
    if len(data) > MAX_BYTES:
        raise LoadError("That page is too large to load.")

    kind = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    name = unquote(os.path.basename(urlparse(url).path)) or urlparse(url).netloc
    if kind == "text/plain":
        return _from_bytes(data, name, ".txt", url)
    if "wordprocessingml" in kind or (name.lower().endswith(".docx") and data[:2] == b"PK"):
        return _from_bytes(data, name, ".docx", url)
    if "html" in kind or not kind or data[:4] == b"%PDF":
        return _from_bytes(data, name, ".html", url)
    if name.lower().endswith(FILE_TYPES):
        return _from_bytes(data, name, os.path.splitext(name)[1].lower(), url)
    raise LoadError("That link is not an article, PDF or Word document.")


def from_html(data, url=None):
    """Return (title, story) with menus, adverts, related links and comments removed."""
    import trafilatura

    options = dict(url=url, include_comments=False, include_tables=False,
                   include_formatting=False, include_links=False)
    text = trafilatura.extract(data, favor_precision=True, **options) or ""
    if len(text.split()) < 80:
        # The strict pass can come back almost empty on unusual layouts.
        relaxed = trafilatura.extract(data, **options) or ""
        if len(relaxed.split()) > 1.5 * len(text.split()):
            text = relaxed
    lines = [line.strip() for line in text.splitlines()]
    text = "\n\n".join(line for line in lines if line and not _JUNK_LINE.match(line))
    if len(text.split()) < 25:
        raise LoadError("No article was found on that page. It may need a sign-in or build its "
                        "text with scripts. Copy the article in your browser and paste it below.")
    meta = trafilatura.extract_metadata(data, default_url=url)
    return (meta.title if meta and meta.title else ""), text


def from_pdf(data):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise LoadError("That PDF is password protected.")
        pages = [(page.extract_text() or "").splitlines() for page in reader.pages]
    except LoadError:
        raise
    except (PyPdfError, ValueError, KeyError, TypeError, AttributeError, ImportError):
        raise LoadError("That PDF could not be read. It may be damaged or protected.")
    text = join_pdf_pages(pages, _lines_before_gaps(reader))
    if not text.strip():
        raise LoadError("That PDF has no text in it. It looks like a scan (pictures of pages).")
    return text


def _squash(line):
    return re.sub(r"\s+", "", line)


def _lines_before_gaps(reader):
    """Lines with extra white space under them, which is where paragraphs end."""
    before, total = set(), 0
    for page in reader.pages:
        try:
            rows = page.extract_text(extraction_mode="layout").splitlines()
        except Exception:                         # only a hint, so never worth failing over
            continue
        for row, below in zip(rows, rows[1:]):
            if row.strip():
                total += 1
                if not below.strip():
                    before.add(_squash(row))
    # Widely spaced text has a gap under every line, which says nothing.
    return before if len(before) < 0.6 * total else set()


def join_pdf_pages(pages, gaps=()):
    """Drop running headers, footers and page numbers, then rebuild the paragraphs."""
    pages = [[line.strip() for line in page if line.strip()] for page in pages]
    pages = [page for page in pages if page]

    def shape(line):
        return re.sub(r"\d+", "#", line.lower())

    def edges(page):
        return set(range(min(2, len(page)))) | set(range(max(0, len(page) - 2), len(page)))

    seen = Counter()
    for page in pages:
        seen.update({shape(page[i]) for i in edges(page)})
    repeated = {s for s, n in seen.items() if n >= 2 and n >= 0.4 * len(pages)}
    number = re.compile(r"^\W*(?:page\s*)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\W*$", re.I)

    lines = []
    for page in pages:
        edge = edges(page)
        lines += [line for i, line in enumerate(page)
                  if not (i in edge and (shape(line) in repeated or number.match(line)))]
    if not lines:
        return ""

    widths = sorted(len(line) for line in lines)
    full = widths[int(len(widths) * 0.8)]
    out = lines[0]
    for previous, line in zip(lines, lines[1:]):
        if re.search(r"[^\W\d_]-$", out) and line[0].islower():
            out = out[:-1] + line               # a word broken across two lines
        elif ((_squash(previous) in gaps and (previous[-1] in ".!?:\"'\u201d\u2019"
                                              or line[0].isupper()))
              or (len(previous) < 0.88 * full and line[0].isupper()
               and previous[-1] in ".!?\"'\u201d\u2019")
              or (len(previous) < 0.7 * full and (line[0].isupper() or previous[-1] == ":"))):
            out += "\n\n" + line                # a short line ends a paragraph or is a heading
        else:
            out += " " + line
    return tidy(out)


def from_docx(data):
    import zipfile

    import docx
    from docx.opc.exceptions import OpcError
    from docx.oxml.ns import qn

    try:
        body = docx.Document(io.BytesIO(data)).element.body
    except (OpcError, zipfile.BadZipFile, KeyError, ValueError):
        raise LoadError("That Word document could not be opened. It may be damaged or "
                        "password protected.")
    fallback = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
    para, text_tag = qn("w:p"), qn("w:t")
    spaces = {qn("w:tab"), qn("w:br"), qn("w:cr")}
    paragraphs = []
    # Walk the XML so tables, text boxes and tracked insertions are all included.
    for p in body.iter(para):
        parts = []
        for node in p.iter(text_tag, *spaces):
            if next(node.iterancestors(para)) is not p:
                continue
            if next(node.iterancestors(fallback), None) is not None:
                continue
            if node.tag in spaces:
                if node.getparent().tag == qn("w:r"):
                    parts.append(" ")
            else:
                parts.append(node.text or "")
        paragraphs.append("".join(parts).strip())
    return tidy("\n\n".join(p for p in paragraphs if p))


def _decode(data):
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", "replace")


def tidy(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\u00ad", "").replace("\u200b", "")
    text = re.sub(r"[^\S\n]+", " ", text)
    return re.sub(r" ?\n(?: ?\n)+ ?", "\n\n", text).strip()
