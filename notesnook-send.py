#!/usr/bin/env python3
"""Send any file as a note to Notesnook via the Inbox API.

Dependencies (by file type; txt/html need only the stdlib):
  pip install markdown pymupdf mammoth
OCR (--ocr/--ocr-full) additionally needs the tesseract binary:
  apt install tesseract-ocr tesseract-ocr-eng   # plus language packs you need

Usage:
  notesnook-send.py [FILE] [--type txt|md|pdf|docx|html] [--api-key KEY]
                    [--title TITLE] [--notebook ID ...] [--tag TAG ...]
                    [--ocr | --ocr-full | --body TEXT] [--lang LANG]
                    [--dry-run]

API key resolution order: --api-key, env NOTESNOOK_INBOX_KEY, or the file
~/.config/notesnook/inbox-key. Generate the key in the Notesnook app
(Settings -> Notesnook Inbox).

Note body: by default FILE is converted according to its type. --ocr instead
OCRs the first page of a PDF, --ocr-full all pages (tesseract, language via
--lang). --body TEXT uses the given text as the body; FILE then only provides
the default title and may be omitted entirely (--title is required then).

Notebooks and tags: --notebook takes notebook IDs; without it the note goes
to the notebook in env NOTESNOOK_DEFAULT_NOTEBOOK if set, otherwise to no
notebook. --tag accepts a tag name from an optional mapping.json (see README)
or a raw tag ID. The Inbox API cannot create file attachments -- attach the
original file manually in the app if you need it.

The API call runs through a curl subprocess: Cloudflare blocks Python HTTP
clients (urllib/requests) with error 1010. The payload is passed to curl via
stdin so neither the key nor the data show up in the process list. Rate
limit is 60 requests/min; on 429 the script waits 61 s and retries once.
"""
import argparse, datetime, html, json, os, re, subprocess, sys, time
from pathlib import Path

INBOX_URL = "https://inbox.notesnook.com/"
DEFAULT_NOTEBOOK = os.environ.get("NOTESNOOK_DEFAULT_NOTEBOOK")
KEY_FILE = Path.home() / ".config" / "notesnook" / "inbox-key"
EXT_TYPES = {".txt": "txt", ".md": "md", ".markdown": "md",
             ".pdf": "pdf", ".docx": "docx", ".html": "html", ".htm": "html"}


def text_to_html(text):
    paras = re.split(r"\n\s*\n", text.strip())
    return "".join(
        "<p>" + html.escape(p.strip()).replace("\n", "<br>") + "</p>"
        for p in paras if p.strip())


def txt_to_html(path):
    return text_to_html(path.read_text(encoding="utf-8"))


def md_to_html(path):
    import markdown
    return markdown.markdown(path.read_text(encoding="utf-8"),
                             extensions=["tables", "fenced_code", "sane_lists"])


def html_to_html(path):
    text = path.read_text(encoding="utf-8")
    m = re.search(r"<body[^>]*>(.*?)</body>", text, re.S | re.I)
    return m.group(1).strip() if m else text


def pdf_to_html(path):
    import fitz  # pymupdf
    with fitz.open(path) as doc:
        pages = [page.get_text().strip() for page in doc]
    text = "\n\n".join(p for p in pages if p)
    if not text.strip():
        sys.exit(f"Error: PDF has no text layer (scanned?) — try --ocr: {path}")
    return text_to_html(text)


def ocr_to_html(path, lang, all_pages=False):
    """OCR a PDF (first page or all): pymupdf render -> PNG -> tesseract."""
    import fitz  # pymupdf
    page_htmls = []
    with fitz.open(path) as doc:
        if not doc.page_count:
            sys.exit(f"Error: PDF has no pages: {path}")
        count = doc.page_count if all_pages else 1
        for i in range(count):
            if count > 1:
                print(f"OCR page {i + 1}/{count}…", file=sys.stderr)
            png = doc[i].get_pixmap(dpi=300).tobytes("png")
            r = subprocess.run(["tesseract", "stdin", "stdout", "-l", lang],
                               input=png, capture_output=True)
            if r.returncode != 0:
                sys.exit("Error: tesseract failed: "
                         + r.stderr.decode("utf-8", errors="replace").strip())
            text = r.stdout.decode("utf-8", errors="replace").strip()
            if text:
                page_htmls.append(text_to_html(text))
    if not page_htmls:
        sys.exit(f"Error: OCR found no text: {path}")
    return "<hr>".join(page_htmls)


def docx_to_html(path):
    import mammoth  # embeds images as inline base64 <img> by default
    with path.open("rb") as f:
        result = mammoth.convert_to_html(f)
    for msg in result.messages:
        print(f"mammoth: {msg.type}: {msg.message}", file=sys.stderr)
    return result.value


CONVERTERS = {"txt": txt_to_html, "md": md_to_html, "html": html_to_html,
              "pdf": pdf_to_html, "docx": docx_to_html}


def meta_header(origin):
    today = datetime.date.today().isoformat()
    return (f"<p><em>created: {today} · source: notesnook-send"
            f"{' (' + html.escape(origin) + ')' if origin else ''}</em></p><hr>")


