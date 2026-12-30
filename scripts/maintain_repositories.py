"""Discover and fairly schedule public repositories for the AW README worker."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Iterable


OWNER = os.environ.get("MAINTENANCE_OWNER", "Debkumar-Baksi")
TOKEN = os.environ.get("MAINTENANCE_GH_TOKEN")
WORKFLOW_TOKEN = os.environ.get("GITHUB_TOKEN")
CENTRAL_REPOSITORY = os.environ.get("GITHUB_REPOSITORY", f"{OWNER}/{OWNER}")
API = "https://api.github.com"
WORKER_WORKFLOW = "repository-maintenance-worker.lock.yml"
PR_TITLE_PREFIX = "docs: maintain README"
BRANCH_PREFIX = "docs/repository-maintenance"
NEW_REPOSITORY_PRIORITY_DAYS = 30
WORKER_WAIT_SECONDS = 3600
WORKER_POLL_SECONDS = 15
RETRIES = 4
TRANSIENT_STATUS = {408, 425, 429, 500, 502, 503, 504}
LOG = logging.getLogger("repository-maintenance")

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)sZ %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)


class MaintenanceError(RuntimeError):
    """A failure that should stop this run without hiding its cause."""


def load_state(path: Path) -> dict:
    if not path.is_file():
        return {
            "repositories": {},
            "priority_cursor": "",
            "backlog_cursor": "",
            "last_group": "",
        }
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise MaintenanceError(f"Unable to read persisted state: {exc}") from exc
    if not isinstance(state, dict) or not isinstance(state.get("repositories"), dict):
        raise MaintenanceError("Persisted maintenance state has an invalid format")
    state.setdefault("priority_cursor", "")
    state.setdefault("backlog_cursor", "")
    state.setdefault("last_group", "")
    return state


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_suffix(path.suffix + ".tmp")
    temp_path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp_path.replace(path)


def request_json(url: str, *, token: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "User-Agent": "repository-maintenance-agent",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if data is not None:
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    for attempt in range(RETRIES):
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = response.read()
                return json.loads(body) if body else {}
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")
            rate_limited = exc.code == 403 and (
                exc.headers.get("X-RateLimit-Remaining") == "0"
                or "rate limit" in detail.lower()
            )
            if (exc.code not in TRANSIENT_STATUS and not rate_limited) or attempt == RETRIES - 1:
                raise MaintenanceError(
                    f"GitHub API returned HTTP {exc.code} from "
                    f"{urllib.parse.urlsplit(url).netloc}"
                ) from exc
            delay = retry_delay(exc.headers, attempt)
            LOG.warning("GitHub API HTTP %s; retrying in %s seconds", exc.code, delay)
            time.sleep(delay)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == RETRIES - 1:
                raise MaintenanceError(f"GitHub API network request failed: {exc}") from exc
            delay = min(2**attempt, 30)
            LOG.warning("GitHub API request failed; retrying in %s seconds", delay)
            time.sleep(delay)
    raise MaintenanceError("GitHub API request exhausted retries")


def retry_delay(headers, attempt: int) -> int:
    retry_after = headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        return min(max(int(retry_after), 1), 900)
    if retry_after:
        try:
            seconds = int(
                (parsedate_to_datetime(retry_after) - datetime.now(timezone.utc)).total_seconds()
            )
            return min(max(seconds, 1), 900)
        except (TypeError, ValueError, OverflowError):
            pass
    rate_reset = headers.get("X-RateLimit-Reset")
    if rate_reset and rate_reset.isdigit():
        return min(max(int(rate_reset) - int(time.time()) + 1, 1), 900)
    return min(2**attempt, 30)


def paginated(path: str, token: str) -> Iterable[dict]:
    page = 1
    while True:
        separator = "&" if "?" in path else "?"
        result = request_json(
            f"{API}{path}{separator}per_page=100&page={page}", token=token
        )
        if not isinstance(result, list):
            raise MaintenanceError("GitHub API returned an unexpected paginated response")
        yield from result
        if len(result) < 100:
            return
        page += 1


def public_owned_repositories(repositories: Iterable[dict]) -> list[dict]:
    return [
        repo for repo in repositories
        if (repo.get("owner") or {}).get("login", "").casefold() == OWNER.casefold()
        and not repo.get("private")
        and not repo.get("fork")
        and not repo.get("archived")
    ]


def repository_fingerprint(repo: dict) -> str:
    relevant = {
        key: repo.get(key)
        for key in ("created_at", "default_branch", "description", "language", "pushed_at", "size")
    }
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()


def repository_is_unchanged(repo: dict, state: dict, dry_run: bool = False) -> bool:
    record = state["repositories"].get(repo["full_name"], {})
    key = "preview_fingerprint" if dry_run else "fingerprint"
    return record.get(key) == repository_fingerprint(repo)


def is_recent_repository(repo: dict) -> bool:
    created = repo.get("created_at")
    if not created:
        return False
    try:
        created_at = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return False
    return (datetime.now(timezone.utc) - created_at).days <= NEW_REPOSITORY_PRIORITY_DAYS


def rotate_after(repositories: list[dict], cursor: str) -> list[dict]:
    if not repositories or not cursor:
        return repositories
    for index, repo in enumerate(repositories):
        if repo["full_name"] == cursor:
            return repositories[index + 1:] + repositories[:index + 1]
    return repositories


def select_candidate(
    repositories: list[dict], state: dict, dry_run: bool = False
) -> tuple[dict, str] | None:
    eligible = [
        repo for repo in repositories
        if not repository_is_unchanged(repo, state, dry_run)
    ]
    priority = sorted(
        (
            repo for repo in eligible
            if is_recent_repository(repo) or repo.get("_readme_missing", False)
        ),
        key=lambda repo: (
            not repo.get("_readme_missing", False),
            repo.get("created_at", ""),
            repo["full_name"],
        ),
    )
    backlog = sorted(
        (repo for repo in eligible if repo not in priority),
        key=lambda repo: (repo.get("created_at", ""), repo["full_name"]),
    )
    priority = rotate_after(priority, state.get("priority_cursor", ""))
    backlog = rotate_after(backlog, state.get("backlog_cursor", ""))
    if not priority and not backlog:
        return None
    if priority and backlog:
        group = "backlog" if state.get("last_group") == "priority" else "priority"
    else:
        group = "priority" if priority else "backlog"
    selected = priority[0] if group == "priority" else backlog[0]
    return selected, group


def open_maintenance_pr(repo: dict, token: str) -> dict | None:
    for pull in paginated(
        f"/repos/{repo['full_name']}/pulls?state=open", token
    ):
        if (
            pull.get("title", "").startswith(PR_TITLE_PREFIX)
            or pull.get("head", {}).get("ref", "").startswith(BRANCH_PREFIX)
        ):
            return pull
    return None


def readme_missing(repo: dict, token: str) -> bool:
    url = f"{API}/repos/{repo['full_name']}/readme"
    try:
        request_json(url, token=token)
        return False
    except MaintenanceError as exc:
        if "HTTP 404" in str(exc):
            return True
        raise


def dispatch_worker(
    target_repository: str, dry_run: bool, dispatch_id: str, token: str
) -> None:
    request_json(
        f"{API}/repos/{CENTRAL_REPOSITORY}/actions/workflows/{WORKER_WORKFLOW}/dispatches",
        token=token,
        method="POST",
        payload={
            "ref": os.environ.get("GITHUB_REF_NAME", "main"),
            "inputs": {
                "target_repository": target_repository,
                "dry_run": str(dry_run).lower(),
                "dispatch_id": dispatch_id,
            },
        },
    )


def find_worker_run(dispatch_id: str, token: str) -> dict | None:
    runs = request_json(
        f"{API}/repos/{CENTRAL_REPOSITORY}/actions/workflows/{WORKER_WORKFLOW}/runs"
        "?event=workflow_dispatch&per_page=30",
        token=token,
    )
    for run in runs.get("workflow_runs", []):
        if dispatch_id in run.get("display_title", ""):
            return run
    return None


def wait_for_worker(dispatch_id: str, token: str) -> dict:
    deadline = time.monotonic() + WORKER_WAIT_SECONDS
    while time.monotonic() < deadline:
        run = find_worker_run(dispatch_id, token)
        if run and run.get("status") == "completed":
            return run
        time.sleep(WORKER_POLL_SECONDS)
    raise MaintenanceError("Timed out waiting for the Agentic Workflow worker")


def find_target(repositories: list[dict], target: str) -> dict | None:
    normalized = target.casefold()
    if "/" not in normalized:
        normalized = f"{OWNER}/{normalized}"
    return next(
        (repo for repo in repositories if repo["full_name"].casefold() == normalized),
        None,
    )


def main() -> int:
    if not TOKEN:
        LOG.error("MAINTENANCE_GH_TOKEN is not configured")
        return 2
    if not WORKFLOW_TOKEN:
        LOG.error("GITHUB_TOKEN is not configured for workflow dispatch")
        return 2

    dry_run = os.environ.get("DRY_RUN", "true").strip().casefold() not in {
        "0", "false", "no",
    }
    target_input = os.environ.get("TARGET_REPOSITORY", "").strip()
    if os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and not target_input:
        LOG.error("Manual runs require TARGET_REPOSITORY to name one public repository")
        return 2

    state_path = Path(os.environ.get(
        "MAINTENANCE_STATE_PATH", "repository-maintenance-state.json"
    ))
    state = load_state(state_path)
    try:
        repositories = public_owned_repositories(list(paginated(
            "/user/repos?affiliation=owner&visibility=public&sort=created&direction=desc",
            TOKEN,
        )))
        if target_input:
            target = find_target(repositories, target_input)
            if target is None:
                LOG.error("Requested repository is not an eligible public repository owned by %s", OWNER)
                return 2
            repositories = [target]

        candidates = []
        for repo in repositories:
            if repository_is_unchanged(repo, state, dry_run):
                continue
            if open_maintenance_pr(repo, TOKEN):
                LOG.info("Skipping %s because a maintenance pull request is already open",
                         repo["full_name"])
                continue
            repo["_readme_missing"] = readme_missing(repo, TOKEN)
            candidates.append(repo)

        selected = (
            (candidates[0], "priority") if target_input and candidates
            else select_candidate(candidates, state, dry_run)
        )
        if selected is None:
            LOG.info("No changed, eligible repositories need maintenance")
            save_state(state_path, state)
            return 0

        repo, group = selected
        dispatch_id = uuid.uuid4().hex[:12]
        LOG.info("Dispatching %s maintenance worker for %s (dry_run=%s)",
                 group, repo["full_name"], dry_run)
        dispatch_worker(repo["full_name"], dry_run, dispatch_id, WORKFLOW_TOKEN)
        run = wait_for_worker(dispatch_id, WORKFLOW_TOKEN)
        if run.get("conclusion") != "success":
            LOG.error("Worker run %s completed with conclusion %s",
                      run.get("html_url", "<unknown>"), run.get("conclusion"))
            return 1
        record = state["repositories"].setdefault(repo["full_name"], {})
        fingerprint_key = "preview_fingerprint" if dry_run else "fingerprint"
        record[fingerprint_key] = repository_fingerprint(repo)
        record["readme_missing"] = repo["_readme_missing"]
        record["last_status"] = "preview" if dry_run else "processed"
        record["processed_at"] = datetime.now(timezone.utc).isoformat()
        if not dry_run:
            state[f"{group}_cursor"] = repo["full_name"]
            state["last_group"] = group
        save_state(state_path, state)
        LOG.info("Worker completed successfully: %s", run.get("html_url", "<unknown>"))
        return 0
    except Exception:
        LOG.exception("Repository discovery or worker dispatch failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
