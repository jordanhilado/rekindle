/* home: the Kindle's home screen, drawn as the LCD of a digital watch.
 *
 * It replaces Inkwell's home (inkwell/home.c, kept beside this for reference)
 * and behaves the same to everything around it; only the drawing is new:
 *
 *   - the apps come from /etc/own/apps, one "Label|icon|command" per line.
 *     The icon is kept in the file and not drawn: the list is words only.
 *   - an app that exits 10, 11 or 12 (Settings does) asks own-init for the
 *     stock Kindle UI, a reboot or power off, so home exits with that code.
 *   - a swipe down from the top edge, or a tap on the status strip, pulls
 *     down the panel: frontlight, Wi-Fi, battery, Settings and Sleep.
 *   - dragging an app onto another row moves it there, saved to the file.
 *   - sleep (the power button, 15 idle minutes) is Inkwell's own sleep.h.
 *
 * The look: a plain black face around a grey LCD. On the LCD, the battery as
 * a bar graph from 0 to 100, small flags (WIFI, USB, CHG), the date in dot
 * matrix, the time in seven-segment digits, and the apps as dot-matrix words.
 * Every lit dot and segment throws a faint shadow on the ground behind it, as
 * on a real LCD. The digits and letters are drawn from shapes here, so no
 * font files are added; the flags use Inter ExtraBold, which Inkwell ships.
 *
 * Build with kindle/home/build, put on the Kindle with kindle/home/install. */
#include "ui.h"
#include <signal.h>
#include <time.h>
#include <arpa/inet.h>
#include <net/if.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/wait.h>

typedef struct { char label[32], icon[16], cmd[200]; rect r; } app;
static app apps[16];
static int napps;

static int read_int(const char *path) {
    FILE *f = fopen(path, "r");
    int v = -1;
    if (f) { if (fscanf(f, "%d", &v) != 1) v = -1; fclose(f); }
    return v;
}
static void write_int(const char *path, int v) {
    FILE *f = fopen(path, "w");
    if (f) { fprintf(f, "%d\n", v); fclose(f); }
}

static int ip_of(const char *ifname, char *out) {
    struct ifreq r;
    int s = socket(AF_INET, SOCK_DGRAM, 0), ok = -1;
    memset(&r, 0, sizeof r);
    strncpy(r.ifr_name, ifname, IFNAMSIZ - 1);
    if (s >= 0 && ioctl(s, SIOCGIFADDR, &r) == 0) { strcpy(out, inet_ntoa(((struct sockaddr_in *)&r.ifr_addr)->sin_addr)); ok = 0; }
    if (s >= 0) close(s);
    return ok;
}

static void load_config(void) {
    char line[300];
    FILE *f = fopen("/etc/own/apps", "r");
    while (f && fgets(line, sizeof line, f) && napps < 16) {
        line[strcspn(line, "\n")] = 0;
        char *a = strchr(line, '|'), *b = a ? strchr(a + 1, '|') : 0;
        if (line[0] == '#' || !b) continue;
        *a = *b = 0;
        app *p = &apps[napps++];
        snprintf(p->label, sizeof p->label, "%s", line);
        snprintf(p->icon, sizeof p->icon, "%s", a + 1);
        snprintf(p->cmd, sizeof p->cmd, "%s", b + 1);
    }
    if (f) fclose(f);
}

/* Writes the apps back in their current order, keeping the comment lines. */
static void save_config(void) {
    char line[300];
    FILE *in = fopen("/etc/own/apps", "r"), *out = fopen("/etc/own/apps.new", "w");
    if (!out) { if (in) fclose(in); return; }
    while (in && fgets(line, sizeof line, in)) if (line[0] == '#') fputs(line, out);
    if (in) fclose(in);
    for (int i = 0; i < napps; i++) fprintf(out, "%s|%s|%s\n", apps[i].label, apps[i].icon, apps[i].cmd);
    fclose(out);
    rename("/etc/own/apps.new", "/etc/own/apps");
}

/* ---- the LCD's parts ------------------------------------------------------------ */

#define FACE BLACK  /* the face around the LCD */
#define LCD 0xDD    /* the LCD's ground */
#define GHOST 0xBB  /* the shadow a lit dot or segment throws on the ground */
#define DIM 0xCC    /* an unlit bar of a bar graph */
#define FINE 0x44   /* the thin rules between rows */

/* The classic 5x7 dot-matrix alphabet from space to backquote: five column
 * bytes a character, bit 0 the top dot. Small letters are shown as capitals. */
