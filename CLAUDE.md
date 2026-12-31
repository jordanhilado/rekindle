# rekindle

Sends article links to a jailbroken Kindle Paperwhite 4 (Inkwell) as EPUBs.

**If the user's message is one or more links, or asks to put something on the Kindle, send it.** Don't ask for
confirmation first:

- macOS: `uv run rekindle send '<url>' ['<url>' ...]`
- Windows: `.venv\Scripts\rekindle.exe send '<url>' ['<url>' ...]`

Then say in one or two lines what happened: the title, and whether it was `sent` (on the Kindle now) or `queued`
(the Kindle fetches it within about a minute of being awake on Wi-Fi). Relay any `note` or failure as printed.
The `send-to-kindle` skill has the details, including what to do when a site blocks the fetch.

Layout: `rekindle/` converter and delivery (Python) · `kindle/` scripts that run on the Kindle
(`kindle/home/` is its home screen; read `kindle/home/README.md` before changing how Inkwell itself looks or behaves) ·
`worker/` the Cloudflare mailbox · `.env` mailbox URL and token (secret, never print or commit).
