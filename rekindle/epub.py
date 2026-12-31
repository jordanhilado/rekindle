"""Build a small, clean EPUB from an Article.

The target is Inkwell's Books app on a Kindle Paperwhite 4: MuPDF lays the
book out on a 1072x1390 grey e-ink page. So images are fetched, made
greyscale and scaled to the screen, markup is cut down to what MuPDF's
HTML engine draws well, and the result is one XHTML file with a short
header, so the first page already has text on it.
"""
from __future__ import annotations

import base64
import io
import re
import unicodedata
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from .sources import Article, esc, http

SCREEN_W, SCREEN_H = 1072, 1390
MAX_IMAGES = 80
MAX_IMAGE_BYTES = 20 * 1024 * 1024

DROP_TAGS = {
    "script", "style", "noscript", "form", "button", "input", "select", "textarea", "svg", "nav",
    "link", "meta", "object", "embed", "canvas", "dialog", "template", "source", "track", "math",
}
KEEP_TAGS = {
    "p", "br", "hr", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "code", "ul", "ol", "li", "a",
    "b", "strong", "i", "em", "u", "s", "del", "sub", "sup", "figure", "figcaption", "img", "table",
    "thead", "tbody", "tr", "td", "th", "caption", "div", "dl", "dt", "dd", "small", "cite",
}
# Newsletter furniture that is not part of the article.
DROP_CLASS = re.compile(
    r"subscription-widget|subscribe-widget|button-wrapper|captioned-button|share-dialog|poll-embed|"
    r"install-substack-app|image-link-expand|paywall-|digest-post-embed|comments-|post-ufi|"
    r"newsletter-signup|social-share|related-posts|advert",
    re.I,
)

CSS = """\
h1 { font-size: 1.55em; line-height: 1.15; margin: 0 0 0.35em 0; text-align: left; }
h2 { font-size: 1.25em; line-height: 1.2; margin: 1.3em 0 0.45em 0; text-align: left; }
h3 { font-size: 1.1em; line-height: 1.2; margin: 1.1em 0 0.4em 0; text-align: left; }
h4, h5, h6 { font-size: 1em; margin: 1em 0 0.3em 0; text-align: left; }
p { margin: 0 0 0.75em 0; line-height: 1.4; }
p.sub { font-style: italic; font-size: 1.05em; text-align: left; margin-bottom: 0.5em; }
p.by { font-size: 0.78em; color: #333; text-align: left; margin-bottom: 0.3em; }
p.note { font-size: 0.78em; font-style: italic; text-align: left; }
div.head { border-bottom: 1px solid #000; margin-bottom: 1.1em; padding-bottom: 0.4em; }
blockquote { margin: 0.9em 0 0.9em 0.5em; padding-left: 0.8em; border-left: 3px solid #777; }
figure { margin: 1em 0; text-align: center; }
img { max-width: 100%; }
figcaption { font-size: 0.75em; font-style: italic; text-align: center; color: #333; margin-top: 0.3em; }
pre { font-family: monospace; font-size: 0.68em; line-height: 1.3; white-space: pre-wrap; background-color: #eee; padding: 0.6em; margin: 0.9em 0; text-align: left; }
code { font-family: monospace; font-size: 0.85em; }
pre code { font-size: 1em; }
ul, ol { margin: 0 0 0.8em 0; padding-left: 1.4em; }
li { margin-bottom: 0.3em; line-height: 1.4; }
table { border-collapse: collapse; font-size: 0.78em; margin: 1em 0; }
td, th { border: 1px solid #777; padding: 0.25em 0.45em; text-align: left; }
hr { border: none; border-top: 1px solid #888; margin: 1.3em 22%; }
a { color: #000; text-decoration: none; }
div.post { margin: 0; }
p.src { font-size: 0.7em; color: #333; text-align: left; margin-top: 0.4em; }
"""


@dataclass
class Built:
    path: Path
    title: str  # the title Inkwell's library should show
    filename: str
    images: int
    words: int


