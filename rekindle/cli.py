"""rekindle: send article links to the Kindle.

  rekindle send <url> [<url> ...]     fetch, build an EPUB, deliver it
  rekindle send <url> --html page.html   build from a page saved in a browser
  rekindle build <url> [-o DIR]       build the EPUB only
  rekindle push <file.epub|.pdf> ...  deliver a file you already have
  rekindle status                     what is waiting, and can the Kindle be reached
  rekindle setup-kindle               (re)install the Kindle-side agent over USB or Wi-Fi
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path

from . import deliver, epub, sources


def _build(url: str, out_dir: Path, args) -> epub.Built:
    saved = Path(args.html).read_text(encoding="utf-8", errors="replace") if getattr(args, "html", None) else None
    art = sources.fetch(url, saved_html=saved)
    if getattr(args, "title", None):
        art.title = args.title
    if getattr(args, "author", None):
        art.author = args.author
    built = epub.build(art, out_dir, images=not args.no_images)
    size = built.path.stat().st_size / 1024
    print(f"built  {built.filename}  ({built.words} words, {built.images} images, {size:.0f} KB)")
    for note in art.notes:
        print(f"note   {note}")
    return built


def cmd_send(args) -> int:
    failed = 0
    if args.html and len(args.urls) != 1:
        print("--html goes with exactly one URL", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix="rekindle-") as tmp:
        for url in args.urls:
            try:
                built = _build(url, Path(args.keep) if args.keep else Path(tmp), args)
                print(deliver.send(built.path, built.title, route=args.route))
            except sources.NeedsBrowser as e:
                failed += 1
                print(f"blocked {url}\n       {e}\n       Open it in a browser, save the page's HTML, then: rekindle send '{url}' --html <file>", file=sys.stderr)
            except (sources.FetchError, deliver.DeliveryError) as e:
                failed += 1
                print(f"failed {url}\n       {e}", file=sys.stderr)
    return 1 if failed else 0


def cmd_build(args) -> int:
    try:
        built = _build(args.url, Path(args.out), args)
    except sources.FetchError as e:
        print(f"failed {args.url}\n       {e}", file=sys.stderr)
        return 1
    print(built.path)
    return 0


def cmd_push(args) -> int:
    failed = 0
    for f in args.files:
        p = Path(f)
        if not p.is_file():
            print(f"no such file: {f}", file=sys.stderr)
            failed += 1
            continue
        try:
            print(deliver.send(p, args.title or p.stem.replace("_", " "), route=args.route))
        except deliver.DeliveryError as e:
            failed += 1
            print(f"failed {f}\n       {e}", file=sys.stderr)
    return 1 if failed else 0


def cmd_status(args) -> int:
    print(deliver.status())
    return 0


def cmd_setup_kindle(args) -> int:
    try:
        print(deliver.setup_kindle())
    except deliver.DeliveryError as e:
        print(f"failed {e}", file=sys.stderr)
        return 1
    return 0


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles default to a legacy code page
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="rekindle", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--html", help="build from this saved HTML page instead of fetching the URL")
        p.add_argument("--title", help="override the title")
        p.add_argument("--author", help="override the author")
        p.add_argument("--no-images", action="store_true", help="leave pictures out")

    route_help = "auto: straight to the Kindle if it is reachable, else the mailbox it polls (default)"
    s = sub.add_parser("send", help="fetch, build and deliver")
    s.add_argument("urls", nargs="+")
    s.add_argument("--route", choices=["auto", "direct", "mailbox"], default="auto", help=route_help)
    s.add_argument("--keep", metavar="DIR", help="also keep the EPUB in DIR")
    common(s)
    s.set_defaults(fn=cmd_send)

    b = sub.add_parser("build", help="build the EPUB only")
    b.add_argument("url")
    b.add_argument("-o", "--out", default=".", help="output directory")
    common(b)
    b.set_defaults(fn=cmd_build)

    p = sub.add_parser("push", help="deliver an existing book file")
    p.add_argument("files", nargs="+")
    p.add_argument("--title")
    p.add_argument("--route", choices=["auto", "direct", "mailbox"], default="auto", help=route_help)
    p.set_defaults(fn=cmd_push)

    st = sub.add_parser("status", help="mailbox queue and Kindle reachability")
    st.set_defaults(fn=cmd_status)

    sk = sub.add_parser("setup-kindle", help="install or refresh the Kindle-side agent and its mailbox settings")
    sk.set_defaults(fn=cmd_setup_kindle)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
