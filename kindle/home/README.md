# The Kindle's home screen, and how to change Inkwell's own programs

This folder holds the Kindle's home screen: Inkwell's `home` program, redrawn
as the LCD of a digital watch (30 December 2026). It is also the worked example
for any later request to change how Inkwell itself looks or behaves. Read this
before starting one.

![The home screen](screens/home.png)

## Everyday use

Run these from the Mac. USB is used when the cable is in, Wi-Fi otherwise.

| Command | What it does |
| --- | --- |
| `kindle/home/build` | Compiles `home.c` into `out/home`. |
| `kindle/home/install` | Puts `out/home` on the Kindle and restarts the home screen. |
| `kindle/home/install --remove` | Puts Inkwell's own home screen back. |
| `kindle/home/build --stock` | Compiles Inkwell's unchanged home into `out/home.stock`. |

Everything installed lives inside `alpine.img`, so **an Inkwell image update
brings the stock home back**. Run `kindle/home/install` again afterwards, as
with `kindle/koreader/install` and `kindle/sleep-art/install`.

## What the screen is

- **Face:** plain black around a grey LCD, with one thin trim line and no text.
- **Strip:** the battery as a bar graph from 0 to 100, and flags that show only
  when true: `WIFI`, `USB` (a computer is on the cable), `CHG`, `FULL`.
- **Date and clock:** dot-matrix date, seven-segment time, 24-hour.
- **Apps:** the lines of `/etc/own/apps`, as dot-matrix words in capitals. Tap
  to open. Drag one onto another row to reorder; the order is saved.
- **Panel:** swipe down from the top edge or tap the strip. It has the
  frontlight (drag along the bar graph), the Wi-Fi network and address, the
  battery, and `SETTINGS` and `SLEEP` keys. Swipe up or tap below it to close.

![The pull-down panel](screens/panel.png)

Up to six apps get full-height rows. More apps make the rows shorter and the
words smaller, up to the sixteen the app list holds.

## How Inkwell is put together

These are the facts a change needs. They were read from the source and checked
on the Kindle.

- **Source.** Inkwell is open (MIT): <https://github.com/pragyaangaur/inkwell>.
  The Kindle runs v1.2.3-pw4, an early Paperwhite 4 repackaging from
  <https://github.com/MrGenom/Inkwell-pw4>, commit `50292d4`. The files in
  `inkwell/` are from that commit, and Inkwell's own repository has moved on
  since.
- **One file per program.** Each screen is one C file in `src/ui/` (`home.c`,
  `books.c`, `files.c`, `settings.c`, `wifi.c` and so on), compiled into one
  static binary in `/usr/local/bin/` on the Kindle. There is no shared library
  and no toolkit: changing a screen means rebuilding that one binary.
- **Shared headers.** All of them include the same headers, copied unchanged
  into `inkwell/` here:

  | Header | What it gives |
  | --- | --- |
  | `eink.h` | The framebuffer, screen updates and waveforms, text (stb_truetype), touch and power-button events, idle sleep. |
  | `gfx.h` | Anti-aliased shapes: `disc`, `ring`, `arc`, `line`, `rrect_fill`, `rrect_line`, `poly_fill`. |
  | `ui.h` | Widgets: page header, `pill` buttons, press feedback, toast, on-screen keyboard. |
  | `sleep.h` | The sleep screen and suspend, and the `dashboard --sleep` hook the Monet screens use. |
  | `board.h` | Paperwhite 3 and 4 differences: frontlight and battery paths. |

- **The screen.** 1072 x 1448, one grey byte a pixel, 1088 bytes a row, and
  the panel shows 16 levels (multiples of `0x11`). Fonts are in
  `/usr/share/fonts/inkwell/` (Inter, Cormorant, Caveat, JetBrains Mono).
- **Who runs home.** `/sbin/own-init` (a shell script) starts `home` and starts
  it again a second after it exits. Its exit code is a request: 10 stock Kindle
  UI, 11 reboot, 12 power off. Settings returns those codes and home passes
  them on.
- **The crash guard.** If home exits within 30 seconds of starting, five times
  in a row, own-init gives up, hands the Kindle to the stock UI and leaves the
  next boot stock. **Leave more than 30 seconds between restarts of home.**
- **Not part of home.** SSH, Wi-Fi, the clock sync and the article puller
  (`/etc/own/rc.d/`) are started by own-init. A broken home cannot stop them,
  so SSH is still there to undo it.
- **The app list.** `/etc/own/apps` has one `Label|icon|command` line per app.
  This home ignores the icon and keeps it in the file, because
  `kindle/koreader/install` and Inkwell's own tools write that format.

## The method that worked

1. **Find the source and read the one file.** `home.c` is about 400 lines.
   Only its layout and drawing functions needed to change.
2. **Prove the build with the stock program first.** `build --stock`, then run
   it on the Kindle and compare with what was there. This separates "my
   toolchain is wrong" from "my code is wrong".
3. **Mock the look on the Mac before writing C.** `dev/mockup.py` draws the
   screens with Pillow at the real size, in the 16 grey levels. Two rounds of
   design were settled this way in minutes each.
4. **Write the new program beside the stock one.** `home.c` here keeps the
   config, launching, exit-code and sleep code as it was and replaces the
   drawing. The stock file stays in `inkwell/home.c` to compare against.
5. **Trial it without installing.** `dev/trial start` runs the new binary with
   the real home paused underneath. Drive it with Inkwell's `tap` tool and look
   with `dev/shot`.
