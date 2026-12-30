"""Validate a target repository before checkout or agent execution."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from maintain_repositories import API, OWNER, TOKEN, MaintenanceError, paginated, request_json


def main() -> int:
    target = os.environ.get("TARGET_REPOSITORY", "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", target):
        print("TARGET_REPOSITORY must be an owner/repository slug", file=sys.stderr)
        return 2
    requested_owner, requested_name = target.split("/", 1)
    if requested_owner.casefold() != OWNER.casefold():
        print("Target repository must belong to the configured account", file=sys.stderr)
        return 2
    if not TOKEN:
        print("MAINTENANCE_GH_TOKEN is not configured", file=sys.stderr)
        return 2

    try:
        repo = request_json(f"{API}/repos/{target}", token=TOKEN)
        if (
            repo.get("private")
            or repo.get("fork")
            or repo.get("archived")
            or (repo.get("owner") or {}).get("login", "").casefold() != OWNER.casefold()
        ):
            print("Target must be a public, non-fork, non-archived owned repository",
                  file=sys.stderr)
            return 2
        if repo.get("name", "").casefold() != requested_name.casefold():
            print("GitHub resolved a different repository than requested", file=sys.stderr)
            return 2
        for pull in paginated(f"/repos/{target}/pulls?state=open", TOKEN):
            if (
                pull.get("title", "").startswith("docs: maintain README")
                or pull.get("head", {}).get("ref", "").startswith(
                    "docs/repository-maintenance"
                )
            ):
                print("An open README maintenance pull request already exists", file=sys.stderr)
                return 2
    except MaintenanceError as exc:
        print(f"Unable to validate target repository: {exc}", file=sys.stderr)
        return 1

    output = Path(os.environ["GITHUB_OUTPUT"])
    with output.open("a", encoding="utf-8") as handle:
        handle.write(f"target_repository={repo['full_name']}\n")
        handle.write(f"default_branch={repo['default_branch']}\n")
    print(f"Validated public target {repo['full_name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