def safe_filename(title: str, author: str) -> str:
    """A FAT32-safe ASCII file name: 'Title - Author.epub'."""

    def fold(s: str) -> str:
        s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
        s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", s)
        return re.sub(r"\s+", " ", s).strip(" .")

    t, a = fold(title)[:80].strip(), fold(author)[:30].strip()
    name = f"{t} - {a}" if t and a else (t or a or "article")
    return name + ".epub"


# ---------------------------------------------------------------- images


def _img_url(img: Tag, base: str) -> str:
    """The best source for an <img>: the real one behind lazy-loading, and the
    largest srcset candidate that is not bigger than the screen needs."""
    src = ""
    for attr in ("data-src", "data-original", "data-lazy-src", "src"):
        v = (img.get(attr) or "").strip()
        if v and not v.startswith("data:image/gif") and not v.startswith("data:image/svg"):
            src = v
            break
    best, best_w = "", 0
    for cand in re.split(r",\s+(?=\S)", (img.get("srcset") or img.get("data-srcset") or "").strip()):
        m = re.match(r"(\S+)\s+(\d+)w", cand.strip())
        if m:
            w = int(m.group(2))
            if (best_w < 1000 and w > best_w) or (1000 <= w < best_w):
                best, best_w = m.group(1), w
    if best and (not src or best_w >= 600):
        src = best
    if not src:
        return ""
    return src if src.startswith("data:") else urljoin(base, src)


def _load(url: str) -> bytes | None:
    try:
        if url.startswith("data:"):
            head, _, payload = url.partition(",")
            return base64.b64decode(payload) if ";base64" in head else None
        r = http().get(url, timeout=25, stream=True, headers={"Accept": "image/jpeg,image/png,image/webp,image/*;q=0.8"})
        if r.status_code != 200:
            return None
        data = r.raw.read(MAX_IMAGE_BYTES + 1, decode_content=True)
        return data if len(data) <= MAX_IMAGE_BYTES else None
    except Exception:
        return None


def _to_jpeg(data: bytes) -> bytes | None:
    """Greyscale JPEG that fits the Kindle's page. None for icons, tracking
    pixels and anything that is not a readable picture."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(data))
        im.seek(0)
        if im.width < 64 or im.height < 64:
            return None
        if im.mode in ("RGBA", "LA", "P", "PA"):
            im = im.convert("RGBA")
            bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
            im = Image.alpha_composite(bg, im)
        im = im.convert("L")
        scale = min(1.0, SCREEN_W / im.width, SCREEN_H / im.height)
        if scale < 1.0:
            im = im.resize((max(1, round(im.width * scale)), max(1, round(im.height * scale))), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=82, optimize=True)
        return out.getvalue()
    except Exception:
        return None


def _fetch_images(urls: list[str]) -> dict[str, bytes]:
    def one(u: str):
        raw = _load(u)
        return u, (_to_jpeg(raw) if raw else None)

    with ThreadPoolExecutor(max_workers=8) as pool:
        return {u: jpg for u, jpg in pool.map(one, urls) if jpg}


def _image_key(url: str) -> str:
    """Identify the picture behind a CDN URL, so a cover that is also the
    article's first image is only shown once."""
    path = unquote(unquote(urlparse(url).path))
    return path.rsplit("/", 1)[-1].lower()


# ---------------------------------------------------------------- markup


