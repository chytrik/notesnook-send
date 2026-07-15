# notesnook-send

Send any single file (txt, md, html, pdf, docx) as a new note to
[Notesnook](https://notesnook.com/) via its
[Inbox API](https://help.notesnook.com/inbox-api/getting-started) — straight
from the command line, without opening the app. Scanned PDFs can be OCR'd
into the note body (tesseract), and you can also create a plain text note
without any file at all.

```bash
notesnook-send.py ~/Downloads/meeting-notes.md
notesnook-send.py contract-scan.pdf --ocr-full --lang ces
notesnook-send.py --title "Groceries" --body "milk, bread"
```

## Installation

Python 3.9+ and `curl` are required. Then, depending on which file types you
need (txt/html work with the stdlib alone):

```bash
pip install markdown    # .md
pip install pymupdf     # .pdf (text extraction and OCR rendering)
pip install mammoth     # .docx
```

For OCR (`--ocr`/`--ocr-full`) install tesseract plus the language packs you
need, e.g. on Debian/Ubuntu:

```bash
sudo apt install tesseract-ocr tesseract-ocr-eng tesseract-ocr-ces
```

Libraries are imported lazily — a missing one only affects its own file type.

## API key

Generate a key in the Notesnook app (Settings → Notesnook Inbox). The script
looks for it in this order:

1. `--api-key KEY`
2. env `NOTESNOOK_INBOX_KEY`
3. the file `~/.config/notesnook/inbox-key` (recommended; `chmod 600` it)

```bash
mkdir -p ~/.config/notesnook
printf '%s' 'nn__…' > ~/.config/notesnook/inbox-key
chmod 600 ~/.config/notesnook/inbox-key
```

## Usage

```
notesnook-send.py [FILE] [--type txt|md|pdf|docx|html] [--api-key KEY]
                  [--title TITLE] [--notebook ID ...] [--tag TAG ...]
                  [--ocr | --ocr-full | --body TEXT] [--lang LANG]
                  [--dry-run]
```

- `--type` — derived from the extension when omitted (`.md`, `.markdown`,
  `.txt`, `.pdf`, `.docx`, `.html`, `.htm`).
- `--title` — defaults to the file name without extension.
- `--notebook ID` — repeatable (a note may live in several notebooks).
  Without it, the note goes to the notebook in env
  `NOTESNOOK_DEFAULT_NOTEBOOK` if set, otherwise to no notebook. Notebook
  IDs are visible in the Notesnook app (notebook → share/link) or in the
  Inbox API docs.
- `--tag` — repeatable; accepts a tag name from an optional mapping file
  (see below) or a raw tag ID.
- `--ocr` / `--ocr-full` — PDF only: the note body becomes the OCR text of
  the **first page** / **all pages** (pymupdf renders at 300 dpi, tesseract
  reads it; with `--ocr-full`, pages are separated by `<hr>` and progress is
  reported on stderr). Meant for scans without a text layer.
- `--lang` — tesseract language(s) for OCR, e.g. `ces` or `ces+eng`
  (default: `eng`).
- `--body TEXT` — the note body is the given text; the file is then not
  converted (it only provides the default title) and may be omitted
  entirely — `--title` is required in that case. `--ocr`, `--ocr-full` and
  `--body` are mutually exclusive.
- `--dry-run` — print the final JSON payload, send nothing.

On success it prints a single line (title, notebooks, tags) and exits 0.
On failure it prints the HTTP status and the API response body to stderr and
exits 1. On 429 (rate limit: 60 requests/min) it waits 61 s and retries once.

## Conversion to HTML (by type)

The Inbox API accepts **HTML** content only. Conversions:

| Type | How |
|---|---|
| txt | HTML-escape, paragraphs from blank lines, `\n` → `<br>` |
| md | the `markdown` library with tables, fenced_code and sane_lists extensions |
| html | the `<body>` content is extracted and sent as-is |
| pdf | text extraction via pymupdf; a PDF with no text layer (scan) fails with a hint to use `--ocr` |
| pdf + `--ocr`/`--ocr-full` | first page / all pages → pymupdf pixmap 300 dpi → `tesseract stdin stdout -l LANG` → paragraphs as for txt, pages separated by `<hr>` |
| docx | the `mammoth` library (headings, lists, tables, bold/italics); images become inline base64 `<img>` automatically |

Every note starts with an italic metadata line:
`*created: YYYY-MM-DD · source: notesnook-send (file.ext)*`.

## Tag name mapping (optional)

If you don't want to remember tag IDs, drop a `mapping.json` next to the
script or into `~/.config/notesnook/` (any `mapping*.json` there is read):

```json
{"tags": {"reference": "62b0…", "note": "62b1…"}}
```

`--tag reference` then resolves to the ID; unknown names are passed through
unchanged as raw IDs.

## Notes on the Inbox API

Learned the hard way, may save you time:

- Cloudflare in front of `inbox.notesnook.com` blocks Python HTTP clients
  (urllib, requests) with error 1010 — that is why the script shells out to
  **curl** with a custom User-Agent. The payload goes to curl via stdin
  (`--data-binary @-`), so neither the key nor the data appear in the
  process list.
- The API **cannot**: create file attachments (inline base64 `<img>` images
  are the only binary content), set the creation date, write into the
  encrypted Vault, or create note-to-note links. If you need the original
  file attached, attach it manually in the app afterwards.
- Rate limit is 60 requests/min (HTTP 429 beyond that).

## License

[MIT](LICENSE)
