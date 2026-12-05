---
name: kindle-send
description: Send a document to Duke's Kindle Scribe library — an existing PDF, an HTML page, a checklist, or anything Claude writes (notes, a report, an article, a plan) rendered to a clean e-ink PDF first. Uses the personal kindle-send tool (~/workspace/kindle-send, Gmail API). Use when Duke says "send to kindle", "put this on my Scribe", "kindle it", "send to my kindle library", "make a checklist for the Scribe", or "I want to read/annotate this on the Kindle".
---

# kindle-send — send anything to the Kindle Scribe library

Personal tool (not client work): `~/workspace/kindle-send/` (repo `skippedaga/kindle-send`).
It renders HTML or checklists to PDF with WeasyPrint and emails the PDF via the Gmail API
to the Scribe's Send-to-Kindle address in `config.json`. Amazon puts it into the Kindle library.

## How to run

Always with the repo venv: system `python3` is a universal /usr/local build that lacks the deps.

```bash
cd ~/workspace/kindle-send
./.venv/bin/python kindle_send.py --pdf  <file.pdf>  [--subject "Title"]
./.venv/bin/python kindle_send.py --html <file.html> [--subject "Title"]
./.venv/bin/python kindle_send.py --checklist <file.txt> [--title T] [--description D] [--author A] [--columns 1|2|3] [--no-cover]
# add --no-send to only build the PDF (preview it first), --output PATH to choose where
```

- `--html` → PDF goes to `pdfs/<html-stem>.pdf`. `--checklist` → `pdfs/<Title> — dd.mm.yyyy.pdf`
  with a generated cover image (which becomes the library thumbnail).
- The default subject is the PDF file name. The tool needs no browser: the OAuth token is cached in
  `.google_token.json` and refreshes itself.

## Pick the mode

| Duke gives you | Do |
|---|---|
| An existing PDF | `--pdf`, done. Copy/rename it first if the file name is ugly (see Naming). |
| A URL / article | Fetch the content, write clean HTML (below), `--html`. |
| Text Claude writes (notes, a summary, a plan, a report) | Write clean HTML to the scratchpad, `--html`. |
| A to-do / shopping / packing list | Write the checklist format, `--checklist` (`--columns 3` for long lists). |
| Markdown | Convert to clean HTML (headings, lists, tables), `--html`. |

### Clean HTML for e-ink

The Scribe is grayscale, ~6×8" and pen-driven. Write a standalone HTML file:
- `<title>` = the document title. Use Georgia or a serif face at ~12–13pt with generous line height.
  Use only black, white and grays, with no external assets (inline any images or SVG).
- To let Duke write on it, render action items as `☐` boxes or `[ ]` and leave a ruled notes area
  at the end. Draw ruled lines and patterns as **inline SVG**, because WeasyPrint doesn't render CSS
  repeating gradients.
- Use `@page { size: A5; margin: 14mm; }` (or A4 for dense tables) and avoid wide tables.
- An optional `<meta name="author" content="…">` (≤ 35 chars) is shown under the title in the library.

### Checklist format

```
## Section header
item1, item2, item3
- single item
* another item
```

## Naming (the file name is the library title)

The Kindle library shows the **PDF file name** as the title, so name the HTML/PDF stem the way
Duke should see it in the library, e.g. `Q4 Plan — 05.12.2026`. In the file name and the author meta,
use only Kindle-safe characters: text-style symbols (⚠ ★ ▲ ▼ · № % —) work, but color emoji
(🏆 🔥 🌧 …) show up as garbage.

## Steps

1. Build the input file in the session scratchpad, not inside the repo.
2. For anything you generated, run once with `--no-send --output <scratchpad>/<Title>.pdf`, check the
   page count, and read the PDF to check the layout. Then send the checked PDF with `--pdf`, so what
   you checked is exactly what arrives.
3. Send it, then tell Duke the title it will have in the library. Delivery usually takes 1–5 minutes.

## Troubleshooting

- `Kindle not configured in config.json`: the `config.json` with `kindle.to_email` / `from_email` is
  missing. It is gitignored, so recreate it from `config.example.json` and ask Duke for the addresses.
- An OAuth error or `invalid_grant`: the refresh token died. The personal GCP project `kindle-send`
  is in Testing mode, so tokens can expire. Delete `.google_token.json` and run once interactively
  (it opens the browser), and tell Duke to approve it. Never switch to a client's GCP project.
- WeasyPrint / pango import errors: `brew install pango`, and make sure you're using `./.venv/bin/python`.
- Sent but never arrives: the sender must be on Amazon's *Approved Personal Document E-mail List*.
  Also keep the PDF under 50 MB.
- Headless runs (`claude -p`, scheduled): never ask questions. On failure, report the error and stop.