static const unsigned char dots[][5] = {
    {0x00, 0x00, 0x00, 0x00, 0x00}, {0x00, 0x00, 0x5F, 0x00, 0x00}, {0x00, 0x07, 0x00, 0x07, 0x00}, {0x14, 0x7F, 0x14, 0x7F, 0x14},
    {0x24, 0x2A, 0x7F, 0x2A, 0x12}, {0x23, 0x13, 0x08, 0x64, 0x62}, {0x36, 0x49, 0x56, 0x20, 0x50}, {0x00, 0x05, 0x03, 0x00, 0x00},
    {0x00, 0x1C, 0x22, 0x41, 0x00}, {0x00, 0x41, 0x22, 0x1C, 0x00}, {0x2A, 0x1C, 0x7F, 0x1C, 0x2A}, {0x08, 0x08, 0x3E, 0x08, 0x08},
    {0x00, 0x50, 0x30, 0x00, 0x00}, {0x08, 0x08, 0x08, 0x08, 0x08}, {0x00, 0x60, 0x60, 0x00, 0x00}, {0x20, 0x10, 0x08, 0x04, 0x02},
    {0x3E, 0x41, 0x41, 0x41, 0x3E}, {0x00, 0x42, 0x7F, 0x40, 0x00}, {0x42, 0x61, 0x51, 0x49, 0x46}, {0x21, 0x41, 0x45, 0x4B, 0x31},
    {0x18, 0x14, 0x12, 0x7F, 0x10}, {0x27, 0x45, 0x45, 0x45, 0x39}, {0x3C, 0x4A, 0x49, 0x49, 0x30}, {0x01, 0x71, 0x09, 0x05, 0x03},
    {0x36, 0x49, 0x49, 0x49, 0x36}, {0x06, 0x49, 0x49, 0x29, 0x1E}, {0x00, 0x36, 0x36, 0x00, 0x00}, {0x00, 0x56, 0x36, 0x00, 0x00},
    {0x08, 0x14, 0x22, 0x41, 0x00}, {0x14, 0x14, 0x14, 0x14, 0x14}, {0x00, 0x41, 0x22, 0x14, 0x08}, {0x02, 0x01, 0x51, 0x09, 0x06},
    {0x32, 0x49, 0x79, 0x41, 0x3E}, {0x7E, 0x11, 0x11, 0x11, 0x7E}, {0x7F, 0x49, 0x49, 0x49, 0x36}, {0x3E, 0x41, 0x41, 0x41, 0x22},
    {0x7F, 0x41, 0x41, 0x22, 0x1C}, {0x7F, 0x49, 0x49, 0x49, 0x41}, {0x7F, 0x09, 0x09, 0x09, 0x01}, {0x3E, 0x41, 0x49, 0x49, 0x7A},
    {0x7F, 0x08, 0x08, 0x08, 0x7F}, {0x00, 0x41, 0x7F, 0x41, 0x00}, {0x20, 0x40, 0x41, 0x3F, 0x01}, {0x7F, 0x08, 0x14, 0x22, 0x41},
    {0x7F, 0x40, 0x40, 0x40, 0x40}, {0x7F, 0x02, 0x0C, 0x02, 0x7F}, {0x7F, 0x04, 0x08, 0x10, 0x7F}, {0x3E, 0x41, 0x41, 0x41, 0x3E},
    {0x7F, 0x09, 0x09, 0x09, 0x06}, {0x3E, 0x41, 0x51, 0x21, 0x5E}, {0x7F, 0x09, 0x19, 0x29, 0x46}, {0x46, 0x49, 0x49, 0x49, 0x31},
    {0x01, 0x01, 0x7F, 0x01, 0x01}, {0x3F, 0x40, 0x40, 0x40, 0x3F}, {0x1F, 0x20, 0x40, 0x20, 0x1F}, {0x3F, 0x40, 0x38, 0x40, 0x3F},
    {0x63, 0x14, 0x08, 0x14, 0x63}, {0x07, 0x08, 0x70, 0x08, 0x07}, {0x61, 0x51, 0x49, 0x45, 0x43}, {0x00, 0x7F, 0x41, 0x41, 0x00},
    {0x02, 0x04, 0x08, 0x10, 0x20}, {0x00, 0x41, 0x41, 0x7F, 0x00}, {0x04, 0x02, 0x01, 0x02, 0x04}, {0x40, 0x40, 0x40, 0x40, 0x40},
    {0x00, 0x01, 0x02, 0x04, 0x00},
};
/* { | } ~ */
static const unsigned char dots_tail[][5] = {
    {0x00, 0x08, 0x36, 0x41, 0x00}, {0x00, 0x00, 0x7F, 0x00, 0x00}, {0x00, 0x41, 0x36, 0x08, 0x00}, {0x10, 0x08, 0x08, 0x10, 0x08},
};

