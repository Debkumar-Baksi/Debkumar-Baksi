"""Refreshes the "Latest" list in README.md. Standard library only.

The list is plain text saved in the README, so nothing is fetched when someone
views the profile. If GitHub can't be reached, the README is left as it was.
"""
import datetime as dt
import json
import os
import urllib.request
from pathlib import Path

USER = "Debkumar-Baksi"
# Already listed under Work, or not a project. Add a name here to hide a repo.
SKIP = {USER, "PROJECT_PROMETHEUS", "tree_file_viewer", "Write_Yourself_A_Git",
        "basic_compiler", "Java-Blockchain", "repo-gardener"}
COUNT = 5
START, END = "<!-- latest:start -->", "<!-- latest:end -->"
README = Path(__file__).resolve().parent.parent / "README.md"


def fetch_repos():
    # Sorted by creation, not last push: repo-gardener pushes to old repos too.
    req = urllib.request.Request(
        f"https://api.github.com/users/{USER}/repos?per_page=100&sort=created",
        headers={"User-Agent": "profile-readme"})
    if token := os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as res:
        repos = json.load(res)
    return [r for r in repos if not r["fork"] and r["name"] not in SKIP][:COUNT]


def line(r):
    day = dt.date.fromisoformat(r["created_at"][:10])
    parts = [f'[{r["name"]}]({r["html_url"]})', r["language"], f"{day:%b %Y}"]
    return "- " + " · ".join(p for p in parts if p)


def main():
    repos = fetch_repos()
    if not repos:
        raise SystemExit("No repositories returned, README left as it was.")
    text = README.read_text(encoding="utf-8")
    head, rest = text.split(START, 1)
    tail = rest.split(END, 1)[1]
    block = "\n".join(map(line, repos))
    README.write_text(f"{head}{START}\n{block}\n{END}{tail}", encoding="utf-8", newline="\n")
    print(block)


if __name__ == "__main__":
    main()
