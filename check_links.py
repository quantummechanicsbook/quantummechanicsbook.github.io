#!/usr/bin/env python3
"""Check that every local link of index.html resolves.

Local links (href/src without a scheme) must point to an existing file, relative to the folder
of index.html; a '#id' fragment must name an id on the page. External links are counted but not
fetched, except that links to GitHub release assets (.../releases/download/TAG/NAME) must name
a file in preview_downloads/, which publish_site.sh uploads to the release. The only mailto link
allowed is the contact address. Also reports the page weight (index.html + style.css, and the
cover image).

Usage: python check_links.py [path/to/index.html]
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

CONTACT = "mailto:marcin.plodzien" + "@" + "uj.edu.pl"
RELEASE = re.compile(r"^https://github\.com/[^/]+/[^/]+/releases/download/[^/]+/([^/#?]+)$")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.ids = [], set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        for key in ("href", "src"):
            if a.get(key):
                self.links.append((tag, a[key]))


def check(index, verbose=True):
    index = Path(index).resolve()
    root = index.parent
    p = Links()
    p.feed(index.read_text(encoding="utf-8"))
    bad, local, external, assets = [], 0, 0, 0
    for tag, url in p.links:
        u = urlsplit(url)
        if u.scheme in ("http", "https"):
            external += 1
            m = RELEASE.match(url.split("#")[0])
            if m:
                assets += 1
                if not (root / "preview_downloads" / unquote(m.group(1))).is_file():
                    bad.append((url, "release asset missing in preview_downloads/"))
            continue
        if u.scheme in ("data", "mailto"):
            if u.scheme == "mailto" and url != CONTACT:
                bad.append((url, "mailto link other than the contact address"))
            continue
        local += 1
        if not u.path:
            if u.fragment and u.fragment not in p.ids:
                bad.append((url, "no element with this id"))
            continue
        target = (root / unquote(u.path)).resolve()
        if not target.is_file():
            bad.append((url, "file not found"))
    weight = index.stat().st_size + (root / "style.css").stat().st_size
    cover = root / "cover.webp"
    if verbose:
        print(f"Link check: {local} local links, {len(bad)} broken; {external} external links (not fetched"
              + (f", {assets} of them release assets, checked against preview_downloads/" if assets else "") + ")")
        for url, why in bad:
            print(f"  BROKEN {url}: {why}")
        print(f"Page weight: index.html + style.css = {weight / 1024:.1f} kB"
              + (f"; cover.webp = {cover.stat().st_size / 1024:.1f} kB" if cover.exists() else ""))
    return not bad


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.exit(0 if check(sys.argv[1] if len(sys.argv) > 1 else here / "index.html") else 1)