def default_api_key():
    key = os.environ.get("NOTESNOOK_INBOX_KEY")
    if key:
        return key
    if KEY_FILE.is_file():
        return KEY_FILE.read_text(encoding="utf-8").strip()
    return None


def resolve_tags(tags):
    """Tag name from mapping*.json -> ID; unknown values pass through as IDs."""
    known = {}
    for directory in (Path(__file__).resolve().parent, KEY_FILE.parent):
        for p in sorted(directory.glob("mapping*.json")):
            try:
                known.update(json.loads(p.read_text()).get("tags") or {})
            except (OSError, json.JSONDecodeError):
                pass
    return [known.get(t) or t for t in tags]


def send(payload, key):
    cmd = ["curl", "-sS", "-w", "\n%{http_code}",
           "-X", "POST", INBOX_URL,
           "-H", "Content-Type: application/json",
           "-H", f"Authorization: {key}",
           "-H", "User-Agent: notesnook-send/1.0",
           "--data-binary", "@-"]
    data = json.dumps(payload, ensure_ascii=False)
    for attempt in (1, 2):
        out = subprocess.run(cmd, input=data, capture_output=True,
                             text=True).stdout
        body, _, status = out.rpartition("\n")
        if status == "429" and attempt == 1:
            print("429 Too Many Requests — waiting 61 s before retrying…")
            time.sleep(61)
            continue
        return status, body.strip()


def main():
    ap = argparse.ArgumentParser(
        description="Send a file as a note to Notesnook (Inbox API).")
    ap.add_argument("file", type=Path, nargs="?",
                    help="path to the file (optional with --body)")
    ap.add_argument("--type", choices=sorted(CONVERTERS),
                    help="file type; default derived from the extension")
    body_src = ap.add_mutually_exclusive_group()
    body_src.add_argument("--ocr", action="store_true",
                          help="body = OCR text of the first PDF page (tesseract)")
    body_src.add_argument("--ocr-full", action="store_true",
                          help="body = OCR text of all PDF pages")
    body_src.add_argument("--body", metavar="TEXT",
                          help="body = the given text (file is not converted)")
    ap.add_argument("--lang", default="eng", metavar="LANG",
                    help="tesseract OCR language(s), e.g. ces or ces+eng "
                         "(default: eng)")
    ap.add_argument("--api-key", default=default_api_key(),
                    help="Inbox API key (default: env NOTESNOOK_INBOX_KEY, "
                         "then ~/.config/notesnook/inbox-key)")
    ap.add_argument("--title", help="note title (default: file name)")
    ap.add_argument("--notebook", action="append", default=[], metavar="ID",
                    help="notebook ID, repeatable "
                         "(default: env NOTESNOOK_DEFAULT_NOTEBOOK)")
    ap.add_argument("--tag", action="append", default=[],
                    help="tag (name from mapping*.json or a raw ID), repeatable")
    ap.add_argument("--dry-run", action="store_true",
                    help="print the payload, send nothing")
    args = ap.parse_args()

    if args.file and not args.file.is_file():
        sys.exit(f"Error: file not found: {args.file}")
    if not args.file and args.body is None:
        sys.exit("Error: pass a file, or --body together with --title")
    if not args.file and not args.title:
        sys.exit("Error: --title is required when no file is given")
    if not args.dry_run and not args.api_key:
        sys.exit("Error: missing API key (--api-key, env NOTESNOOK_INBOX_KEY, "
                 "or ~/.config/notesnook/inbox-key)")

    if args.body is not None:
        mode = "body"
        origin = args.file.name if args.file else None
        body_html = text_to_html(args.body)
    else:
        ftype = args.type or EXT_TYPES.get(args.file.suffix.lower())
        if not ftype:
            sys.exit(f"Error: unsupported extension '{args.file.suffix}' — "
                     f"pass --type ({', '.join(sorted(CONVERTERS))})")
        if args.ocr or args.ocr_full:
            if ftype != "pdf":
                sys.exit("Error: --ocr/--ocr-full only works for PDF")
            scope = "all pages" if args.ocr_full else "first page"
            mode = f"ocr {args.lang}, {scope}"
            origin = f"{args.file.name}, OCR {scope}"
            body_html = ocr_to_html(args.file, args.lang,
                                    all_pages=args.ocr_full)
        else:
            mode = ftype
            origin = args.file.name
            body_html = CONVERTERS[ftype](args.file)

    notebooks = args.notebook or ([DEFAULT_NOTEBOOK] if DEFAULT_NOTEBOOK else [])
    payload = {
        "title": args.title or args.file.stem,
        "type": "note",
        "source": "notesnook-send",
        "version": 1,
        "content": {"type": "html",
                    "data": meta_header(origin) + body_html},
    }
    if notebooks:
        payload["notebookIds"] = notebooks
    tag_ids = resolve_tags(args.tag)
    if tag_ids:
        payload["tagIds"] = tag_ids

    if args.dry_run:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return

    status, body = send(payload, args.api_key)
    if status == "200":
        print(f"Sent: “{payload['title']}” ({mode})"
              + (f" → notebook(s): {', '.join(notebooks)}" if notebooks else "")
              + (f" · tags: {', '.join(tag_ids)}" if tag_ids else ""))
    else:
        sys.exit(f"HTTP error {status}: {body}")


if __name__ == "__main__":
    main()