static const unsigned char *dot_cols(int c) {
    if (c >= 'a' && c <= 'z') c -= 32;
    if (c >= 0x20 && c <= 0x60) return dots[c - 0x20];
    if (c >= 0x7B && c <= 0x7E) return dots_tail[c - 0x7B];
    return dots['?' - 0x20];
}

static int dm_chars(const char *t) {
    int n = 0;
    while (*t) { utf8_next(&t); n++; }
    return n;
}
/* A word's width at a dot pitch: five dots and a gap a character. */
static int dm_width(const char *t, int pitch) {
    int n = dm_chars(t);
    return n ? n * 6 * pitch - pitch : 0;
}
static void dm_pass(const char *t, int x, int y, int pitch, unsigned char ink) {
    int d = pitch - (pitch >= 10 ? 2 : 1);
    for (; *t; x += 6 * pitch) {
        const unsigned char *c = dot_cols(utf8_next(&t));
        for (int col = 0; col < 5; col++)
            for (int row = 0; row < 7; row++)
                if (c[col] >> row & 1) fill(x + col * pitch, y + row * pitch, d, d, ink);
    }
}
/* Dot-matrix words with their top-left corner at (x, y). With shadow, each
 * dot's shadow goes down first, so no shadow lands on a lit dot. */
static void dm(const char *t, int x, int y, int pitch, unsigned char ink, int shadow) {
    int s = pitch >= 10 ? 4 : 3;
    if (shadow) dm_pass(t, x + s, y + s, pitch, GHOST);
    dm_pass(t, x, y, pitch, ink);
}
/* The largest pitch up to `pitch` at which t fits in max_w. Text too long
 * even at the smallest pitch is cut short in place. */
static int dm_fit(char *t, int max_w, int pitch) {
    while (pitch > 4 && dm_width(t, pitch) > max_w) pitch--;
    while (*t && dm_width(t, pitch) > max_w) {
        int len = strlen(t);
        do len--; while (len > 0 && (t[len] & 0xC0) == 0x80);
        t[len] = 0;
    }
    return pitch;
}

/* Seven-segment digits, leaning a little to the right as a watch's do. Each
 * segment is a bar with pointed ends. */
#define SEG_SLANT 0.085f
static float seg_foot; /* the digit's bottom edge: the lean is measured from it */

static void seg_poly(float *p, unsigned char ink) {
    for (int i = 0; i < 6; i++) p[2 * i] += (seg_foot - p[2 * i + 1]) * SEG_SLANT;
    poly_fill(p, 6, ink);
}
static void seg_h(float x0, float x1, float yc, float t, unsigned char ink) {
    float k = t / 2, p[12] = {x0, yc, x0 + k, yc - k, x1 - k, yc - k, x1, yc, x1 - k, yc + k, x0 + k, yc + k};
    seg_poly(p, ink);
}
static void seg_v(float xc, float y0, float y1, float t, unsigned char ink) {
    float k = t / 2, p[12] = {xc, y0, xc + k, y0 + k, xc + k, y1 - k, xc, y1, xc - k, y1 - k, xc - k, y0 + k};
    seg_poly(p, ink);
}
/* A colon takes a narrow cell, and so does a 1: in a full one it stands far
 * from its neighbours. */
