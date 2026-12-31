// rekindle-mailbox: a private drop box between whatever builds an EPUB
// (a Mac, the home server) and the Kindle, which polls it from any network.
//
// Every request needs "Authorization: Bearer <TOKEN>".
//   PUT    /item?name=<file name>&title=<title>   body: the book   -> {id}
//   GET    /list     the Kindle's poll: one "id \t size \t name \t title" line per waiting book
//   GET    /item/<id>     the book
//   DELETE /item/<id>     the Kindle confirms it has filed the book
//   PUT    /library  the Kindle reports its library: one tab-separated line per book,
//                    "path  size  mtime  title  page  pages  opened"
//   GET    /status   JSON: what is waiting, what was delivered, when the Kindle last polled,
//                    and the library as the Kindle last reported it
//
// Storage is one R2 bucket: pending/<id> holds a waiting book, delivered/<id>
// is an empty marker kept as a short history, meta/library.json the last library report.

const MAX_BYTES = 60 * 1024 * 1024;
const HISTORY = 40;

const text = (body, status = 200) => new Response(body, { status, headers: { "content-type": "text/plain; charset=utf-8" } });
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const flat = (s) => String(s || "").replace(/[\t\r\n]+/g, " ").trim();
const dec = (s) => { try { return decodeURIComponent(s || ""); } catch { return s || ""; } };

async function authorized(request, env) {
  if (!env.TOKEN) return false;
  const enc = new TextEncoder();
  const [a, b] = await Promise.all([
    crypto.subtle.digest("SHA-256", enc.encode(request.headers.get("Authorization") || "")),
    crypto.subtle.digest("SHA-256", enc.encode(`Bearer ${env.TOKEN}`)),
  ]);
  return crypto.subtle.timingSafeEqual(a, b);
}

async function listAll(bucket, prefix) {
  const out = [];
  let cursor;
  do {
    const page = await bucket.list({ prefix, cursor, include: ["customMetadata"] });
    out.push(...page.objects);
    cursor = page.truncated ? page.cursor : undefined;
  } while (cursor);
  return out;
}

const describe = (o, prefix) => ({
  id: o.key.slice(prefix.length),
  name: dec(o.customMetadata?.name),
  title: dec(o.customMetadata?.title),
  size: Number(o.customMetadata?.size ?? o.size),
  at: o.customMetadata?.at || o.uploaded.toISOString(),
  delivered_at: o.customMetadata?.delivered_at,
});

// One line of the Kindle's report to a book. Inkwell counts pages from 0 and
// leaves "pages" at 0 until a book has been opened once.
function parseBook(line) {
  const [rel, size, mtime, title, page, pages, opened] = line.split("\t");
  const path = (rel || "").trim();
  if (!path) return null;
  const file = path.split("/").pop();
  const total = Number(pages) || 0;
  const at = (s) => (Number(s) > 0 ? new Date(Number(s) * 1000).toISOString() : null);
  return {
    path,
    file,
    folder: path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "",
    title: flat(title) || file.replace(/\.[^.]+$/, "").replace(/_/g, " "),
    format: (file.includes(".") ? file.split(".").pop() : "").toLowerCase(),
    size: Number(size) || 0,
    modified: at(mtime),
    opened: total > 0 ? at(opened) : null,
    page: total > 0 ? Math.min(total, (Number(page) || 0) + 1) : null,
    pages: total || null,
    // 0 on the first page, 100 on the last.
    progress: total > 1 ? Math.min(100, Math.round(((Number(page) || 0) * 100) / (total - 1))) : total === 1 ? 100 : null,
  };
}

export default {
  async fetch(request, env) {
    if (!(await authorized(request, env))) return text("unauthorized\n", 401);
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    const method = request.method;
    const box = env.BOX;

    if (method === "PUT" && path === "/item") {
      const name = flat(url.searchParams.get("name")).replace(/[\\/]/g, " ");
      if (!name || name.startsWith(".")) return text("name is required\n", 400);
      const body = await request.arrayBuffer();
      if (!body.byteLength) return text("empty body\n", 400);
      if (body.byteLength > MAX_BYTES) return text("too large\n", 413);
      // A re-send of the same file replaces the copy still waiting.
      for (const o of await listAll(box, "pending/")) {
        if (dec(o.customMetadata?.name) === name) await box.delete(o.key);
      }
      const id = `${Date.now().toString(36)}-${crypto.randomUUID().slice(0, 8)}`;
      await box.put(`pending/${id}`, body, {
        customMetadata: {
          name: encodeURIComponent(name),
          title: encodeURIComponent(flat(url.searchParams.get("title")) || name.replace(/\.[^.]+$/, "")),
          size: String(body.byteLength),
          at: new Date().toISOString(),
        },
      });
      return json({ id, name, size: body.byteLength });
    }

    if (method === "GET" && path === "/list") {
      // Note that the Kindle checked in, at most once every ten minutes.
      const seen = await box.head("meta/last_poll");
      if (!seen || Date.now() - seen.uploaded.getTime() > 2 * 60 * 1000) await box.put("meta/last_poll", "");
      const lines = (await listAll(box, "pending/")).map((o) => {
        const d = describe(o, "pending/");
        return [d.id, d.size, d.name, d.title].join("\t");
      });
      return text(lines.length ? lines.join("\n") + "\n" : "");
    }

    const m = path.match(/^\/item\/([A-Za-z0-9_-]+)$/);
    if (m && method === "GET") {
      const o = await box.get(`pending/${m[1]}`);
      if (!o) return text("not found\n", 404);
      return new Response(o.body, { headers: { "content-type": "application/octet-stream", "content-length": String(o.size) } });
    }
    if (m && method === "DELETE") {
      const o = await box.head(`pending/${m[1]}`);
      if (o) {
        await box.put(`delivered/${m[1]}`, "", {
          customMetadata: { ...o.customMetadata, delivered_at: new Date().toISOString() },
        });
        await box.delete(`pending/${m[1]}`);
        const done = await listAll(box, "delivered/");
        for (const old of done.slice(0, Math.max(0, done.length - HISTORY))) await box.delete(old.key);
      }
      return text("ok\n");
    }

    if (method === "PUT" && path === "/library") {
      const body = await request.text();
      if (body.length > 1024 * 1024) return text("too large\n", 413);
      const books = body.split("\n").map(parseBook).filter(Boolean);
      // Reading now first, then never-opened books, newest first.
      books.sort((a, b) => (b.opened || "").localeCompare(a.opened || "") || (b.modified || "").localeCompare(a.modified || ""));
      await box.put("meta/library.json", JSON.stringify({ reported_at: new Date().toISOString(), books }));
      return json({ books: books.length });
    }

    if (method === "GET" && path === "/status") {
      const [pending, delivered, seen, lib] = await Promise.all([
        listAll(box, "pending/"), listAll(box, "delivered/"), box.head("meta/last_poll"), box.get("meta/library.json"),
      ]);
      let library = null;
      try { library = lib ? await lib.json() : null; } catch { library = null; }
      return json({
        pending: pending.map((o) => describe(o, "pending/")),
        delivered: delivered.map((o) => describe(o, "delivered/")).reverse(),
        last_poll: seen ? seen.uploaded.toISOString() : null,
        library,
      });
    }

    return text("not found\n", 404);
  },
};