def _clean(body_html: str, base: str) -> BeautifulSoup:
    soup = BeautifulSoup(f"<div id='rk-root'>{body_html}</div>", "lxml")
    root = soup.find(id="rk-root")

    for c in root.find_all(string=lambda s: isinstance(s, Comment)):
        c.extract()
    for el in root.find_all(True):
        if el.decomposed:
            continue
        cls = " ".join(el.get("class") or [])
        if el.name in DROP_TAGS or (cls and DROP_CLASS.search(cls)):
            el.decompose()
    for el in root.find_all(["iframe", "video", "audio"]):
        src = el.get("src") or ""
        if not src and el.find("source"):
            src = el.find("source").get("src") or ""
        if src.startswith("//"):
            src = "https:" + src
        if src.startswith("http"):
            p = soup.new_tag("p")
            a = soup.new_tag("a", href=src)
            a.string = f"[{'Video' if el.name != 'audio' else 'Audio'}: {urlparse(src).hostname}]"
            p.append(a)
            el.replace_with(p)
        else:
            el.decompose()

    # <picture> keeps only its <img>; a link that just wraps an image goes.
    for pic in root.find_all("picture"):
        img = pic.find("img")
        pic.replace_with(img) if img else pic.decompose()
    for a in root.find_all("a"):
        if a.find("img") and not a.get_text(strip=True):
            a.unwrap()

    for h in root.find_all("h1"):
        h.name = "h2"
    for a in root.find_all("a", class_=re.compile("footnote-anchor")):
        a.wrap(soup.new_tag("sup"))
    for el in root.find_all(["strong", "em"]):
        el.name = "b" if el.name == "strong" else "i"

    for el in list(root.find_all(True)):
        if el.name not in KEEP_TAGS:
            el.unwrap()
            continue
        keep = {}
        if el.name == "a":
            href = (el.get("href") or "").strip()
            if href and not href.startswith(("javascript:", "#")):
                keep["href"] = urljoin(base, href)
        elif el.name == "img":
            keep["src"] = _img_url(el, base)
            keep["alt"] = (el.get("alt") or "")[:300]
        elif el.name in ("td", "th"):
            for k in ("colspan", "rowspan"):
                if el.get(k):
                    keep[k] = el[k]
        if el.get("class") and el["class"][0] in ("post",):
            keep["class"] = "post"
        el.attrs = keep

    for a in root.find_all("a"):
        if not a.get("href"):
            a.unwrap()
    for img in root.find_all("img"):
        if not img.get("src"):
            img.decompose()
    # Empty wrappers left behind by the cuts above.
    for _ in range(3):
        for el in root.find_all(["p", "div", "figure", "li", "blockquote", "h2", "h3", "h4", "figcaption", "b", "i"]):
            if not el.decomposed and not el.get_text(strip=True) and not el.find(["img", "hr", "br"]):
                el.decompose()
    return soup


def _xhtml(el: Tag) -> str:
    s = el.decode_contents(formatter="minimal")
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", s)


def _human_date(iso: str) -> str:
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
        return f"{d.strftime('%b')} {d.day}, {d.year}"
    except ValueError:
        return ""


# ---------------------------------------------------------------- the book


def build(article: Article, out_dir: Path, images: bool = True) -> Built:
    soup = _clean(article.html, article.url)
    root = soup.find(id="rk-root")

    # Images: fetch, convert, and point the markup at the packaged copies.
    files: dict[str, bytes] = {}
    cover_name = ""
    imgs = root.find_all("img")
    if not images:
        for img in imgs:
            img.decompose()
    else:
        wanted = []
        for img in imgs[:MAX_IMAGES]:
            if img["src"] not in wanted:
                wanted.append(img["src"])
        for img in imgs[MAX_IMAGES:]:
            img.decompose()
        body_keys = {_image_key(u) for u in wanted}
        cover_url = article.cover if article.cover and _image_key(article.cover) not in body_keys else ""
        got = _fetch_images(wanted + ([cover_url] if cover_url else []))
        names: dict[str, str] = {}
        for u in wanted + ([cover_url] if cover_url else []):
            if u in got:
                names[u] = f"images/i{len(names) + 1:03d}.jpg"
                files[names[u]] = got[u]
        for img in imgs[:MAX_IMAGES]:
            name = names.get(img["src"])
            if name:
                img["src"] = name
            else:
                parent = img.parent
                img.decompose()
                if parent is not None and parent.name == "figure" and not parent.find("img"):
                    parent.decompose()
        cover_name = names.get(cover_url, "")

    # Headings get anchors for the table of contents.
    toc = []
    for i, h in enumerate(root.find_all(["h2", "h3"])):
        text = re.sub(r"\s+", " ", h.get_text(" ", strip=True))
        if text:
            h["id"] = f"s{i + 1}"
            toc.append((h["id"], text[:120], 1 if h.name == "h2" else 2))
    toc = toc[:80]

    words = len(root.get_text(" ", strip=True).split())
    minutes = max(1, round(words / 230))
    byline = " · ".join(x for x in (article.author, article.site, _human_date(article.date), f"{minutes} min read") if x)
    title = re.sub(r"\s+", " ", article.title).strip() or "Untitled"

    head = [f"<h1>{esc(title)}</h1>"]
    if re.search(r"\w", article.subtitle or ""):
        head.append(f'<p class="sub">{esc(article.subtitle)}</p>')
    head.append(f'<p class="by">{esc(byline)}</p>')
    for note in article.notes:
        head.append(f'<p class="note">{esc(note)}</p>')
    cover = f'<figure><img src="{cover_name}" alt=""/></figure>\n' if cover_name else ""
    saved = _human_date(datetime.now().strftime("%Y-%m-%d"))
    doc = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" lang="en">