static float seg_cell(int ch, float w, float t) { return ch == ':' ? w * 0.42f : ch == '1' ? t * 1.6f : w; }
static float seg_width(const char *s, float w, float t, float gap) {
    float x = 0;
    for (; *s; s++) x += seg_cell(*s, w, t) + gap;
    return x - gap;
}
static void seg_char(int ch, float x, float y, float w, float h, float t, unsigned char ink) {
    /* bit 0 the top bar, then clockwise to bit 5, bit 6 the middle bar */
    static const unsigned char lit[10] = {0x3F, 0x06, 0x5B, 0x4F, 0x66, 0x6D, 0x7D, 0x07, 0x7F, 0x6F};
    float g = t * 0.11f, top = y + t / 2, mid = y + h / 2, bot = y + h - t / 2, l = x + t / 2, r = x + w - t / 2;
    seg_foot = y + h;
    if (ch == ':') {
        float k = t * 0.5f, cx = x + w / 2;
        for (int i = 0; i < 2; i++) {
            float yc = y + h * (i ? 0.68f : 0.32f), p[8] = {cx - k, yc - k, cx + k, yc - k, cx + k, yc + k, cx - k, yc + k};
            for (int j = 0; j < 4; j++) p[2 * j] += (seg_foot - p[2 * j + 1]) * SEG_SLANT;
            poly_fill(p, 4, ink);
        }
        return;
    }
    if (ch < '0' || ch > '9') return;
    unsigned m = lit[ch - '0'];
    if (m & 1) seg_h(l + g, r - g, top, t, ink);
    if (m & 2) seg_v(r, top + g, mid - g, t, ink);
    if (m & 4) seg_v(r, mid + g, bot - g, t, ink);
    if (m & 8) seg_h(l + g, r - g, bot, t, ink);
    if (m & 16) seg_v(l, mid + g, bot - g, t, ink);
    if (m & 32) seg_v(l, top + g, mid - g, t, ink);
    if (m & 64) seg_h(l + g, r - g, mid, t, ink);
}
/* Digits and colons, each digit w wide and h tall with bars t thick. */
static void seg(const char *s, float x, float y, float w, float h, float t, float gap, int shadow) {
    for (int pass = shadow ? 0 : 1; pass < 2; pass++) {
        float cx = x + (pass ? 0 : shadow), cy = y + (pass ? 0 : shadow);
        for (const char *p = s; *p; p++) {
            seg_char(*p, cx, cy, seg_cell(*p, w, t), h, t, pass ? BLACK : GHOST);
            cx += seg_cell(*p, w, t) + gap;
        }
    }
}

/* A bar graph of n thin bars, the first `on` of them lit. The unlit ones show
 * faintly, as they do on a real LCD. */
static void bar(int x, int y, int w, int h, int n, int on) {
    float pitch = (float)w / n;
    int bw = (int)(pitch * 0.62f + 0.5f);
    for (int i = on; i < n; i++) fill(x + (int)(i * pitch), y, bw, h, DIM);
    for (int i = 0; i < on; i++) fill(x + (int)(i * pitch) + 4, y + 4, bw, h, GHOST);
    for (int i = 0; i < on; i++) fill(x + (int)(i * pitch), y, bw, h, BLACK);
}

/* The small printed-looking words an LCD has for its flags (WIFI, CHG), in
 * Inter ExtraBold with a little air between the letters. `base` is the
 * baseline; with right set, x is where the word ends. */
static int flag_width(const char *s, int px) {
    int w = 0;
    for (; *s; s++) { char c[2] = {*s, 0}; w += text_width(&f_heavy, px, c) + 2; }
    return w ? w - 2 : 0;
}
static void flag(const char *s, int px, int x, int base, int right) {
    if (right) x -= flag_width(s, px);
    for (; *s; s++) {
        char c[2] = {*s, 0};
        x = text(&f_heavy, px, x, base - font_ascent(&f_heavy, px), c, BLACK) + 2;
    }
}

/* ---- layout ------------------------------------------------------------------- */

#define EDGE 30                  /* the empty face around the LCD */
#define CUT 22                   /* the LCD window's cut corners */
#define PAD 46                   /* from the LCD's edge to what it shows */
#define LX EDGE
#define LY EDGE
#define LW (W - 2 * EDGE)
#define LH (H - 2 * EDGE)
#define X0 (LX + PAD)
#define X1 (LX + LW - PAD)
#define STRIP_Y (LY + 44)        /* the battery bar */
#define RULE1 152                /* under the strip */
#define RULE2 272                /* under the date */
#define RULE3 606                /* under the clock */
#define LIST_Y (RULE3 + 4)
#define LIST_BOTTOM (LY + LH)
#define FULL_ROWS 6              /* up to this many apps get the full row height */
/* the pull-down panel */
#define PANEL_H (LIST_Y + (LIST_BOTTOM - LIST_Y) / FULL_ROWS)
#define LIGHT_Y (RULE1 + 44)
#define LIGHT_H 70
#define LIGHT_BARS 20
#define INFO_Y 300               /* Wi-Fi, its address and the battery: three lines */
#define INFO_H 90
#define SOFTKEY_Y (INFO_Y + 3 * INFO_H + 14)
#define SOFTKEY_H 112
#define VALUE_X (X0 + 150)       /* where the panel's values start, right of their names */
#define SETTINGS_PATH "/usr/local/bin/settings"

