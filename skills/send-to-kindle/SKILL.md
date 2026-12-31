---
name: send-to-kindle
description: Turn article links into EPUBs and deliver them to a jailbroken Kindle (Inkwell Books library). Use whenever the user sends a link (X/Twitter article, thread or post, Substack, Medium, blog post, any web page) and wants it on the Kindle, or says 'send this to my Kindle', 'kindle this', 'put this on my Kindle', 'read later on Kindle', or pastes one or more URLs with little else in the rekindle project. Also use to check whether an article arrived, to send an existing EPUB or PDF, or to fix the Kindle-side agent or the Cloudflare mailbox.
---

# Send articles to the Kindle

One command does the whole job: fetch the article, build an EPUB shaped for the Kindle's screen, deliver it.

```bash
uv run rekindle send '<url>' ['<url>' ...]
```

Run it from the rekindle checkout, or from anywhere with `uv run --project <path to the checkout> rekindle send …`.
On Windows, `.venv\Scripts\rekindle.exe send '<url>'` works too; there it always goes through the mailbox.

Report back what the command printed: the title, and whether it was `sent` (already on the Kindle) or
`queued` (the Kindle fetches it itself, usually within a minute of being awake on Wi-Fi). Pass on any `note`
line, such as a paywalled post that only yielded its preview. Do not claim it is on the Kindle when it was only queued.

## How delivery works

- **direct**: SSH straight to the Kindle over the USB cable or the same Wi-Fi. Instant, not on Windows.
- **mailbox**: upload to a private Cloudflare Worker (`rekindle-mailbox`, R2 bucket of the same name). An agent
  on the Kindle polls it about once a minute while awake, and right after waking, from whatever Wi-Fi it is on.
  It files each book into `/mnt/us/documents/Reading/Articles/` and seeds Inkwell's reader state so the book is listed
  first in Books under its real title, marked new.

The same agent reports the Kindle's real library to the mailbox (every book Books lists, with page and
progress), right after a delivery and otherwise within five minutes of a change. `GET /status` returns it as
`library`, next to `pending` and `delivered`, for anything that wants to show it (a dashboard, say).

`send` tries direct for a couple of seconds and falls back to the mailbox. Force one with `--route direct|mailbox`.

Settings live in `.env` at the top of the checkout (`REKINDLE_MAILBOX_URL`, `REKINDLE_TOKEN`; `.env.example` is the template). The token is a secret:
never print it, paste it into chat, or commit it. A machine without `.env` can build but not deliver.

## Other commands

```bash
rekindle status                      # what is waiting, what was delivered, and the Kindle's library with progress
rekindle build '<url>' -o DIR        # EPUB only, no delivery
rekindle push book.epub paper.pdf    # deliver a file you already have
rekindle setup-kindle                # reinstall the Kindle agent + its mailbox settings (needs USB or same Wi-Fi)
rekindle send '<url>' --title '…' --author '…' --no-images --keep DIR
```

## What each kind of link does

| Link | Source used | Limits |
|---|---|---|
| X Article, thread, post (`x.com/…/status/<id>` or `/article/<id>`) | FxTwitter API | A thread is the author's own posts only. `x.com/i/article/<id>` links may not resolve; ask for the post link. |
| Substack (`/p/<slug>`, custom domains, `open.substack.com/pub/…`) | the publication's `/api/v1/posts/<slug>` | Paid posts return the free preview only; the command prints a note. |
| Medium | the page, else the author's or publication's RSS feed | Medium blocks scripted fetches, and RSS only carries recent posts. Older posts need the browser fallback. |
| Anything else | the page, main content picked out by trafilatura | Pages drawn by JavaScript or behind a login come back as "no article text found". |

## When a page is blocked

`blocked <url>` means the site refused a scripted fetch. Do not try to get around bot checks. Instead read it
the way the user would: open the URL in a browser tool, take the page text, and write it to a small HTML file
(a `<h1>` title and the article as `<p>`, `<h2>`, `<blockquote>`, `<ul>` elements, at least a few paragraphs),
then:

```bash
rekindle send '<url>' --html /path/to/article.html --title 'Title' --author 'Author'
```

Only do this for pages the user can read themself. If it is paywalled and they are not signed in, say so.

## Checking and fixing

- **"Did it arrive?"** `rekindle status`. `waiting` means the Kindle has not picked it up yet: it is asleep,
  off Wi-Fi, or on a network with a login page.
- **Kindle never checks in** though awake and online: the agent may not be running. Plug the Kindle into the
  Mac and run `rekindle setup-kindle`. Its log is `/mnt/us/linux/rekindle/pull.log` on the device.
- **After an Inkwell image update** the boot hook `/etc/own/rc.d/rekindle-pull` is gone (it lives inside
  `alpine.img`); `rekindle setup-kindle` puts it back. The scripts and config on `/mnt/us/linux/rekindle/` survive.
- **Mailbox changes**: code is in `worker/`; deploy with `npx wrangler deploy` from there. Rotating the token
  means `wrangler secret put TOKEN`, updating `.env` on every sender, then `rekindle setup-kindle`.
- **How a book will look**: Books lays EPUBs out with MuPDF at 1072x1390. `kindle/` holds the device scripts,
  `rekindle/epub.py` the markup and CSS.

Related skills: **kindle-pw4-jailbreak** (USB SSH, first-time setup), **kindle-send-wifi** (plain file copy over
LAN).
