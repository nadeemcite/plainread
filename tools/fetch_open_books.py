"""Download public-domain EPUBs from Project Gutenberg for whole-book test runs.

    python tools/fetch_open_books.py            # both books into open-books/
    python tools/fetch_open_books.py 46 11      # only these Gutenberg ids
    python tools/fetch_open_books.py --list

The books are public domain in the US. Check the law where you live before you share
anything made from them. open-books/ is in .gitignore: the books are never committed.
"""

from __future__ import annotations

import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "open-books"

# id, file name, why it is a useful test. Only short books (under 1 MB), so a
# whole-book run takes minutes, not hours.
BOOKS = [
    (46, "a-christmas-carol", "short (about 30,000 words): start here"),
    (11, "alice-in-wonderland", "short, with poems inside the story (--verse both)"),
]

MIRRORS = [
    "https://www.gutenberg.org/cache/epub/{id}/pg{id}-images-3.epub",
    "https://gutenberg.pglaf.org/cache/epub/{id}/pg{id}-images-3.epub",
    "https://mirrors.xmission.com/gutenberg/cache/epub/{id}/pg{id}-images-3.epub",
]


def fetch(book_id: int, dest: Path) -> str:
    last = ""
    for pattern in MIRRORS:
        url = pattern.format(id=book_id)
        req = urllib.request.Request(url, headers={"User-Agent": "plainread-fetch-open-books"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
        except (urllib.error.URLError, TimeoutError) as e:
            last = f"{url}: {e}"
            continue
        if not data.startswith(b"PK"):  # an EPUB is a zip file
            last = f"{url}: not an EPUB (the site may be down for maintenance)"
            continue
        tmp = dest.with_suffix(".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        return url
    raise RuntimeError(last or "no mirror answered")


def main(argv: list[str]) -> int:
    if "--list" in argv:
        for book_id, name, why in BOOKS:
            print(f"{book_id:>5}  {name:<32} {why}")
        return 0
    wanted = {int(a) for a in argv if a.isdigit()}
    books = [b for b in BOOKS if not wanted or b[0] in wanted]
    OUT.mkdir(exist_ok=True)
    failed = 0
    for book_id, name, why in books:
        dest = OUT / f"{name}.epub"
        if dest.exists():
            print(f"have  {dest.relative_to(ROOT)}")
            continue
        try:
            fetch(book_id, dest)
            print(f"got   {dest.relative_to(ROOT)}  ({why})")
        except RuntimeError as e:
            failed += 1
            print(f"FAIL  {name}: {e}", file=sys.stderr)
        time.sleep(1)  # be gentle with the volunteer-run mirrors
    print(
        "\nTry a few chunks first, then the whole book:\n"
        "  plainread convert open-books/a-christmas-carol.epub -o out/carol --sample 3\n"
        "  plainread convert open-books/a-christmas-carol.epub -o out/carol --level A2"
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