static int row_h;
static rect slider_r;
static int slider_x0, slider_x1;

static void layout(void) {
    /* Six rows fill the list. More apps make the rows shorter and the words
     * smaller, down to sixteen (all the app list holds). */
    row_h = (LIST_BOTTOM - LIST_Y) / (napps > FULL_ROWS ? napps : FULL_ROWS);
    for (int i = 0; i < napps; i++) apps[i].r = (rect){LX, LIST_Y + i * row_h, LW, row_h};
    slider_x0 = VALUE_X;
    slider_x1 = VALUE_X + 560;
    slider_r = (rect){LX, LIGHT_Y - 24, LW, LIGHT_H + 48};
}

static rect settings_r(void) { return (rect){X0, SOFTKEY_Y, (X1 - X0 - 30) / 2, SOFTKEY_H}; }
static rect sleep_r(void) { rect r = settings_r(); r.x += r.w + 30; return r; }

/* ---- drawing ------------------------------------------------------------------ */

/* The face shows through the LCD window's four cut corners. */
static void lcd_corners(void) {
    float x = LX, y = LY, r = LX + LW, b = LY + LH, c = CUT;
    float tl[6] = {x, y, x + c, y, x, y + c}, tr[6] = {r - c, y, r, y, r, y + c};
    float bl[6] = {x, b - c, x + c, b, x, b}, br[6] = {r, b - c, r, b, r - c, b};
    poly_fill(tl, 3, FACE); poly_fill(tr, 3, FACE); poly_fill(bl, 3, FACE); poly_fill(br, 3, FACE);
}

/* Blank LCD from y0 down to y1, with the shadow the window's upper lip
 * throws on it. */
static void lcd_clear(int y0, int y1) {
    fill(LX, y0, LW, y1 - y0, LCD);
    for (int y = LY; y < LY + 20 && y < y1; y++) {
        if (y < y0) continue;
        int v = 0x88 + (LCD - 0x88) * (y - LY) / 20;
        for (int x = LX + CUT; x < LX + LW - CUT; x++) fb[y * PITCH + x] = shade(x, y, v);
    }
    lcd_corners();
}

/* The whole face: black, with the one thin trim line a watch face has. */
static void draw_face(void) {
    int m = 11, r = 26;
    fill(0, 0, W, H, FACE);
    fill(m + r, m - 1, W - 2 * (m + r), 3, 0x77);
    fill(m + r, H - m - 2, W - 2 * (m + r), 3, 0x77);
    fill(m - 1, m + r, 3, H - 2 * (m + r), 0x77);
    fill(W - m - 2, m + r, 3, H - 2 * (m + r), 0x77);
    arc(m + r, m + r, r, 2.5f, 3.1416f, 4.7124f, 0x77);
    arc(W - m - r, m + r, r, 2.5f, 4.7124f, 6.2832f, 0x77);
    arc(W - m - r, H - m - r, r, 2.5f, 0, 1.5708f, 0x77);
    arc(m + r, H - m - r, r, 2.5f, 1.5708f, 3.1416f, 0x77);
    lcd_clear(LY, LY + LH);
}

static void rule(int y, int t) { fill(X0, y, X1 - X0, t, BLACK); }

/* The strip along the top: the battery from 0 to 100, and what is connected. */
static void draw_strip(void) {
    char ip[32];
    int pct = read_int(BATTERY_FILE("capacity")), base = STRIP_Y + 36;
    pct = pct < 0 ? 0 : pct > 100 ? 100 : pct;
    flag("0", 32, X0, base, 0);
    bar(X0 + 34, STRIP_Y, 560, 40, 28, (pct * 28 + 50) / 100);
    flag("100", 32, X0 + 34 + 560 + 6, base, 0);
    int rx = X1;
    if (ip_of("wlan0", ip) == 0) { flag("WIFI", 32, rx, base, 1); rx -= flag_width("WIFI", 32) + 34; }
    /* usb0 always has its address; the carrier says a computer is on the cable */
    if (read_int("/sys/class/net/usb0/carrier") == 1) flag("USB", 32, rx, base, 1);
}

