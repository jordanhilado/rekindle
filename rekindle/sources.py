"""Fetch an article from a URL and return clean-ish HTML plus metadata.

Each site gets the most reliable public interface it offers:
  X / Twitter   the FxTwitter API (X Articles, threads and single posts)
  Substack      the publication's own /api/v1/posts/<slug>
  Medium        the page, else the author's RSS feed (Medium blocks scripts)
  anything else the page itself, main content picked out by trafilatura

A page that refuses scripted fetches raises NeedsBrowser: open it in a real
browser, save the HTML, and pass that file with --html.
"""
from __future__ import annotations

import html
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlparse

import requests

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Safari/605.1.15"
)
TIMEOUT = 30


class FetchError(Exception):
    """The article could not be fetched or had no usable content."""


class NeedsBrowser(FetchError):
    """The site blocks scripted fetches; a browser-saved copy is needed."""


@dataclass
class Article:
    url: str
    title: str
    html: str  # body fragment, not yet sanitized
    author: str = ""
    site: str = ""
    date: str = ""  # YYYY-MM-DD
    subtitle: str = ""
    cover: str = ""  # image URL
    notes: list[str] = field(default_factory=list)  # warnings worth showing the user


_session: requests.Session | None = None


def http() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        _session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    return _session


def esc(s: str) -> str:
    return html.escape(s or "", quote=True)


def iso_date(value) -> str:
    """Best-effort YYYY-MM-DD from an ISO string, an RFC 2822 date or a Unix time."""
    if not value:
        return ""
    try:
        if isinstance(value, (int, float)):
            return datetime.fromtimestamp(value, timezone.utc).strftime("%Y-%m-%d")
        s = str(value).strip()
        m = re.match(r"\d{4}-\d{2}-\d{2}", s)
        if m:
            return m.group(0)
        return parsedate_to_datetime(s).strftime("%Y-%m-%d")
    except Exception:
        try:  # "Fri Dec 19 20:45:52 +0000 2025"
            return datetime.strptime(str(value), "%a %b %d %H:%M:%S %z %Y").strftime("%Y-%m-%d")
        except Exception:
            return ""


# ---------------------------------------------------------------- dispatch


def fetch(url: str, saved_html: str | None = None) -> Article:
    """Fetch `url`. With `saved_html` (a page saved from a browser), skip the
    network and extract from that instead."""
    url = url.strip()
    if not re.match(r"https?://", url):
        url = "https://" + url
    if saved_html is not None:
        return from_html(url, saved_html)

    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    if host in X_HOSTS:
        return fetch_x(url)
    art = try_substack(url, host)
    if art:
        return art
    if host.endswith("medium.com") or host in MEDIUM_DOMAINS:
        return fetch_medium(url)
    return fetch_generic(url)


# ---------------------------------------------------------------- generic pages