6. **Install with a checksum and a backup, then prove the undo.** `install`
   checks the copy arrived whole, keeps the stock binary as `home.inkwell`, and
   `install --remove` was run once for real to see the stock home return.

What was checked on the Kindle this way: all three screens, the pressed row,
dragging the light, opening and leaving Books and Settings, a full KOReader
round trip, reordering, a ten-app list with one long name, Settings > Restart
(exit code 11), and the `SLEEP` key and waking (the Monet screen showed).

## The build

`build` does what Inkwell's own `tools/kcc` does, on macOS:

- **Compiler:** Homebrew `llvm` (clang with the ARM target) and `lld`
  (`brew install llvm lld`). Apple's clang has no ELF linker.
- **Sysroot:** musl, the kernel headers and compiler-rt, taken from Alpine
  3.24's armv7 packages and unpacked into `.sysroot/` on the first run.
- **Target:** `armv7-alpine-linux-musleabihf`, hard float, static, about
  120 KB stripped.

To build another Inkwell program the same way, copy its `.c` file from the
source next to the headers and change the `src=` and `out=` lines in `build`.

## Tools in `dev/`

| Tool | Use |
| --- | --- |
| `dev/kindle-sh 'cmd'` | Runs a root command on the Kindle and leaves stdin alone, so a file can be piped through it. |
| `dev/shot [file.png]` | Screenshots the framebuffer into a PNG. |
| `dev/trial start`, `log`, `stop` | Runs `out/home` beside the paused real home, shows its output and exit code, and ends the trial. |
| `dev/mockup.py FONTS OUT` | Draws the design mockups. `FONTS` is the `fonts/` folder of a clone of the Inkwell source. |

On the Kindle, `tap x y`, `tap drag x0 y0 x1 y1 [steps]` and `tap power` inject
touches and the power button.

## Rules for drawing on this panel

- **A2 is fast and black-and-white only.** It takes about 190 ms and turns
  every grey to black or white. Use it for press feedback, and make the pressed
  state pure black and white. Here a held row is redrawn reversed.
- **Greys are slow.** A grey update takes about 650 ms. The light slider moves
  the frontlight at once and redraws its bars at most every 700 ms.
- **Use `flip()` for a whole page.** It updates without a flash and flashes
  every sixth page to clear ghosting. `flip_flash()` forces a flash.
- **Stay on the 16 levels.** Flat areas should be multiples of `0x11`. For a
  gradient, `shade(x, y, v)` in `sleep.h` dithers between levels.
- **Prefer `fill()` for big or repeated shapes.** The `gfx.h` shapes test every
  pixel of their bounding box with float maths, so a screen-sized
  `rrect_line` is slow on this CPU. The trim line here is four `fill`s and
  four small `arc`s.
- **Sizes differ from Pillow.** `text()` takes a pixel height from ascender to
  descender, not an em size. For Inter, a Pillow size of 26 is about 32 here.
- **A screenshot is not the panel.** `dev/shot` reads what was drawn. Ghosting
  and how dark a grey really looks can only be judged by eye on the Kindle.

## Mistakes made once, so they need not be made again

- **Piping through `kindle-wifi` damages the file.** Its address lookup runs an
  `ssh` that reads stdin, so the first 24 KB never arrive. A cut-short binary
  was then run, `sh` took it for a script, and it left two empty junk files in
  `/root`. Use `dev/kindle-sh`, and always compare a checksum on the Kindle
  before making a copied program executable.
- **A paused home still collects touches.** After a trial that tapped the
  screen, kill the paused home (own-init starts a new one). Letting it continue
  would make it act on every tap at once. `dev/trial stop` does this.
- **`linux/input.h` owns the `KEY_` names.** `KEY_Y` and `KEY_H` are key codes;
  a `#define` of your own with such a name only warns, and then misleads.
- **`usb0` always has an address.** `/sys/class/net/usb0/carrier` says whether
  a computer is on the cable.
- **macOS `sed` has no `\b`.** Use `perl -pi` for word-boundary edits.

## Where to change things in `home.c`

| To change | Look at |
| --- | --- |
| Sizes and positions | The `#define`s under "layout". |
| Greys | `FACE`, `LCD`, `GHOST`, `DIM`, `FINE`. |
| Lettering and digits | `dm()` (dot matrix), `seg()` (seven-segment), `bar()`, `flag()`. |
| The top of the screen | `draw_strip()`, `draw_clock()`. |
| The app rows | `layout()`, `draw_row()`, `press_row()`. |
| The panel | `draw_shade()`, `draw_slider()`, `pull_shade()`. |

Leave `load_config`, `save_config`, `run_app`, the exit-code checks in `main`
and everything in `inkwell/` as they are: that is what keeps this home
interchangeable with Inkwell's.

## Not verified

- **How it looks on the E-ink itself.** The grey ground, the faint shadows and
  any ghosting were only seen in screenshots.
- **A real suspend on battery.** The Kindle is set to stay awake for SSH over
  Wi-Fi, so sleep tests waited for the power button instead of suspending.
- **How dragging the light feels by hand.** It was driven with injected drags.
- **Settings, Wi-Fi, Files, Books and the other apps keep Inkwell's look.**
  Restyling one means rebuilding it the same way from its own `.c` file. The
  shared widgets (header, pill buttons, keyboard) are in `ui.h`.
