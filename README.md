# kindle-send

Send PDFs and checklists to Kindle Scribe via Gmail API. Generates print-ready PDFs with cover pages, multi-column layouts, and checkbox formatting optimized for Kindle Scribe pen annotation.

## Features

- **Checklist mode** — convert structured text files into checkbox PDFs
- **Cover page** — auto-generated image cover that shows as Kindle library thumbnail
- **Multi-column layout** — 1, 2, or 3 column support for compact checklists
- **HTML/PDF passthrough** — send any HTML or existing PDF to Kindle
- **Markdown and web articles** — `--md` and `--url` render clean e-ink PDFs
- **Any Kindle format** — EPUB, DOCX, TXT and more sent as is
- **Several devices** — named Kindle addresses, pick with `--to`
- **Smart naming** — filename becomes the Kindle library title, auto-includes date
- **PDF metadata** — title, author, description embedded in PDF

## Setup

### 1. Gmail API credentials

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a project and enable the **Gmail API**
3. Create **OAuth 2.0 credentials** (Desktop application)
4. Download the JSON file and save as `google_credentials.json` in the project root

### 2. Kindle email address

1. Go to [Amazon — Manage Your Content and Devices](https://www.amazon.com/hz/mycd/myx#/home/settings/payment)
2. Find your Kindle's **Send-to-Kindle email address** (e.g. `your_kindle@kindle.com`)
3. Add your Gmail address to the **Approved Personal Document E-mail List**

### 3. Configuration

```bash
cp config.example.json config.json
```

Edit `config.json` with your emails:

```json
{
  "kindle": {
    "from_email": "your_gmail@gmail.com",
    "default": "scribe",
    "devices": {
      "scribe": "your_scribe_address@kindle.com",
      "kindle": "your_kindle_address@kindle.com"
    }
  }
}
```

The older single-address form `{"kindle": {"to_email": "...", "from_email": "..."}}` still works.

**Keep the Google login from expiring:** an OAuth app in *Testing* mode gets refresh tokens that
die after 7 days. In Google Cloud Console → *Google Auth Platform* → *Audience*, click
**Publish app** (no verification is needed for your own use; you'll click past an "unverified app"
warning once), then run `./kindle_send.py --login`.

### 4. Install dependencies

```bash
pip install -r requirements.txt
```

WeasyPrint requires system dependencies. On macOS:

```bash
brew install pango
```

## Usage

```bash
./kindle_send.py --pdf report.pdf --title "Q4 Report"     # send a PDF, rename it in the library
./kindle_send.py --html page.html                         # HTML -> PDF (relative images/CSS work)
./kindle_send.py --md notes.md --notes                    # Markdown -> e-ink PDF, ruled notes area
./kindle_send.py --url https://example.com/article        # fetch the article, strip page chrome, send
./kindle_send.py --checklist list.txt --columns 3         # checkbox PDF with cover page
./kindle_send.py --file book.epub                         # Kindle-native file, sent as is
cat notes.md | ./kindle_send.py --md - --title "Notes"    # stdin works for --html, --md, --checklist
./kindle_send.py --pdf a.pdf --to kindle                  # pick a device from config.json
./kindle_send.py --md notes.md --no-send                  # build only, to preview
./kindle_send.py --login                                  # redo the Google login
```

### Options

| Flag | Description |
|------|-------------|
| `--pdf FILE` | Send an existing PDF |
| `--html FILE` | Render HTML to PDF (`-` = stdin) |
| `--md FILE` | Render Markdown as an e-ink PDF: serif, A5, `- [ ]` → ☐ boxes (`-` = stdin) |
| `--url URL` | Fetch a web article, keep the readable part, render it as an e-ink PDF |
| `--checklist FILE` | Checklist text → checkbox PDF (`-` = stdin) |
| `--file FILE` | Send a Kindle-native file as is: EPUB, DOC/DOCX, TXT, RTF, HTML, images |
| `--login` | Only redo the Google login |
| `--title TEXT` | Title in the Kindle library (default: the document's own title or the file name) |
| `--author TEXT` | Line shown under the title in the library (keep it ≤ 35 characters) |
| `--description TEXT` | Cover subtitle for checklists, byline for `--md` / `--url` |
| `--to NAMES` | Device names from `config.json` or e-mail addresses, comma-separated |
| `--subject TEXT` | E-mail subject (default: the title) |
| `--columns {1,2,3}` | Checklist columns (default 1) |
| `--no-cover` | Checklist without a cover page |
| `--notes` | `--md` / `--url`: add a ruled notes area at the end |
| `--output PATH` | Where to save the generated PDF (default `pdfs/<title>.pdf`) |
| `--no-send` | Build only, don't send |

Files over ~18 MB are refused before sending, because Gmail's 25 MB limit includes encoding overhead.
`--url` uses readability, which keeps the article text but drops images that sit in sidebars or
info boxes (Wikipedia's, for example).

## Checklist format

```
## Section Header
item1, item2, item3
- single item
* another item

## Another Section
more, items, here
```

- `## ` lines become section headers
- Comma-separated items on a line become individual checkboxes
- Lines starting with `- ` or `* ` are single items
- Empty lines are ignored

### Example

See [examples/nature_zones.txt](examples/nature_zones.txt) for a complete example with 10 biome zones.

## How it works

1. Parses checklist text into structured sections
2. Generates a cover page image (Pillow) — becomes Kindle library thumbnail
3. Renders HTML with checkboxes to PDF (WeasyPrint)
4. Sends PDF to Kindle via Gmail API
5. Kindle filename = library display title (includes date)
6. Author field shows in Kindle document details

## Kindle Scribe tips

- The `[ ]` checkboxes are designed for pen annotation on Kindle Scribe
- Cover page renders as the library thumbnail for easy identification
- Use `--columns 3` for long lists to save pages
- Author field in Kindle details is limited to ~35 characters

## License

MIT

## Claude Code skill

`claude-skill/SKILL.md` teaches Claude Code agents to use this tool. To make it available on a machine:

```bash
ln -sfn "$PWD/claude-skill" ~/.claude/skills/kindle-send
```
