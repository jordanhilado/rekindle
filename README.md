# rekindle

Send an article to your Kindle with one command, and make the Kindle your own
while you are at it.

```bash
rekindle send 'https://example.com/a-long-read'
```

That fetches the article, turns it into a clean book sized for the Kindle's
screen, and puts it in your library. If the Kindle is nearby it arrives at
once. If not, it waits in a private mailbox and the Kindle collects it the
next time it is awake on Wi-Fi.

rekindle is for a **jailbroken Kindle Paperwhite 4** running
[Inkwell](https://github.com/pragyaangaur/inkwell), an open system that
replaces Amazon's software on the device. The repo also holds three extras for
that Kindle: a home screen, a way to open KOReader, and paintings for the
sleep screen.

| Home screen | Pull-down panel | Sleep screen |
| :---: | :---: | :---: |
| <img src="kindle/home/screens/home.png" width="160" alt="The home screen"> | <img src="kindle/home/screens/panel.png" width="160" alt="The pull-down panel"> | <img src="kindle/sleep-art/screens/02-magpie.png" width="160" alt="A sleep screen"> |
| Battery, date, time and the app list, drawn as a watch LCD | Frontlight, Wi-Fi, battery, Settings and Sleep | Monet's *The Magpie*, one of eight paintings |

## What you can do

- **Send articles.** Blog posts, Substack, Medium, and X posts, threads and
  articles. Several links at once is fine.
- **Send your own files.** An EPUB or PDF you already have goes the same way.
- **Send from anywhere.** The mailbox means your computer and your Kindle do
  not need to be on the same network.
- **See what arrived.** `rekindle status` lists what is waiting, what was
  delivered, and the books on the Kindle with how far you have read.
- **Use a different home screen.** A watch-style face with the time, the
  battery and your apps as a plain list.
- **Open KOReader from Inkwell.** It gets a tile on the home screen like any
  other app.
- **Wake up to a painting.** The sleep screen shows a different Monet each
  time.

Each part stands alone. You can use the article sender without the extras, or
any one extra without the rest.

## What you can change

| To change | Look in |
| --- | --- |
| The paintings on the sleep screen | `kindle/sleep-art/`: add your own pictures to `paintings/` and list them in `build.py` |
| How the home screen looks | `kindle/home/home.c`: sizes, greys and lettering. Its [README](kindle/home/README.md) is a guide |
| Which apps are on the home screen, and their order | `/etc/own/apps` on the Kindle, or drag a row on the screen |
| How an article looks as a book | `rekindle/epub.py`: the font sizes, spacing and what is kept from the page |
| Which sites get special handling | `rekindle/sources.py`: one function per kind of site |
| The folder articles are filed in | `kindle/rekindle-add` |
| How often the Kindle checks for new articles | `POLL_SECONDS` in the Kindle's `rekindle.conf` (60 by default) |
| The mailbox's size limit and history | The first lines of `worker/src/index.js` |

## What it can't do

- **Work on a stock Kindle.** The Kindle has to be jailbroken and running
  Inkwell. rekindle does not do that for you, though
  [a runbook](skills/kindle-pw4-jailbreak/SKILL.md) for a Mac is included.
- **Work on other models.** It has been run on one Paperwhite 4. Other Kindles
  have different screens and need different steps.
- **Read what you can't.** A paid post gives only its free preview. Pages
  behind a login, or drawn entirely by JavaScript, give nothing.
- **Get past sites that block scripts.** It stops and tells you. You can save
  the page from your own browser and send that file.
- **Reach a sleeping Kindle.** An article waits in the mailbox until the
  Kindle is awake and on Wi-Fi.
- **Send straight to the Kindle from Windows.** Windows always uses the
  mailbox.
- **Use Amazon's Send to Kindle.** Amazon's services do not run under Inkwell.
- **Promise the extras on current Inkwell.** The home screen and sleep screens
  were built for an older Inkwell release and are untried on newer ones.

## Getting started

You need the Kindle described above, a Mac with
[uv](https://docs.astral.sh/uv/), and, for the mailbox, a Cloudflare account.

**[docs/SETUP.md](docs/SETUP.md)** has every step: the SSH key, the mailbox,
the settings file, and installing each extra.

## What is in the repo

| Folder | What it is |
| --- | --- |
| `rekindle/` | The command: fetching, building the book, delivering it |
| `worker/` | The mailbox, a small Cloudflare Worker |
| `kindle/` | Everything that runs on the Kindle: the article agent, `home/`, `koreader/`, `sleep-art/` |
| `bin/` | Two helpers for running a command on the Kindle and copying a file to it |
| `skills/` | Guides written for [Claude Code](https://claude.com/claude-code): jailbreaking, sending files over Wi-Fi, sending articles |
| `docs/` | Setup |

## Before you use it

- This is a personal project, shared as it is.
- Jailbreaking can void a warranty, and a careless change can leave a device
  unusable. The runbook says how to undo each step, but you follow it at your
  own risk.
- Send yourself only what you are entitled to read.
- Not affiliated with or endorsed by Amazon. Kindle is a trademark of
  Amazon.com, Inc.

## Licence and credits

The code here is under the [MIT licence](LICENSE). It includes work by others,
under their own terms:

- `kindle/home/inkwell/`: files from
  [Inkwell](https://github.com/pragyaangaur/inkwell), MIT, by Pragyaan Gaur and
  Pietro Boccaletto. They were copied from the v1.2.3-pw4 release of
  [MrGenom/Inkwell-pw4](https://github.com/MrGenom/Inkwell-pw4). `stb_truetype.h`
  there is by Sean Barrett, public domain or MIT.
- `kindle/sleep-art/fonts/`: Inter and Cormorant, under the SIL Open Font
  License 1.1.
- `kindle/sleep-art/paintings/`: paintings by Claude Monet (1840–1926), which
  are in the public domain.

The jailbreak and KOReader are not in this repository. They come from
[kindlemodding.org](https://kindlemodding.org) and
[koreader.rocks](https://koreader.rocks).
