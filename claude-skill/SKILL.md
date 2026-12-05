---
name: kindle-send
description: Send a document to Duke's Kindle Scribe library — an existing PDF, an HTML page, Markdown, a web article URL, a checklist, an EPUB/DOCX, or anything Claude writes (notes, a report, a plan) rendered to a clean e-ink PDF. Uses the personal kindle-send tool (~/workspace/kindle-send, Gmail API). Use when Duke says "send to kindle", "put this on my Scribe", "kindle it", "send this article to my kindle", "send to my kindle library", "make a checklist for the Scribe", or "I want to read/annotate this on the Kindle".
---

# kindle-send — send anything to the Kindle Scribe library

Personal tool (not client work): `~/workspace/kindle-send/` (repo `skippedaga/kindle-send`).
It renders the input to PDF with WeasyPrint and emails it via the Gmail API to a Send-to-Kindle
address from `config.json`. Amazon puts it into the Kindle library.

## How to run

Always with the repo venv: system `python3` lacks the deps.

```bash
cd ~/workspace/kindle-send
./.venv/bin/python kindle_send.py --pdf   <file.pdf>  [--title "Library title"]
./.venv/bin/python kindle_send.py --html  <file.html|->
./.venv/bin/python kindle_send.py --md    <file.md|->  [--notes]
./.venv/bin/python kindle_send.py --url   <https://...> [--notes]
./.venv/bin/python kindle_send.py --checklist <file.txt|-> [--columns 1|2|3] [--description D] [--no-cover]
./.venv/bin/python kindle_send.py --file  <book.epub|doc.docx|notes.txt|...>
# common: --title T  --author A (≤35 chars, shown under the title)  --to scribe|kindle|a@b
#         --no-send --output PATH (build only, to preview)
```

`-` reads from stdin, so you can pipe in text you just wrote.

## Pick the mode

| Duke gives you | Do |
|---|---|
| An existing PDF | `--pdf`, with `--title` if the file name is ugly. |
| A URL / article | `--url`. It extracts the readable article and strips menus, logos and icons. For pages it mangles, fetch the page yourself, write clean HTML, and use `--html`. |
| Text Claude writes (notes, a summary, a plan, a report) | Write Markdown and use `--md` (H1 = title; `- [ ]` → ☐ pen boxes; `--notes` adds a ruled area). For a custom layout, write HTML and use `--html`. |
| A to-do / shopping / packing list | Write the checklist format and use `--checklist` (`--columns 3` for long lists). |
| An EPUB, DOCX, TXT, RTF or image | `--file`, sent as is. |

`--md` and `--url` already apply the e-ink style (serif, A5, grayscale). If you write your own
HTML: use a serif face, black and gray only, no external assets, and draw ruled lines as **inline
SVG**, because WeasyPrint doesn't render CSS repeating gradients.

### Checklist format

```
## Section header
item1, item2, item3
- single item
```

## Devices

`--to` takes names from `config.json` (`scribe` is the default; `kindle` is the e-ink Kindle) or
raw addresses, comma-separated: `--to scribe,kindle` sends to both.

## Naming (the library title)

The library shows the attachment file name as the title. `--title` sets it for every mode;
otherwise it comes from the document (`<title>`, the Markdown H1, the article title) or the file
name. In titles and `--author`, use only Kindle-safe characters: text-style symbols
(⚠ ★ ▲ ▼ · № % —) work, but color emoji (🏆 🔥 …) show up as garbage.

## Steps

1. Build the input in the session scratchpad, not inside the repo.
2. For anything you generated or fetched, run once with `--no-send --output <scratchpad>/x.pdf`,
   then read the PDF to check the layout and page count. Then send that checked file with
   `--pdf <it> --title "<title>"`, so what you checked is exactly what arrives.
3. Send it, then tell Duke the library title and the device. Delivery usually takes 1–5 minutes.

## Troubleshooting

- `Google login needed, but this run is not interactive`, or `invalid_grant`: the saved Google
  login died. Ask Duke to run `! cd ~/workspace/kindle-send && ./.venv/bin/python kindle_send.py --login`
  (it opens the browser). An interactive run logs in again automatically. If this happens every
  7 days, the OAuth app in the personal GCP project `kindle-send` is back in Testing mode; see the
  README. Never switch to a client's GCP project.
- `Unknown device`: check the `devices` in `config.json` (gitignored; `config.example.json` shows the format).
- `... MB; Gmail's limit ...`: the file is over ~18 MB. Compress or split it.
- WeasyPrint / pango import errors: `brew install pango`, and use `./.venv/bin/python`.
- Sent but never arrives: the sender must be on Amazon's *Approved Personal Document E-mail List*.
- Headless runs (`claude -p`, scheduled): never ask questions. On failure, report the error and stop.