static void draw_clock(void) {
    char hm[16], date[32], st[32];
    time_t now = time(0);
    struct tm *tm = localtime(&now);
    strftime(hm, sizeof hm, "%H:%M", tm);
    strftime(date, sizeof date, "%a %-d %b", tm);
    rule(RULE1, 3);
    dm(date, X0, RULE1 + 30, 9, BLACK, 1);
    battery_status(st, sizeof st);
    if (!strcmp(st, "Charging")) flag("CHG", 32, X1, RULE1 + 93, 1);
    else if (!strcmp(st, "Full")) flag("FULL", 32, X1, RULE1 + 93, 1);
    rule(RULE2, 3);
    float w = 172, h = 262, t = 34, gap = 34;
    seg(hm, (W - seg_width(hm, w, t, gap)) / 2 - 10, RULE2 + 36, w, h, t, gap, 4);
    rule(RULE3, 4);
}

/* Everything above the list. Redrawn every minute. */
static void draw_top(void) {
    lcd_clear(LY, RULE3);
    draw_strip();
    draw_clock();
}

static int app_at(int x, int y) {
    for (int i = 0; i < napps; i++) if (hit(apps[i].r, x, y)) return i;
    return -1;
}

/* One app's row. Held down, its segments reverse: light dots on black. */
static void draw_row(int i, int held) {
    const app *a = &apps[i];
    char name[sizeof a->label];
    snprintf(name, sizeof name, "%s", a->label);
    int pitch = (row_h - 24) / 7;
    pitch = dm_fit(name, X1 - X0, pitch > 12 ? 12 : pitch);
    fill(a->r.x, a->r.y, a->r.w, a->r.h, held ? BLACK : LCD);
    if (i && !held) fill(X0, a->r.y, X1 - X0, 2, FINE);
    dm(name, X0, a->r.y + (row_h - 7 * pitch) / 2 + 2, pitch, held ? LCD : BLACK, !held);
    lcd_corners();
}

/* A frame on the row an app is being dragged to. */
static void drop_mark(int i) {
    rect r = apps[i].r;
    frame(r.x + 8, r.y + 6, r.w - 16, r.h - 10, 5, BLACK);
    refresh(r.x, r.y, r.w, r.h, WF_A2, 0, 0);
}

/* The moment a finger lands on a row. Like ui.h's press_on, but the row is
 * redrawn reversed instead of inverted, so the face's corners stay black. */
static void press_row(int i) {
    rect r = apps[i].r;
    if (pressed.px) unsnap(&pressed);
    pressed = snap(r.x, r.y, r.w, r.h);
    pressed_r = r;
    draw_row(i, 1);
    refresh(r.x, r.y, r.w, r.h, WF_A2, 0, 0);
}

static void draw_home(int flash) {
    draw_face();
    draw_strip();
    draw_clock();
    for (int i = 0; i < napps; i++) draw_row(i, 0);
    if (flash) flip_flash(); else flip();
}

/* ---- the panel ---------------------------------------------------------------- */

static void set_light_from(int x);

static int light_level(void) {
    int b = read_int(LIGHT_FILE("brightness")), m = read_int(LIGHT_FILE("max_brightness"));
    if (m <= 0 || b <= 0) return 0;
    /* the slider is quadratic, which spreads out the dim end where eyes are fussy */
    return (int)(sqrtf((float)b / m) * 100 + 0.5f);
}

/* The frontlight: a bar graph to drag a finger along, and its level in digits. */
static void draw_slider(void) {
    char buf[8];
    int pct = light_level();
    fill(LX, slider_r.y, LW, slider_r.h, LCD);
    flag("LIGHT", 34, X0, LIGHT_Y + 48, 0);
    bar(slider_x0, LIGHT_Y, slider_x1 - slider_x0, LIGHT_H, LIGHT_BARS, (pct * LIGHT_BARS + 50) / 100);
    snprintf(buf, sizeof buf, "%d", pct);
    seg(buf, X1 - seg_width(buf, 46, 10, 11) - 6, LIGHT_Y - 2, 46, 74, 10, 11, 3);
}

/* The network wlan0 is on, from wpa_cli; empty if it can't tell. */
static void wifi_ssid(char *out, int n) {
    char line[160];
    out[0] = 0;
    FILE *p = popen("wpa_cli -p /run/wpa_supplicant -i wlan0 status 2>/dev/null", "r");
    while (p && fgets(line, sizeof line, p))
        if (!strncmp(line, "ssid=", 5)) { line[strcspn(line, "\n")] = 0; snprintf(out, n, "%s", line + 5); }
    if (p) pclose(p);
}

