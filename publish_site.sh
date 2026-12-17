#!/usr/bin/env bash
# Publish the book's website to https://quantummechanicsbook.github.io/
#
# Run this only when the book is final. By default it is a dry run that changes
# nothing remote; add --go to commit, push and (optionally) create the release.
#
#   ./publish_site.sh v1.0          # dry run: rebuild site, show what would be pushed
#   ./publish_site.sh v1.0 --go     # rebuild, commit, push to GitHub
#
# Before the first real run:
#   1. In the GitHub organization "quantummechanicsbook" create the PUBLIC repository
#      "quantummechanicsbook.github.io" with no README, license or .gitignore.
#   2. Set a commit identity for this repository if git has none. The GitHub "noreply"
#      address keeps your real e-mail private (GitHub → Settings → Emails):
#        git config user.name  "Marcin Płodzień"
#        git config user.email "<id>+<login>@users.noreply.github.com"
#   3. Push authentication: either an SSH key added to your GitHub account
#      (remote git@github.com:...), or HTTPS with a personal access token when git
#      asks for a password.
#   4. Optional, for creating the release and uploading the PDFs automatically:
#        export GITHUB_TOKEN=<token with "Contents: read and write" on this repository>
#      Without it the script prints the files to upload by hand.
#
# After the first push: GitHub → repository → Settings → Pages →
# "Deploy from a branch", branch "main", folder "/ (root)".

set -euo pipefail

ORG="quantummechanicsbook"
REPO="quantummechanicsbook.github.io"
REMOTE_SSH="git@github.com:${ORG}/${REPO}.git"
REMOTE_HTTPS="https://github.com/${ORG}/${REPO}.git"
SITE_DIR="$(cd "$(dirname "$0")" && pwd)"

TAG="${1:-}"
GO="${2:-}"
if [[ -z "$TAG" || ! "$TAG" =~ ^v[0-9]+\.[0-9]+$ ]]; then
  echo "usage: $0 vX.Y [--go]" >&2
  exit 1
fi
DRY=1
# the tag must match the edition set in the book's preamble.tex
BOOKVER=$(grep -oP '\\newcommand\{\\bookversion\}\{\K[^}]+' "$(dirname "$0")/../book_version_1/preamble.tex" || true)
if [[ -n "$BOOKVER" && "v$BOOKVER" != "$TAG" ]]; then
  echo "STOP: tag $TAG does not match \\bookversion{$BOOKVER} in preamble.tex" >&2
  exit 1
fi
[[ "$GO" == "--go" ]] && DRY=0

cd "$SITE_DIR"
say() { printf '\n== %s\n' "$*"; }

say "1. Rebuild the downloads from the current book.pdf (preview mode)"
python3 make_site.py --preview

say "2. Rebuild index.html with links to release ${TAG}"
python3 make_site.py --release "$TAG"

for f in quantummechanicsbook.pdf quantummechanicsbook_A4_2up.pdf quantummechanicsbook_notebooks.zip \
         Volume_I.pdf Volume_II.pdf Volume_I_cover.pdf Volume_II_cover.pdf \
         bookbinder_note_EN.pdf bookbinder_note_PL.pdf; do
  if [[ ! -s "preview_downloads/$f" ]]; then
    echo "STOP: release asset preview_downloads/$f is missing or empty" >&2
    exit 1
  fi
done

say "3. Check that no e-mail address other than the contact address appears in the files to be published"
# HTML character entities are decoded first, so the entity-encoded contact address on the page is
# recognised. Exactly one address is allowed; any other e-mail-like string stops the script.
ALLOWED_EMAIL="marcin.plodzien@uj.edu.pl"
if ! python3 - "$ALLOWED_EMAIL" <<'PYEOF'
import html, re, sys
from pathlib import Path
allowed = sys.argv[1].lower()
skip_dirs = {"preview_downloads", ".git"}
skip_files = {"make_site.py", "check_links.py", "publish_site.sh"}
pat = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
found = []
for f in sorted(Path(".").rglob("*")):
    if not f.is_file() or skip_dirs & set(f.parts) or f.name in skip_files:
        continue
    data = f.read_bytes()
    if b"\0" in data[:8192]:
        continue  # binary file
    text = html.unescape(data.decode("utf-8", errors="replace"))
    for m in pat.finditer(text):
        if m.group(0).lower() != allowed:
            found.append(f"{f}: {m.group(0)}")
print("\n".join(found))
sys.exit(1 if found else 0)
PYEOF
then
  echo "STOP: an e-mail-like string other than ${ALLOWED_EMAIL} was found (listed above)." >&2
  exit 1
fi
echo "ok, only the contact address ${ALLOWED_EMAIL} (on the page) was found"

say "4. Prepare the git repository"
if [[ ! -d .git ]]; then
  if (( DRY )); then echo "(dry run) would run: git init -b main"; else git init -b main; fi
fi
if (( ! DRY )); then
  if ! git remote get-url origin >/dev/null 2>&1; then
    if ssh -o BatchMode=yes -T git@github.com 2>&1 | grep -q "successfully authenticated"; then
      git remote add origin "$REMOTE_SSH"
    else
      git remote add origin "$REMOTE_HTTPS"
    fi
  fi
  if ! git config user.name >/dev/null || ! git config user.email >/dev/null; then
    echo "STOP: set git user.name and user.email for this repository (see the header)." >&2
    exit 1
  fi
fi

say "5. Files that would be committed"
if [[ -d .git ]]; then
  git add -A --dry-run .
else
  find . -path ./preview_downloads -prune -o -path ./.git -prune -o -type f -print | sort
fi

if (( DRY )); then
  say "Dry run finished. Nothing was committed or pushed."
  echo "Release assets that would be uploaded for ${TAG}:"
  ls -1 preview_downloads/
  exit 0
fi

say "6. Commit and push"
git add -A .
git commit -m "Website for ${TAG}" || echo "nothing new to commit"
git push -u origin main

say "7. GitHub release ${TAG} with every file of preview_downloads/ (PDFs, cover, notebook ZIPs)"
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  API="https://api.github.com/repos/${ORG}/${REPO}"
  rel_json=$(curl -sS -X POST -H "Authorization: Bearer ${GITHUB_TOKEN}" \
       -H "Accept: application/vnd.github+json" "${API}/releases" \
       -d "{\"tag_name\":\"${TAG}\",\"name\":\"${TAG}\",\"target_commitish\":\"main\"}")
  rel_id=$(printf '%s' "$rel_json" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("id",""))')
  if [[ -z "$rel_id" ]]; then
    echo "Could not create the release. GitHub answered:" >&2
    printf '%s\n' "$rel_json" >&2
    exit 1
  fi
  for f in preview_downloads/*; do
    name=$(basename "$f")
    echo "uploading $name"
    curl -sS --fail -X POST -H "Authorization: Bearer ${GITHUB_TOKEN}" \
         -H "Content-Type: application/octet-stream" \
         --data-binary @"$f" \
         "https://uploads.github.com/repos/${ORG}/${REPO}/releases/${rel_id}/assets?name=${name}" >/dev/null
  done
  echo "release ${TAG} created with $(ls -1 preview_downloads | wc -l) files"
else
  echo "No GITHUB_TOKEN set. Create the release by hand:"
  echo "  https://github.com/${ORG}/${REPO}/releases/new  → tag ${TAG}, target main"
  echo "and upload every file of ${SITE_DIR}/preview_downloads/:"
  ls -1 preview_downloads/
fi

say "Done. If this was the first push, switch on Pages (see the header)."
echo "The site will appear at https://${REPO}/ within a few minutes."