<head><meta charset="utf-8"/><title>{esc(title)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>
<body>
<div class="head">
{chr(10).join(head)}
</div>
{cover}{_xhtml(root)}
<hr/>
<p class="src">{esc(article.url)}<br/>Saved {esc(saved)}</p>
</body>
</html>
"""
    # MuPDF needs well-formed XML; fall back to lxml's serializer if bs4's is not.
    from lxml import etree, html as lhtml

    try:
        etree.fromstring(doc.encode("utf-8"))
    except etree.XMLSyntaxError:
        tree = lhtml.fromstring(doc.split("<!DOCTYPE html>", 1)[1])
        doc = '<?xml version="1.0" encoding="utf-8"?>\n' + etree.tostring(tree, method="xml", encoding="unicode")
        if "xmlns=" not in doc[:300]:
            doc = doc.replace("<html", '<html xmlns="http://www.w3.org/1999/xhtml"', 1)

    book_id = uuid.uuid5(uuid.NAMESPACE_URL, article.url)
    stamp = datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = "".join(f'<item id="im{i}" href="{name}" media-type="image/jpeg"/>\n' for i, name in enumerate(files))
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="bookid">urn:uuid:{book_id}</dc:identifier>
<dc:title>{esc(title)}</dc:title>
<dc:creator>{esc(article.author or article.site or "Unknown")}</dc:creator>
<dc:publisher>{esc(article.site)}</dc:publisher>
<dc:source>{esc(article.url)}</dc:source>
<dc:language>en</dc:language>
{f"<dc:date>{esc(article.date)}</dc:date>" if article.date else ""}
<meta property="dcterms:modified">{stamp}</meta>
</metadata>
<manifest>
<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
<item id="css" href="style.css" media-type="text/css"/>
<item id="article" href="article.xhtml" media-type="application/xhtml+xml"/>
{manifest}</manifest>
<spine toc="ncx"><itemref idref="article"/></spine>
</package>
"""
    entries = [("", title, 1)] + toc
    nav_items = "".join(
        f'<li><a href="article.xhtml{"#" + i if i else ""}">{esc(t)}</a></li>\n' for i, t, _ in entries
    )
    nav = f"""<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="en">
<head><meta charset="utf-8"/><title>Contents</title></head>
<body><nav epub:type="toc"><h1>Contents</h1><ol>
{nav_items}</ol></nav></body>
</html>
"""
    points = "".join(
        f'<navPoint id="n{n}" playOrder="{n}"><navLabel><text>{esc(t)}</text></navLabel>'
        f'<content src="article.xhtml{"#" + i if i else ""}"/></navPoint>\n'
        for n, (i, t, _) in enumerate(entries, 1)
    )
    ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
<head><meta name="dtb:uid" content="urn:uuid:{book_id}"/></head>
<docTitle><text>{esc(title)}</text></docTitle>
<navMap>
{points}</navMap>
</ncx>
"""
    container = """<?xml version="1.0" encoding="utf-8"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>
"""
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = safe_filename(title, article.author or article.site)
    path = out_dir / filename
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED)
        text = {"META-INF/container.xml": container, "OEBPS/content.opf": opf, "OEBPS/nav.xhtml": nav,
                "OEBPS/toc.ncx": ncx, "OEBPS/style.css": CSS, "OEBPS/article.xhtml": doc}
        for name, content in text.items():
            z.writestr(name, content, compress_type=zipfile.ZIP_DEFLATED)
        for name, data in files.items():
            z.writestr("OEBPS/" + name, data, compress_type=zipfile.ZIP_STORED)
    return Built(path=path, title=title, filename=filename, images=len(files), words=words)
