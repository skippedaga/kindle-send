#!/usr/bin/env python3
"""
Kindle Scribe Document Sender

Send documents to a Kindle (Scribe) library via the Gmail API.

Usage:
  ./kindle_send.py --pdf file.pdf            Send an existing PDF
  ./kindle_send.py --html file.html          Render HTML to PDF and send
  ./kindle_send.py --md notes.md             Render Markdown to an e-ink PDF and send
  ./kindle_send.py --url https://...         Fetch an article, render it, send
  ./kindle_send.py --checklist file.txt      Turn checklist text into a checkbox PDF
  ./kindle_send.py --file book.epub          Send a Kindle-native file as is (EPUB/DOCX/TXT/...)

  --html, --md and --checklist accept "-" to read from stdin.
  --title sets the Kindle library title; --to picks the device (see config.json).
"""

import argparse
import base64
import html as htmllib
import json
import logging
import mimetypes
import os
import re
import sys
from datetime import datetime
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_FILE = SCRIPT_DIR / "config.json"
TOKEN_FILE = SCRIPT_DIR / ".google_token.json"
CREDS_FILE = SCRIPT_DIR / "google_credentials.json"
PDF_DIR = SCRIPT_DIR / "pdfs"
GOOGLE_GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]

# Gmail rejects messages over 25 MB; base64 adds ~33%, so keep the raw file under ~18 MB.
MAX_ATTACHMENT_BYTES = 18 * 1024 * 1024
# Formats Send-to-Kindle accepts by e-mail, sent without conversion.
NATIVE_EXTS = {".pdf", ".epub", ".doc", ".docx", ".txt", ".rtf", ".htm", ".html",
               ".png", ".gif", ".jpg", ".jpeg", ".bmp"}

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger(__name__)
logging.getLogger("googleapiclient.discovery_cache").setLevel(logging.ERROR)


class SendError(Exception):
    """A failure with a message fit to show the user (no traceback)."""


# ---------------------------------------------------------------- config

def load_config() -> dict:
    if not CONFIG_FILE.exists():
        raise SendError(f"{CONFIG_FILE.name} not found: copy config.example.json and fill it in")
    with open(CONFIG_FILE) as f:
        return json.load(f)


def resolve_recipients(to_arg: str | None) -> tuple[str, list[str]]:
    """Return (from_email, [to addresses]).

    config.json supports named devices:
      {"kindle": {"from_email": "...", "default": "scribe",
                  "devices": {"scribe": "x@kindle.com", "kindle": "y@kindle.com"}}}
    and the original single-address form {"kindle": {"to_email": "...", "from_email": "..."}}.
    --to takes device names or raw addresses, comma-separated.
    """
    k = load_config().get("kindle", {})
    from_email = k.get("from_email")
    devices = dict(k.get("devices", {}))
    if k.get("to_email"):
        devices.setdefault("default", k["to_email"])
    default = k.get("default") or ("default" if "default" in devices else next(iter(devices), None))
    if not from_email or not devices:
        raise SendError("Kindle not configured in config.json (need from_email and devices/to_email)")

    names = [n.strip() for n in (to_arg or default or "").split(",") if n.strip()]
    if not names:
        raise SendError("No device given and no default device in config.json")
    out = []
    for n in names:
        if "@" in n:
            out.append(n)
        elif n in devices:
            out.append(devices[n])
        else:
            raise SendError(f"Unknown device '{n}'. Known: {', '.join(devices)}")
    return from_email, out


# ---------------------------------------------------------------- auth

def get_gmail_creds():
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2.credentials import Credentials as GoogleCredentials

    creds = None
    if TOKEN_FILE.exists():
        creds = GoogleCredentials.from_authorized_user_file(str(TOKEN_FILE), GOOGLE_GMAIL_SCOPES)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(GoogleRequest())
            _save_token(creds)
        except RefreshError as e:
            # Revoked or expired refresh token (Testing-mode apps expire them after 7 days).
            log.warning(f"Saved Google login is no longer valid ({e.args[0]}); logging in again")
            TOKEN_FILE.unlink(missing_ok=True)
            creds = None
    if creds and creds.valid:
        return creds
    return _browser_login()


