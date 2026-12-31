# Setting up rekindle

This takes a Kindle that already runs Inkwell to one that receives articles.
The extras at the end are optional and independent of each other.

## What you need

- A Kindle Paperwhite 4 that is jailbroken and runs
  [Inkwell](https://github.com/pragyaangaur/inkwell). The
  [jailbreak runbook](../skills/kindle-pw4-jailbreak/SKILL.md) covers getting
  there from a Mac.
- A Mac with [uv](https://docs.astral.sh/uv/) and Python 3.11 or newer.
  Windows can send through the mailbox, but cannot reach the Kindle directly.
- For the mailbox: a Cloudflare account with R2 turned on, and Node.js for
  `npx wrangler`. Without the mailbox, direct delivery still works.

## 1. Get the code

```bash
git clone <this repo> && cd rekindle
uv sync
```

Run `rekindle` from this checkout, as `uv run rekindle …`. It reads the
Kindle-side scripts from `kindle/`, so it is not meant to be installed from a
wheel.

## 2. Make an SSH key for the Kindle

The scripts look for `keys/kindle_ed25519` in the checkout, or the path in
`KINDLE_KEY`. `keys/` is ignored by git.

```bash
mkdir -p keys && ssh-keygen -t ed25519 -f keys/kindle_ed25519 -N ''
cp keys/kindle_ed25519.pub /Volumes/Kindle/linux/authorized_keys
```

The second line needs the Kindle mounted as a drive. Inkwell enrolls the key
the next time it boots.

## 3. Deploy the mailbox

```bash
cd worker
npx wrangler r2 bucket create rekindle-mailbox
npx wrangler deploy              # prints the Worker's URL
openssl rand -hex 32             # make a token
npx wrangler secret put TOKEN    # paste the token
```

Until the token is set, the Worker answers every request with 401. Every
request needs that token, so only you and your Kindle can use the mailbox.

## 4. Fill in the settings

Copy `.env.example` to `.env` and fill in the Worker's URL and the token.
`.env` is ignored by git; keep it that way.

## 5. Install the agent on the Kindle

With the Kindle on the USB cable or the same Wi-Fi:

```bash
uv run rekindle setup-kindle
```

This copies `kindle/rekindle-add` and `kindle/rekindle-pull` to
`/mnt/us/linux/rekindle/` on the Kindle, writes the mailbox settings beside
them, and adds a boot hook. An Inkwell image update removes the hook; run
`setup-kindle` again afterwards.

## 6. Send something

```bash
uv run rekindle send 'https://example.com/a-long-read'
```

It prints `sent` when the book went straight to the Kindle, or `queued` when it
is waiting in the mailbox.

## Commands

```
rekindle send '<url>' ['<url>' ...]    fetch, build a book, deliver it
rekindle send '<url>' --html page.html build from a page saved in a browser
rekindle build '<url>' -o DIR          build the book only
rekindle push book.epub paper.pdf      deliver a file you already have
rekindle status                        what is waiting, what arrived, the Kindle's library
rekindle setup-kindle                  install or refresh the agent on the Kindle
```

`send` and `build` also take `--title`, `--author` and `--no-images`. `send`
and `push` take `--route direct` or `--route mailbox` to force one way.

## How delivery works

- **Direct.** SSH to the Kindle over the USB cable or the same Wi-Fi. The book
  is in the library at once.
- **Mailbox.** The book is uploaded to the Worker, which keeps it in an R2
  bucket. The agent on the Kindle asks for new books about once a minute while
  awake, and right after waking. It files each one into
  `documents/Reading/Articles/` and writes Inkwell's reader state so the book
  is listed first, under its real title.

`send` tries direct for a couple of seconds and falls back to the mailbox.

## Where each kind of link comes from

| Link | Source used | Limits |
| --- | --- | --- |
| X article, thread or post | The FxTwitter API | A thread is the author's own posts only. |
| Substack, including custom domains | The publication's own posts API | A paid post gives its free preview, and says so. |
| Medium | The page, else the author's RSS feed | Medium blocks scripted fetches, and RSS carries recent posts only. |
| Anything else | The page, with the main text picked out by [trafilatura](https://github.com/adbar/trafilatura) | Pages drawn by JavaScript or behind a login have no text to find. |

When a site refuses a scripted fetch, `rekindle` says `blocked` and stops. It
does not try to get around bot checks. Save the page from your own browser and
pass it with `--html`.

## The extras

Each is installed from the Mac and can be reinstalled after an Inkwell image
update, which puts Inkwell's own versions back.

**The home screen.** Needs `brew install llvm lld`.

```bash
kindle/home/build
kindle/home/install            # --remove puts Inkwell's own home back
```

**KOReader on the home screen.** KOReader itself must already be installed on
the Kindle, in `/mnt/us/koreader`.

```bash
kindle/koreader/install
```

**The sleep screens.**

```bash
kindle/sleep-art/build.py      # makes the screens from paintings/
kindle/sleep-art/install       # --remove brings back Inkwell's night sky
```

## A note on sudo

The scripts that reach the Kindle over USB run `sudo -n ssh`, because macOS
only lets root use that link. They assume passwordless sudo. The
[jailbreak runbook](../skills/kindle-pw4-jailbreak/SKILL.md) explains the
tradeoff and how to undo it.