def get_page(url: str) -> str:
    try:
        r = http().get(url, timeout=TIMEOUT, headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    except requests.RequestException as e:
        raise FetchError(f"could not reach {url}: {e}") from e
    blocked = r.status_code in (401, 403, 429, 503) or "cf-mitigated" in r.headers
    if blocked:
        raise NeedsBrowser(f"{urlparse(url).hostname} refused a scripted fetch (HTTP {r.status_code})")
    if r.status_code >= 400:
        raise FetchError(f"{url} answered HTTP {r.status_code}")
    if not r.encoding or r.encoding.lower() == "iso-8859-1":
        r.encoding = r.apparent_encoding or "utf-8"
    return r.text


def fetch_generic(url: str) -> Article:
    return from_html(url, get_page(url))


def from_html(url: str, page: str) -> Article:
    """Pick the article out of a whole HTML page."""
    import trafilatura
    from bs4 import BeautifulSoup

    meta = trafilatura.extract_metadata(page, default_url=url)
    body = trafilatura.extract(
        page,
        url=url,
        output_format="html",
        include_images=True,
        include_links=True,
        include_formatting=True,
        include_tables=True,
        include_comments=False,
        favor_recall=True,
    )
    soup = BeautifulSoup(page, "lxml")

    def og(*names: str) -> str:
        for n in names:
            tag = soup.find("meta", attrs={"property": n}) or soup.find("meta", attrs={"name": n})
            if tag and tag.get("content"):
                return tag["content"].strip()
        return ""

    if not body or len(BeautifulSoup(body, "lxml").get_text(strip=True)) < 200:
        raise FetchError(
            "no article text found on the page (it may be paywalled, a login wall, or drawn entirely by JavaScript)"
        )
    inner = BeautifulSoup(body, "lxml").body
    title = (meta.title if meta else "") or og("og:title", "twitter:title") or (soup.title.string if soup.title else "") or url
    site = (meta.sitename if meta else "") or og("og:site_name") or (urlparse(url).hostname or "").removeprefix("www.")
    return Article(
        url=url,
        title=title.strip(),
        html=inner.decode_contents() if inner else body,
        author=((meta.author if meta else "") or og("author", "article:author") or "").strip(),
        site=site.strip(),
        date=iso_date((meta.date if meta else "") or og("article:published_time")),
        subtitle="",
        cover=urljoin(url, (meta.image if meta else "") or og("og:image") or ""),
    )


# ---------------------------------------------------------------- Substack


def try_substack(url: str, host: str) -> Article | None:
    """Substack posts live at /p/<slug> on *.substack.com or a custom domain,
    and app share links at open.substack.com/pub/<name>/p/<slug>."""
    p = urlparse(url)
    m = re.match(r"^/pub/([^/]+)/p/([^/?#]+)", p.path)
    if host == "open.substack.com" and m:
        origin, slug = f"https://{m.group(1)}.substack.com", m.group(2)
    else:
        m = re.match(r"^/p/([^/?#]+)", p.path)
        if not m:
            return None
        origin, slug = f"{p.scheme}://{p.netloc}", m.group(1)
    try:
        r = http().get(f"{origin}/api/v1/posts/{slug}", timeout=TIMEOUT, headers={"Accept": "application/json"})
        post = r.json() if r.status_code == 200 else None
    except (requests.RequestException, ValueError):
        post = None
    if not isinstance(post, dict) or "body_html" not in post:
        if host.endswith("substack.com"):
            raise FetchError(f"Substack had no post at {url}")
        return None  # not a Substack site after all

    notes = []
    body = post.get("body_html") or ""
    if post.get("audience") not in (None, "everyone") and len(body) < len(post.get("truncated_body_text") or "") + 4000:
        notes.append("Paid-subscriber post: Substack only returned the free preview.")
    authors = ", ".join(b.get("name", "") for b in post.get("publishedBylines") or [] if b.get("name"))
    site = ""
    try:
        from bs4 import BeautifulSoup

        tag = BeautifulSoup(get_page(post.get("canonical_url") or url), "lxml").find("meta", attrs={"property": "og:site_name"})
        site = tag["content"].strip() if tag and tag.get("content") else ""
    except FetchError:
        pass
    return Article(
        url=post.get("canonical_url") or url,
        title=(post.get("title") or slug).strip(),
        html=body,
        author=authors,
        site=site or urlparse(origin).hostname.removeprefix("www."),
        date=iso_date(post.get("post_date")),
        subtitle=(post.get("subtitle") or "").strip(),
        cover=post.get("cover_image") or "",
        notes=notes,
    )


# ---------------------------------------------------------------- Medium

MEDIUM_DOMAINS = {
    "towardsdatascience.com", "betterprogramming.pub", "levelup.gitconnected.com", "uxdesign.cc",
    "javascript.plainenglish.io", "python.plainenglish.io", "blog.devgenius.io", "itnext.io",
    "medium.datadriveninvestor.com", "bootcamp.uxdesign.cc", "ai.plainenglish.io", "blog.stackademic.com",
}


def fetch_medium(url: str) -> Article:
    try:
        return fetch_generic(url)
    except NeedsBrowser:
        pass
    # Medium blocks scripted page fetches but serves RSS, which carries the
    # full text of an author's or publication's most recent posts.
    p = urlparse(url)
    host = (p.hostname or "").lower()
    parts = [s for s in p.path.split("/") if s]
    post_id = re.search(r"([0-9a-f]{8,16})$", parts[-1]) if parts else None
    feeds = []
    if host in ("medium.com", "www.medium.com") and parts:
        feeds.append(f"https://medium.com/feed/{parts[0]}")
    elif host.endswith(".medium.com"):
        feeds.append(f"https://medium.com/feed/@{host.split('.')[0]}")
    feeds.append(f"{p.scheme}://{p.netloc}/feed")
    for feed in feeds:
        art = _medium_from_feed(feed, url, post_id.group(1) if post_id else "")
        if art:
            return art
    raise NeedsBrowser("Medium refused a scripted fetch and the post is not in the author's recent RSS feed")


def _medium_from_feed(feed: str, url: str, post_id: str) -> Article | None:
    from lxml import etree

    try:
        r = http().get(feed, timeout=TIMEOUT)
        if r.status_code != 200:
            return None
        root = etree.fromstring(r.content)
    except Exception:
        return None
    ns = {"content": "http://purl.org/rss/1.0/modules/content/", "dc": "http://purl.org/dc/elements/1.1/"}
    channel_title = (root.findtext("channel/title") or "").replace(" - Medium", "").replace("Stories by ", "").replace(" on Medium", "")
    for item in root.iterfind("channel/item"):
        link = (item.findtext("link") or "") + " " + (item.findtext("guid") or "")
        if not post_id or post_id not in link:
            continue
        body = item.findtext("content:encoded", namespaces=ns)
        notes = []
        if not body:
            body = item.findtext("description") or ""
            notes.append("Member-only Medium post: the feed only carried a short preview.")
        return Article(
            url=url.split("?")[0],
            title=(item.findtext("title") or url).strip(),
            html=body,
            author=(item.findtext("dc:creator", namespaces=ns) or "").strip(),
            site=channel_title.strip() if "@" not in feed else "Medium",
            date=iso_date(item.findtext("pubDate")),
            notes=notes,
        )
    return None


# ---------------------------------------------------------------- X / Twitter

X_HOSTS = {
    "x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com", "fxtwitter.com", "vxtwitter.com",
    "fixupx.com", "fixvx.com", "nitter.net", "xcancel.com",
}
FX = "https://api.fxtwitter.com"


def _fx(path: str) -> dict:
    try:
        r = requests.get(f"{FX}{path}", timeout=TIMEOUT, headers={"User-Agent": "rekindle/0.1 (personal article-to-epub tool)"})
        data = r.json()
    except (requests.RequestException, ValueError) as e:
        raise FetchError(f"FxTwitter lookup failed: {e}") from e
    if r.status_code != 200 or data.get("code") != 200:
        raise FetchError(f"X post not available (FxTwitter said {data.get('code', r.status_code)}: {data.get('message', 'no message')})")
    return data


def fetch_x(url: str) -> Article:
    m = re.search(r"/(?:(?P<user>[A-Za-z0-9_]+)/)?(?:web/)?(?:status(?:es)?|article)/(?P<id>\d+)", urlparse(url).path)
    if not m:
        raise FetchError("that X link is not a post or an article (expected …/status/<id> or …/article/<id>)")
    user, tid = m.group("user") or "i", m.group("id")
    if user in ("i", "web"):
        user = "i"
    tweet = _fx(f"/{user}/status/{tid}")["tweet"]
    author = tweet.get("author") or {}
    name, handle = author.get("name") or "", author.get("screen_name") or ""
    canonical = tweet.get("url") or url
    date = iso_date(tweet.get("created_timestamp") or tweet.get("created_at"))

    article = tweet.get("article")
    if article and (article.get("content") or {}).get("blocks"):
        cover = ((article.get("cover_media") or {}).get("media_info") or {}).get("original_img_url") or ""
        return Article(
            url=canonical,
            title=(article.get("title") or "X Article").strip(),
            html=_draft_to_html(article["content"], article.get("media_entities") or []),
            author=name or handle,
            site=f"X (@{handle})" if handle else "X",
            date=iso_date(article.get("created_at")) or date,
            cover=cover,
        )

    # A plain post: pull in the rest of the author's thread when there is one.
    tweets = [tweet]
    try:
        thread = _fx(f"/2/thread/{tid}").get("thread") or []
        same = [t for t in thread if (t.get("author") or {}).get("screen_name") == handle]
        if len(same) > 1:
            tweets = same
    except FetchError:
        pass
    body = "\n".join(_tweet_html(t, numbered=len(tweets) > 1, n=i + 1) for i, t in enumerate(tweets))
    first = re.sub(r"\s+", " ", re.sub(r"https?://\S+", "", tweets[0].get("text") or "")).strip()
    title = (first[:77] + "…") if len(first) > 78 else (first or f"Post by @{handle}")
    kind = f"Thread, {len(tweets)} posts" if len(tweets) > 1 else "Post"
    return Article(
        url=canonical,
        title=title,
        html=body,
        author=name or handle,
        site=f"X (@{handle})" if handle else "X",
        date=date,
        subtitle=kind,
    )


def _text_html(text: str) -> str:
    """Plain post text to paragraphs, with bare URLs linked."""
    out = []
    for para in re.split(r"\n\s*\n", text.strip()):
        s = esc(para)
        s = re.sub(r"(https?://[^\s<]+)", r'<a href="\1">\1</a>', s)
        out.append("<p>" + s.replace("\n", "<br/>") + "</p>")
    return "\n".join(out)


def _tweet_html(t: dict, numbered: bool = False, n: int = 0, quoted: bool = False) -> str:
    parts = []
    text = (t.get("text") or "").strip()
    if text:
        parts.append(_text_html(text))
    media = t.get("media") or {}
    for ph in media.get("photos") or []:
        if ph.get("url"):
            parts.append(f'<figure><img src="{esc(ph["url"])}" alt="{esc(ph.get("altText") or "")}"/></figure>')
    for v in media.get("videos") or []:
        thumb = v.get("thumbnail_url")
        if thumb:
            parts.append(f'<figure><img src="{esc(thumb)}" alt="video"/><figcaption>Video, see the original post</figcaption></figure>')
    q = t.get("quote")
    if q and not quoted:
        qa = q.get("author") or {}
        parts.append(
            f'<blockquote><p><b>{esc(qa.get("name") or "")}</b> @{esc(qa.get("screen_name") or "")}</p>'
            f"{_tweet_html(q, quoted=True)}</blockquote>"
        )
    inner = "\n".join(parts)
    if numbered and not quoted:
        return f'<div class="post">{inner}</div><hr/>'
    return inner


def _u16(text: str) -> bytes:
    return text.encode("utf-16-le", "surrogatepass")


def _slice(units: bytes, a: int, b: int) -> str:
    return units[2 * a : 2 * b].decode("utf-16-le", "replace")


def _draft_inline(block: dict, entities: dict) -> str:
    """One Draft.js block's text with its bold/italic ranges and links applied.
    Draft.js offsets count UTF-16 code units, so the text is sliced as UTF-16."""
    units = _u16(block.get("text") or "")
    n = len(units) // 2
    styles = [set() for _ in range(n)]
    links = [None] * n
    for r in block.get("inlineStyleRanges") or []:
        for i in range(r["offset"], min(n, r["offset"] + r["length"])):
            styles[i].add(r["style"])
    for r in block.get("entityRanges") or []:
        ent = entities.get(str(r["key"]))
        if ent and ent.get("type") == "LINK":
            href = (ent.get("data") or {}).get("url")
            for i in range(r["offset"], min(n, r["offset"] + r["length"])):
                links[i] = href
    for u in (block.get("data") or {}).get("urls") or []:
        for i in range(u.get("fromIndex", 0), min(n, u.get("toIndex", 0))):
            links[i] = links[i] or u.get("text")

    out, i = [], 0
    tags = (("Bold", "b"), ("Italic", "i"), ("Strikethrough", "s"))
    while i < n:
        j = i
        while j < n and styles[j] == styles[i] and links[j] == links[i]:
            j += 1
        seg = esc(_slice(units, i, j)).replace("\n", "<br/>")
        for style, tag in tags:
            if style in styles[i]:
                seg = f"<{tag}>{seg}</{tag}>"
        if links[i]:
            seg = f'<a href="{esc(links[i])}">{seg}</a>'
        out.append(seg)
        i = j
    return "".join(out)


def _draft_to_html(content: dict, media_entities: list) -> str:
    """X Article body (Draft.js content state) to HTML."""
    raw = content.get("entityMap") or []
    if isinstance(raw, dict):
        entities = {str(k): v for k, v in raw.items()}
    else:
        entities = {str(e.get("key")): e.get("value") or {} for e in raw}
    media = {str(m.get("media_id")): m for m in media_entities}

    def atomic(block: dict) -> str:
        out = []
        for r in block.get("entityRanges") or []:
            ent = entities.get(str(r["key"])) or {}
            kind, data = ent.get("type"), ent.get("data") or {}
            if kind == "MEDIA":
                for item in data.get("mediaItems") or []:
                    info = (media.get(str(item.get("mediaId"))) or {}).get("media_info") or {}
                    src = info.get("original_img_url") or (info.get("preview_image") or {}).get("original_img_url")
                    if src:
                        cap = f"<figcaption>{esc(data.get('caption'))}</figcaption>" if data.get("caption") else ""
                        out.append(f'<figure><img src="{esc(src)}" alt=""/>{cap}</figure>')
            elif kind == "MARKDOWN":
                md = data.get("markdown") or ""
                code = re.sub(r"^```[^\n]*\n|\n```\s*$", "", md)
                out.append(f"<pre>{esc(code)}</pre>" if md.startswith("```") else f"<blockquote><p>{esc(md)}</p></blockquote>")
            elif kind == "TWEET" and data.get("tweetId"):
                try:
                    q = _fx(f"/i/status/{data['tweetId']}")["tweet"]
                    qa = q.get("author") or {}
                    out.append(
                        f'<blockquote><p><b>{esc(qa.get("name") or "")}</b> @{esc(qa.get("screen_name") or "")}</p>'
                        f"{_tweet_html(q, quoted=True)}</blockquote>"
                    )
                except FetchError:
                    out.append(f'<p><a href="https://x.com/i/status/{esc(data["tweetId"])}">Embedded post</a></p>')
            elif kind == "DIVIDER":
                out.append("<hr/>")
        return "\n".join(out)

    wrap = {
        "unstyled": "p", "header-one": "h2", "header-two": "h3", "header-three": "h4",
        "blockquote": "blockquote", "code-block": "pre",
    }
    out, open_list = [], None
    for block in content.get("blocks") or []:
        kind = block.get("type") or "unstyled"
        want = {"ordered-list-item": "ol", "unordered-list-item": "ul"}.get(kind)
        if open_list and open_list != want:
            out.append(f"</{open_list}>")
            open_list = None
        if want:
            if not open_list:
                out.append(f"<{want}>")
                open_list = want
            out.append(f"<li>{_draft_inline(block, entities)}</li>")
        elif kind == "atomic":
            out.append(atomic(block))
        else:
            inner = _draft_inline(block, entities)
            if not inner.strip():
                continue
            tag = wrap.get(kind, "p")
            out.append(f"<blockquote><p>{inner}</p></blockquote>" if tag == "blockquote" else f"<{tag}>{inner}</{tag}>")
    if open_list:
        out.append(f"</{open_list}>")
    return "\n".join(out)