/* One line of the panel: a name, and its value in dot matrix. */
static void info_row(int k, const char *name, char *value) {
    int y = INFO_Y + k * INFO_H, pitch = dm_fit(value, X1 - VALUE_X, 7);
    fill(X0, y, X1 - X0, 2, FINE);
    flag(name, 34, X0, y + 22 + 47, 0);
    dm(value, VALUE_X, y + 22 + (49 - 7 * pitch), pitch, BLACK, 1);
}

/* An outlined key with a word on it. */
static void soft_key(rect r, const char *name) {
    rrect_line(r.x + 6.5f, r.y + 6.5f, r.w - 5, r.h - 5, 14, 5, GHOST);
    rrect_line(r.x + 2.5f, r.y + 2.5f, r.w - 5, r.h - 5, 14, 5, BLACK);
    dm(name, r.x + (r.w - dm_width(name, 8)) / 2, r.y + (r.h - 56) / 2, 8, BLACK, 1);
}

static void draw_shade(void) {
    char buf[160], ssid[96], ip[32], st[32];
    lcd_clear(LY, PANEL_H);
    draw_strip();
    rule(RULE1, 3);
    draw_slider();
    if (ip_of("wlan0", ip) == 0) {
        wifi_ssid(ssid, sizeof ssid);
        snprintf(buf, sizeof buf, "%s", ssid[0] ? ssid : "CONNECTED");
    } else {
        ip[0] = 0;
        snprintf(buf, sizeof buf, access("/mnt/us/linux/wifi.off", F_OK) == 0 ? "OFF" : "NOT CONNECTED");
    }
    info_row(0, "WIFI", buf);
    snprintf(buf, sizeof buf, "%s", ip[0] ? ip : "-");
    info_row(1, "IP", buf);
    battery_status(st, sizeof st);
    snprintf(buf, sizeof buf, "%d%%%s%s", read_int(BATTERY_FILE("capacity")), strcmp(st, "Discharging") ? " " : "", strcmp(st, "Discharging") ? st : "");
    info_row(2, "BATT", buf);
    soft_key(settings_r(), "SETTINGS");
    soft_key(sleep_r(), "SLEEP");
    for (int i = 0; i < 3; i++) fill(W / 2 - 40, PANEL_H - 36 + i * 10, 80, 4, FINE); /* a grip: it pushes back up from here */
    fill(LX, PANEL_H - 6, LW, 6, BLACK);
}

enum { SHADE_CLOSED, SHADE_SETTINGS, SHADE_POWER };

/* Pulls the panel down and runs it until it is closed: a swipe up, a tap
 * below it, the power button, or one of its two keys. */
static int pull_shade(void) {
    draw_shade();
    refresh(0, 0, W, PANEL_H, WF_GL16, 0, 0);
    int sliding = 0;
    long shown = 0; /* when the slider was last put on the panel */
    for (;;) {
        event e = input_wait(60000);
        if (e.type == EV_NONE) { draw_shade(); refresh(0, 0, W, PANEL_H, WF_GL16, 0, 0); continue; }
        if (e.type == EV_POWER) return SHADE_POWER;
        if (e.type == EV_DOWN || e.type == EV_MOVE) {
            if (e.type == EV_DOWN) {
                sliding = hit(slider_r, e.x, e.y);
                if (!sliding && hit(settings_r(), e.x, e.y)) press_on(settings_r());
                if (!sliding && hit(sleep_r(), e.x, e.y)) press_on(sleep_r());
            }
            if (!sliding) continue;
            /* The light follows the finger at once. The bars follow in full
             * greys, which the panel takes two thirds of a second over, so
             * they are sent no more often than that. */
            set_light_from(e.x);
            if (mono_ms() - shown < 700) continue;
            draw_slider();
            refresh(slider_r.x, slider_r.y, slider_r.w, slider_r.h, WF_GL16, 0, 0);
            shown = mono_ms();
            continue;
        }
        if (e.type != EV_TAP) continue;
        if (sliding) {
            sliding = 0;
            set_light_from(e.ux);
            draw_slider();
            refresh(slider_r.x, slider_r.y, slider_r.w, slider_r.h, WF_GL16, 0, 0);
            shown = mono_ms();
            continue;
        }
        press_forget();
        if (e.uy - e.y < -120 || e.y > PANEL_H) return SHADE_CLOSED;
        if (hit(settings_r(), e.x, e.y) && hit(settings_r(), e.ux, e.uy)) return SHADE_SETTINGS;
        if (hit(sleep_r(), e.x, e.y) && hit(sleep_r(), e.ux, e.uy)) return SHADE_POWER;
        draw_shade(); /* a press that slid off its key: put the key back */
        refresh(0, 0, W, PANEL_H, WF_GL16, 0, 0);
    }
}