def _browser_login():
    from google_auth_oauthlib.flow import InstalledAppFlow
    if not CREDS_FILE.exists():
        raise SendError(f"Gmail OAuth client not found at {CREDS_FILE}")
    if not sys.stdin.isatty():
        raise SendError("Google login needed, but this run is not interactive. Run once in a "
                        "terminal: ./.venv/bin/python kindle_send.py --login")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDS_FILE), GOOGLE_GMAIL_SCOPES)
    creds = flow.run_local_server(port=0)
    _save_token(creds)
    log.info("Google login saved")
    return creds


def _save_token(creds):
    TOKEN_FILE.write_text(creds.to_json())
    os.chmod(TOKEN_FILE, 0o600)


# ---------------------------------------------------------------- helpers

def esc(s: str) -> str:
    return htmllib.escape(s or "", quote=True)


def safe_filename(title: str) -> str:
    """Library title -> file name. Keeps Unicode, drops path and shell-hostile characters."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", title)
    name = re.sub(r"\s+", " ", name).strip(" .")
    return (name or "Document")[:120]


def read_input(arg: str) -> tuple[str, Path | None]:
    """Read a text input; '-' means stdin. Returns (text, path or None)."""
    if arg == "-":
        return sys.stdin.read(), None
    p = Path(arg).expanduser()
    if not p.exists():
        raise SendError(f"File not found: {p}")
    return p.read_text(), p


def html_to_pdf(html_content: str, output_path: Path, base_url: Path | str | None = None):
    from weasyprint import HTML as WeasyHTML
    WeasyHTML(string=html_content, base_url=str(base_url) if base_url else None).write_pdf(str(output_path))


def set_pdf_metadata(pdf_path: Path, title: str | None, author: str | None):
    """Rewrite Title/Author in the PDF info dictionary (Kindle shows Author in the library)."""
    if not title and not author:
        return
    from pypdf import PdfReader, PdfWriter
    writer = PdfWriter(clone_from=PdfReader(str(pdf_path)))
    meta = {}
    if title:
        meta["/Title"] = title
    if author:
        meta["/Author"] = author
    writer.add_metadata(meta)
    tmp = pdf_path.with_suffix(".tmp.pdf")
    with open(tmp, "wb") as f:
        writer.write(f)
    tmp.replace(pdf_path)


# ---------------------------------------------------------------- e-ink template

EINK_CSS = """
@page { size: A5; margin: 14mm 13mm; }
body { font-family: Georgia, 'Times New Roman', serif; font-size: 12pt; line-height: 1.5; color: #000; }
h1 { font-size: 19pt; line-height: 1.2; margin: 0 0 6pt; }
h2 { font-size: 14pt; margin: 14pt 0 4pt; }
h3 { font-size: 12.5pt; margin: 10pt 0 2pt; }
.byline { color: #555; margin-bottom: 12pt; font-size: 10.5pt; }
p { margin: 0 0 7pt; orphans: 2; widows: 2; }
a { color: #000; text-decoration: none; }
img, svg { max-width: 100%; height: auto; }
figure { margin: 8pt 0; } figcaption { font-size: 9.5pt; color: #555; }
blockquote { margin: 8pt 0 8pt 10pt; padding-left: 8pt; border-left: 2pt solid #999; color: #333; }
pre, code { font-family: Menlo, 'Courier New', monospace; font-size: 9pt; }
pre { white-space: pre-wrap; background: #f2f2f2; padding: 6pt; }
table { border-collapse: collapse; width: 100%; font-size: 10pt; margin: 6pt 0; }
th, td { border: 0.6pt solid #888; padding: 3pt 4pt; text-align: left; vertical-align: top; }
th { background: #eee; }
hr { border: none; border-top: 0.6pt solid #999; margin: 12pt 0; }
li { margin: 2pt 0; }
li.task { list-style: none; margin-left: -14pt; }
table.layout, table.layout td { border: none; padding: 0; background: none; }
"""

NOTES_SVG = ('<h2>Notes</h2><svg width="100%" height="170" viewBox="0 0 400 170" '
             'preserveAspectRatio="none"><g stroke="#999" stroke-width="0.6">'
             + "".join(f'<line x1="0" y1="{y}" x2="400" y2="{y}"/>' for y in range(24, 170, 24))
             + "</g></svg>")


def eink_page(title: str, body_html: str, byline: str = "", author: str = "", notes: bool = False) -> str:
    meta_author = f'<meta name="author" content="{esc(author)}">' if author else ""
    return (f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{esc(title)}</title>{meta_author}'
            f"<style>{EINK_CSS}</style></head><body><h1>{esc(title)}</h1>"
            + (f'<div class="byline">{esc(byline)}</div>' if byline else "")
            + body_html + (NOTES_SVG if notes else "") + "</body></html>")


def markdown_to_html(md_text: str) -> tuple[str | None, str]:
    """Render Markdown. Returns (first H1 text or None, body HTML without that H1).
    '- [ ] item' / '- [x] item' become ☐ / ☑ boxes for the pen."""
    import markdown
    md_text = re.sub(r"^(\s*[-*+]\s+)\[ \]\s+", r"\1☐ ", md_text, flags=re.M)
    md_text = re.sub(r"^(\s*[-*+]\s+)\[[xX]\]\s+", r"\1☑ ", md_text, flags=re.M)
    body = markdown.markdown(md_text, extensions=["tables", "fenced_code", "sane_lists"])
    body = re.sub(r"<li>(☐|☑)", r'<li class="task">\1', body)
    title = None
    m = re.match(r"\s*<h1>(.*?)</h1>", body, flags=re.S)
    if m:
        title = htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip()
        body = body[m.end():]
    return title, body


def fetch_article(url: str) -> tuple[str, str, str]:
    """Fetch a web page and extract the readable article. Returns (title, body_html, site)."""
    import requests
    from readability import Document
    from urllib.parse import urlparse
    # Most sites want a browser UA; some (e.g. Wikipedia) block that and want an honest tool UA.
    agents = ["Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/605.1.15 "
              "(KHTML, like Gecko) Version/17.0 Safari/605.1.15",
              "kindle-send/2.0 (personal send-to-Kindle tool; python-requests)"]
    r, err = None, None
    for ua in agents:
        try:
            r = requests.get(url, timeout=30, headers={"User-Agent": ua})
            r.raise_for_status()
            break
        except requests.RequestException as e:
            r, err = None, e
    if r is None:
        raise SendError(f"Could not fetch {url}: {err}")
    doc = Document(r.text)
    body = doc.summary(html_partial=True)
    # Drop the article's own leading <h1> if it repeats the title.
    body = re.sub(r"^\s*(<div[^>]*>)?\s*<h1[^>]*>.*?</h1>", r"\1", body, count=1, flags=re.S)
    return doc.short_title() or doc.title() or url, clean_article(body, url), urlparse(url).netloc


def clean_article(body: str, base_url: str = "") -> str:
    """Strip page chrome readability lets through: icons, nav buttons, logos, image-text
    headings, tracking pixels, layout tables. Image sizes come from the tag or, failing that,
    from downloading the image (max 40 images, 10 s each)."""
    import io
    import lxml.html
    import requests
    from urllib.parse import urljoin
    from PIL import Image

    root = lxml.html.fragment_fromstring(body, create_parent="div")

    def dim(el, attr):
        m = re.match(r"\s*(\d+)", el.get(attr) or "")
        return int(m.group(1)) if m else None

    def real_size(src):
        try:
            r = requests.get(urljoin(base_url, src), timeout=10,
                             headers={"User-Agent": "kindle-send/2.0"})
            r.raise_for_status()
            return Image.open(io.BytesIO(r.content)).size
        except Exception:
            return None

    for n, img in enumerate(list(root.iter("img"))):
        src = img.get("src") or ""
        if not src or img.get("usemap") is not None or img.get("ismap") is not None or \
                any(k in src.lower() for k in ("logo", "icon", "button", "sprite", "pixel", "spacer", "1x1")):
            img.drop_tree()
            continue
        w, h = dim(img, "width"), dim(img, "height")
        if (w is None or h is None) and n < 40:
            size = real_size(src)
            if size:
                w, h = size
        if w and h and (w < 150 or h < 60 or w / h > 5):
            img.drop_tree()
    for t in root.iter("table"):
        if not t.findall(".//th"):          # no header row = layout table, not data
            t.set("class", (t.get("class", "") + " layout").strip())
    # Remove cells/blocks left empty once their images are gone (they leave blank gaps).
    for el in reversed(list(root.iter("td", "tr", "p", "div", "a", "font", "span", "center"))):
        if el is not root and not (el.text_content() or "").strip() and \
                el.find(".//img") is None and el.find(".//svg") is None:
            el.drop_tree()
    # Drop line breaks that come before the first real text (blank band under the title).
    if not (root.text or "").strip():
        for el in list(root.iter()):
            if el.tag == "br":
                tail = el.tail
                el.drop_tree()
                if (tail or "").strip():
                    break
            elif el is not root and ((el.text or "").strip() or el.tag in ("img", "svg")):
                break
    out = lxml.html.tostring(root, encoding="unicode")
    return re.sub(r"(<br\s*/?>\s*){3,}", "<br><br>", out)


# ---------------------------------------------------------------- cover

def make_cover_image(title: str, subtitle: str = "", meta: str = "",
                     stats: str = "", width: int = 1240, height: int = 1754) -> str:
    """Generate a cover image and return base64 data URI. Size default = A4 at 150 DPI."""
    from PIL import Image, ImageDraw, ImageFont
    import io

    img = Image.new("RGB", (width, height), "#eef2f7")
    draw = ImageDraw.Draw(img)

    # Border rectangle
    margin = 80
    draw.rectangle(
        [margin, margin, width - margin, height - margin],
        outline="#2c3e50", width=6
    )

    # Inner decorative lines
    inner = margin + 30
    draw.line([(inner, inner), (width - inner, inner)], fill="#2c3e50", width=2)
    draw.line([(inner, height - inner), (width - inner, height - inner)], fill="#2c3e50", width=2)

    # Try to load a nice font, fall back to default
    def get_font(size):
        for name in ["Georgia.ttf", "Georgia", "Times New Roman.ttf",
                      "/System/Library/Fonts/Supplemental/Georgia.ttf",
                      "/System/Library/Fonts/Times.ttc"]:
            try:
                return ImageFont.truetype(name, size)
            except (OSError, IOError):
                continue
        return ImageFont.load_default()

    font_title = get_font(72)
    font_subtitle = get_font(36)
    font_meta = get_font(28)

    # Center title — handle multiline for long titles
    cy = height // 2 - 120
    words = title.split()
    lines = []
    current = ""
    for w in words:
        test = f"{current} {w}".strip()
        bbox = draw.textbbox((0, 0), test, font=font_title)
        if bbox[2] - bbox[0] > width - 2 * margin - 80:
            if current:
                lines.append(current)
            current = w
        else:
            current = test
    if current:
        lines.append(current)

    for i, line in enumerate(lines):
        bbox = draw.textbbox((0, 0), line, font=font_title)
        tw = bbox[2] - bbox[0]
        x = (width - tw) // 2
        draw.text((x, cy + i * 90), line, fill="#2c3e50", font=font_title)

    # Decorative line under title
    line_y = cy + len(lines) * 90 + 30
    lw = width // 3
    draw.line([(width // 2 - lw // 2, line_y), (width // 2 + lw // 2, line_y)],
              fill="#2c3e50", width=3)

    # Subtitle
    if subtitle:
        bbox = draw.textbbox((0, 0), subtitle, font=font_subtitle)
        tw = bbox[2] - bbox[0]
        draw.text(((width - tw) // 2, line_y + 40), subtitle, fill="#555555", font=font_subtitle)

    # Stats
    if stats:
        bbox = draw.textbbox((0, 0), stats, font=font_meta)
        tw = bbox[2] - bbox[0]
        draw.text(((width - tw) // 2, height - margin - 160), stats, fill="#888888", font=font_meta)

    # Meta (author/date) at bottom
    if meta:
        bbox = draw.textbbox((0, 0), meta, font=font_meta)
        tw = bbox[2] - bbox[0]
        draw.text(((width - tw) // 2, height - margin - 110), meta, fill="#777777", font=font_meta)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return f"data:image/png;base64,{b64}"


# ---------------------------------------------------------------- checklist

def parse_checklist(text: str) -> list[tuple[str, str]]:
    """Parse checklist text into (kind, text) entries, kind = h1 | h2 | item.

    '## ' lines are section headers, '# ' lines are titles, comma-separated items on one line
    become separate items, '- ' / '* ' lines are single items.
    """
    entries = []
    for line in text.strip().splitlines():
        line = line.rstrip()
        if not line.strip():
            continue
        if line.startswith("## "):
            entries.append(("h2", line[3:].strip()))
        elif line.startswith("# "):
            entries.append(("h1", line[2:].strip()))
        elif line.startswith(("- ", "* ")):
            entries.append(("item", line[2:].strip()))
        elif "," in line:
            entries.extend(("item", i.strip()) for i in line.split(",") if i.strip())
        else:
            entries.append(("item", line.strip()))
    return entries


def checklist_to_html(text: str, title: str = "Checklist", columns: int = 1,
                      author: str = "", description: str = "", cover: bool = True) -> str:
    entries = parse_checklist(text)
    total_sections = sum(1 for k, _ in entries if k == "h2")
    total_items = sum(1 for k, _ in entries if k == "item")
    col_width = {1: "100%", 2: "48%", 3: "31%"}[columns]
    date_str = datetime.now().strftime("%d.%m.%Y")

    parts = [
        f'<!DOCTYPE html><html><head><meta charset="utf-8"><title>{esc(title)}</title>',
        f'<meta name="author" content="{esc(author)}">' if author else "",
        f'<meta name="description" content="{esc(description)}">' if description else "",
        f'<meta name="dcterms.created" content="{datetime.now().strftime("%Y-%m-%d")}">',
        "<style>",
        "@page { size: A4; margin: 20mm; }",
        "@page cover { margin: 0; }",
        "body { font-family: Georgia, serif; font-size: 10pt; }",
        "h1 { font-size: 14pt; margin-bottom: 4pt; margin-top: 0; }",
        "h2 { font-size: 11pt; margin-top: 8pt; margin-bottom: 2pt; font-weight: bold; clear: both;"
        " border-bottom: 1px solid #999; padding-bottom: 2pt; }",
        f".col {{ float: left; width: {col_width}; }}" if columns > 1 else "",
        ".item { margin: 1pt 0; padding-left: 8pt; font-size: 9.5pt; }",
        ".clear { clear: both; }",
        ".notes { border-bottom: 1px solid #ccc; margin: 6pt 0; }",
        ".cover { page: cover; page-break-after: always; margin: 0; padding: 0; }",
        ".cover img { width: 210mm; height: 297mm; display: block; }",
        "</style></head><body>",
    ]

    if cover:
        meta_line = f"{author} · {date_str}" if author else date_str
        cover_uri = make_cover_image(title, subtitle=description, meta=meta_line,
                                     stats=f"{total_sections} sections · {total_items} items")
        parts.append(f'<div class="cover"><img src="{cover_uri}" /></div>')
        parts.append('<div style="page-break-before: always;"></div>')
    parts.append(f"<h1>{esc(title)}</h1>")

    # Items flow across columns within a section; headers restart the grid.
    col_i = 0
    for kind, txt in entries:
        if kind in ("h1", "h2"):
            parts.append(f'<div class="clear"></div><{kind}>{esc(txt)}</{kind}>')
            col_i = 0
            continue
        if columns > 1:
            if col_i and col_i % columns == 0:
                parts.append('<div class="clear"></div>')
            parts.append(f'<div class="col"><p class="item">[ ] {esc(txt)}</p></div>')
            col_i += 1
        else:
            parts.append(f'<p class="item">[ ] {esc(txt)}</p>')

    parts.append('<div class="clear"></div><h2>Notes</h2>')
    parts.extend('<p class="notes">&nbsp;</p>' for _ in range(10))
    parts.append("</body></html>")
    return "\n".join(parts)


# ---------------------------------------------------------------- send

def send_to_kindle(path: Path, subject: str | None = None, to: str | None = None,
                   attach_name: str | None = None) -> None:
    """E-mail a file to the Kindle(s). attach_name = file name the library shows as the title."""
    from googleapiclient.discovery import build as google_build
    from googleapiclient.errors import HttpError

    size = path.stat().st_size
    if size > MAX_ATTACHMENT_BYTES:
        raise SendError(f"{path.name} is {size / 1048576:.1f} MB; Gmail's limit allows about "
                        f"{MAX_ATTACHMENT_BYTES // 1048576} MB. Split or compress it first.")

    from_email, recipients = resolve_recipients(to)
    creds = get_gmail_creds()
    service = google_build("gmail", "v1", credentials=creds, cache_discovery=False)

    name = attach_name or path.name
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    maintype, subtype = ctype.split("/", 1)

    msg = MIMEMultipart("mixed")
    msg["From"] = from_email
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = subject or Path(name).stem
    msg.attach(MIMEText("Document attached.", "plain"))
    part = MIMEBase(maintype, subtype)
    part.set_payload(path.read_bytes())
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", "attachment", filename=name)
    msg.attach(part)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    try:
        service.users().messages().send(userId="me", body={"raw": raw}).execute()
    except HttpError as e:
        raise SendError(f"Gmail refused the message (HTTP {e.resp.status}): {e._get_reason()}")
    log.info(f"Sent to {', '.join(recipients)}: {name} ({size // 1024} KB)")


# ---------------------------------------------------------------- main

def build(args) -> tuple[Path, str]:
    """Produce the file to send. Returns (path, library title)."""
    PDF_DIR.mkdir(exist_ok=True)
    date_tag = datetime.now().strftime("%d.%m.%Y")

    def out_path(title: str) -> Path:
        return Path(args.output).expanduser() if args.output else PDF_DIR / f"{safe_filename(title)}.pdf"

    if args.pdf or args.file:
        p = Path(args.pdf or args.file).expanduser()
        if not p.exists():
            raise SendError(f"File not found: {p}")
        if args.file and p.suffix.lower() not in NATIVE_EXTS:
            raise SendError(f"Send-to-Kindle does not accept {p.suffix} files. "
                            f"Accepted: {', '.join(sorted(NATIVE_EXTS))}")
        title = args.title or p.stem.replace("_", " ")
        if p.suffix.lower() == ".pdf" and (args.title or args.author):
            # Work on a copy so the user's file keeps its original metadata.
            dst = out_path(title)
            if dst.resolve() != p.resolve():
                dst.write_bytes(p.read_bytes())
            set_pdf_metadata(dst, args.title, args.author)
            return dst, title
        return p, title

    if args.checklist:
        text, src = read_input(args.checklist)
        title = args.title or (src.stem.replace("_", " ").title() if src else "Checklist")
        html = checklist_to_html(text, title, columns=args.columns,
                                 author=args.author or datetime.now().strftime("%d.%m.%Y %H:%M"),
                                 description=args.description or "", cover=not args.no_cover)
        pdf = Path(args.output).expanduser() if args.output else PDF_DIR / f"{safe_filename(title)} — {date_tag}.pdf"
        html_to_pdf(html, pdf)
        return pdf, title if args.output else pdf.stem

    if args.html:
        text, src = read_input(args.html)
        m = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.S | re.I)
        title = args.title or (htmllib.unescape(m.group(1)).strip() if m else None) \
            or (src.stem if src else "Document")
        pdf = out_path(title)
        html_to_pdf(text, pdf, base_url=src.parent if src else Path.cwd())
        set_pdf_metadata(pdf, title, args.author)
        return pdf, title

    if args.md:
        text, src = read_input(args.md)
        h1, body = markdown_to_html(text)
        title = args.title or h1 or (src.stem.replace("_", " ") if src else "Notes")
        page = eink_page(title, body, byline=args.description or "", author=args.author or "",
                         notes=args.notes)
        pdf = out_path(title)
        html_to_pdf(page, pdf, base_url=src.parent if src else Path.cwd())
        set_pdf_metadata(pdf, title, args.author)
        return pdf, title

    if args.url:
        a_title, body, site = fetch_article(args.url)
        title = args.title or a_title
        byline = args.description or f"{site} · {date_tag}"
        author = args.author or site[:35]
        page = eink_page(title, body, byline=byline, author=author, notes=args.notes)
        pdf = out_path(title)
        html_to_pdf(page, pdf, base_url=args.url)
        set_pdf_metadata(pdf, title, author)
        return pdf, title

    raise SendError("Nothing to send")


def main():
    parser = argparse.ArgumentParser(description="Send documents to a Kindle library")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pdf", help="PDF file to send")
    group.add_argument("--html", help="HTML file to render to PDF ('-' = stdin)")
    group.add_argument("--md", help="Markdown file to render as an e-ink PDF ('-' = stdin)")
    group.add_argument("--url", help="Web article to fetch and render as an e-ink PDF")
    group.add_argument("--checklist", help="Checklist text file -> checkbox PDF ('-' = stdin)")
    group.add_argument("--file", help="Kindle-native file sent as is (EPUB, DOCX, TXT, RTF, images...)")
    group.add_argument("--login", action="store_true", help="Only (re)do the Google login, send nothing")
    parser.add_argument("--title", help="Title in the Kindle library (default: from the document or file name)")
    parser.add_argument("--author", help="Author line shown under the title in the library (keep it <= 35 chars)")
    parser.add_argument("--description", help="Subtitle: cover page for checklists, byline for --md/--url")
    parser.add_argument("--to", help="Device name(s) from config.json or e-mail address(es), comma-separated")
    parser.add_argument("--subject", help="E-mail subject (default: the title)")
    parser.add_argument("--columns", type=int, default=1, choices=[1, 2, 3], help="Checklist columns (default 1)")
    parser.add_argument("--no-cover", action="store_true", help="Checklist: skip the cover page")
    parser.add_argument("--notes", action="store_true", help="--md/--url: add a ruled notes area at the end")
    parser.add_argument("--output", help="Where to save the generated PDF (default: pdfs/<title>.pdf)")
    parser.add_argument("--no-send", action="store_true", help="Build the PDF only, don't send it")
    args = parser.parse_args()

    try:
        if args.login:
            TOKEN_FILE.unlink(missing_ok=True)
            _browser_login()
            print("Google login OK")
            return
        path, title = build(args)
        log.info(f"Ready: {path}")
        if args.no_send:
            print(f"Saved: {path}")
            return
        attach_name = f"{safe_filename(title)}{path.suffix.lower()}"
        send_to_kindle(path, subject=args.subject or title, to=args.to, attach_name=attach_name)
        print(f"Sent to Kindle: {attach_name}")
    except SendError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