/* ---- actions ----------------------------------------------------------------------- */

static int run_app(const app *a) {
    int st = 0;
    wait_last_update(); /* the pressed row reaches the panel before the app draws */
    pid_t pid = fork();
    if (pid == 0) {
        setsid();
        execl("/bin/sh", "sh", "-c", a->cmd, (char *)0);
        _exit(127);
    }
    if (pid > 0) waitpid(pid, &st, 0);
    input_drain();
    screen_taken_back();
    return WIFEXITED(st) ? WEXITSTATUS(st) : 0;
}

static void set_light_from(int x) {
    int m = read_int(LIGHT_FILE("max_brightness"));
    if (m <= 0) return;
    float f = (float)(x - slider_x0) / (slider_x1 - slider_x0);
    f = f < 0 ? 0 : f > 1 ? 1 : f;
    int b = (int)(f * f * m + 0.5f);
    write_int(LIGHT_FILE("brightness"), b);
    write_int("/mnt/us/linux/light", b); /* own-init restores it at boot */
}

static void reload(void) {
    napps = 0;
    load_config();
    layout();
}

int main(int argc, char **argv) {
    signal(SIGCHLD, SIG_DFL);
    if (fb_open() || fonts_load()) return 1;
    /* home --sleep-preview draws the sleep screen without suspending */
    if (argc > 1 && strcmp(argv[1], "--sleep-preview") == 0) { draw_night(); refresh_all(); return 0; }
    input_open();
    load_config();
    layout();
    draw_home(1);
    want_moves = 1; /* to follow an app being dragged */
    int drag = -1, over = -1;
    for (;;) {
        time_t now = time(0);
        event e = input_wait((60 - now % 60) * 1000);
        if (e.type == EV_NONE) {
            draw_top();
            refresh(0, 0, W, RULE3, WF_GL16, 0, 0);
            continue;
        }
        if (e.type == EV_POWER) { sleep_now(); draw_home(1); continue; }
        if (e.type == EV_MOVE) {
            int j = drag >= 0 ? app_at(e.x, e.y) : -1;
            if (j != over) {
                if (over >= 0 && over != drag) { draw_row(over, 0); refresh(apps[over].r.x, apps[over].r.y, apps[over].r.w, apps[over].r.h, WF_GL16, 0, 0); }
                over = j;
                if (over >= 0 && over != drag) drop_mark(over);
            }
            continue;
        }
        if (e.type == EV_DOWN) {
            over = -1;
            drag = app_at(e.x, e.y);
            if (drag >= 0) press_row(drag);
            continue;
        }
        if (e.type != EV_TAP) continue;
        /* a swipe down from the top edge, or a tap on the status strip: the panel */
        if ((e.y < 160 && e.uy - e.y > 150) || (e.y < RULE1 && e.uy < RULE1 && abs(e.ux - e.x) < 40)) {
            press_forget();
            drag = over = -1;
            int act = pull_shade();
            if (act == SHADE_POWER) { sleep_now(); draw_home(1); continue; }
            if (act == SHADE_SETTINGS) {
                app st = {"Settings", "gear", SETTINGS_PATH, {0, 0, 0, 0}};
                int rc = run_app(&st);
                if (rc >= 10 && rc <= 12) return rc;
                reload();
            }
            draw_home(0);
            continue;
        }
        /* lifted on another row, well away from where it landed: a move */
        int to = app_at(e.ux, e.uy), from = drag;
        drag = over = -1;
        if (from >= 0 && to >= 0 && to != from && abs(e.ux - e.x) + abs(e.uy - e.y) > 80) {
            press_forget();
            app moved = apps[from];
            if (from < to) memmove(&apps[from], &apps[from + 1], sizeof *apps * (to - from));
            else memmove(&apps[to + 1], &apps[to], sizeof *apps * (from - to));
            apps[to] = moved;
            layout();
            save_config();
            draw_home(0);
            continue;
        }
        if (from >= 0 && to != from) { press_forget(); draw_home(0); continue; } /* dragged off the list: nothing */
        if (from < 0) { press_off(); continue; }
        press_forget();
        int rc = run_app(&apps[from]);
        if (rc >= 10 && rc <= 12) return rc;
        /* Reread the app list: an app may have changed it, and a later drag
         * must not save a stale copy over it. */
        reload();
        draw_home(0);
    }
}
