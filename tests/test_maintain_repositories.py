import importlib.util
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).parents[1]
SCRIPT = ROOT / "scripts" / "maintain_repositories.py"
WORKFLOW = ROOT / ".github" / "workflows" / "repository-maintenance.yml"
WORKER = ROOT / ".github" / "workflows" / "repository-maintenance-worker.md"
SCANNER_SPEC = importlib.util.spec_from_file_location(
    "scan_repository_secrets", ROOT / "scripts" / "scan_repository_secrets.py"
)
scanner = importlib.util.module_from_spec(SCANNER_SPEC)
SCANNER_SPEC.loader.exec_module(scanner)
SPEC = importlib.util.spec_from_file_location("maintain_repositories", SCRIPT)
maintenance = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(maintenance)


class MaintenanceSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.repo = {
            "full_name": "Debkumar-Baksi/sample",
            "name": "sample",
            "owner": {"login": "Debkumar-Baksi"},
            "created_at": (datetime.now(timezone.utc) - timedelta(days=100)).isoformat(),
            "default_branch": "main",
            "description": "A verified project description.",
            "language": "Python",
            "pushed_at": "2025-01-01T00:00:00Z",
            "size": 20,
            "private": False,
            "fork": False,
            "archived": False,
        }

    def test_only_public_owned_nonfork_nonarchived_repositories_are_kept(self):
        candidates = [
            self.repo,
            {**self.repo, "full_name": "Debkumar-Baksi/private", "private": True},
            {**self.repo, "full_name": "Debkumar-Baksi/fork", "fork": True},
            {**self.repo, "full_name": "Debkumar-Baksi/archived", "archived": True},
            {**self.repo, "full_name": "someone/other",
             "owner": {"login": "someone"}},
        ]
        self.assertEqual(maintenance.public_owned_repositories(candidates), [self.repo])

    def test_unchanged_repository_is_filtered_before_candidate_selection(self):
        state = maintenance.load_state(Path("/does/not/exist/state.json"))
        state["repositories"][self.repo["full_name"]] = {
            "fingerprint": maintenance.repository_fingerprint(self.repo)
        }
        self.assertIsNone(maintenance.select_candidate([self.repo], state))

    def test_dry_run_uses_separate_fingerprint_from_production(self):
        state = maintenance.load_state(Path("/does/not/exist/state.json"))
        state["repositories"][self.repo["full_name"]] = {
            "fingerprint": maintenance.repository_fingerprint(self.repo)
        }
        self.assertIsNotNone(maintenance.select_candidate([self.repo], state, dry_run=True))
        state["repositories"][self.repo["full_name"]]["preview_fingerprint"] = (
            maintenance.repository_fingerprint(self.repo)
        )
        self.assertIsNone(maintenance.select_candidate([self.repo], state, dry_run=True))

    def test_new_and_missing_readme_repositories_have_priority(self):
        recent = {
            **self.repo,
            "full_name": "Debkumar-Baksi/new",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        missing = {**self.repo, "full_name": "Debkumar-Baksi/missing", "_readme_missing": True}
        old = {**self.repo, "full_name": "Debkumar-Baksi/old"}
        state = maintenance.load_state(Path("/does/not/exist/state.json"))
        first = maintenance.select_candidate([old, recent, missing], state)
        self.assertEqual(first, (missing, "priority"))

    def test_scheduler_alternates_priority_and_backlog_to_avoid_starvation(self):
        recent = {
            **self.repo,
            "full_name": "Debkumar-Baksi/new",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        old = {**self.repo, "full_name": "Debkumar-Baksi/old"}
        state = maintenance.load_state(Path("/does/not/exist/state.json"))
        self.assertEqual(maintenance.select_candidate([recent, old], state)[1], "priority")
        state["last_group"] = "priority"
        self.assertEqual(maintenance.select_candidate([recent, old], state)[1], "backlog")

    def test_round_robin_cursor_moves_past_last_processed_repository(self):
        repos = [
            {**self.repo, "full_name": f"Debkumar-Baksi/repo-{index}"}
            for index in range(3)
        ]
        state = maintenance.load_state(Path("/does/not/exist/state.json"))
        state["priority_cursor"] = repos[0]["full_name"]
        selected = maintenance.select_candidate(
            [{**repo, "_readme_missing": True} for repo in repos], state
        )
        self.assertEqual(selected[0]["full_name"], repos[1]["full_name"])

    def test_candidate_fingerprint_changes_when_repository_changes(self):
        changed = {**self.repo, "pushed_at": "2026-02-01T00:00:00Z"}
        self.assertNotEqual(
            maintenance.repository_fingerprint(self.repo),
            maintenance.repository_fingerprint(changed),
        )

    def test_state_round_trips_atomically(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "state.json"
            original = maintenance.load_state(path)
            original["priority_cursor"] = self.repo["full_name"]
            maintenance.save_state(path, original)
            self.assertEqual(maintenance.load_state(path), original)

    def test_secret_scanner_blocks_token_like_content_without_logging_value(self):
        token = "ghp_" + ("x" * 36)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "src").mkdir()
            (root / "src" / "credentials.py").write_text(f'token = "{token}"\n')
            output = io.StringIO()
            with patch.object(sys, "argv", ["scan_repository_secrets.py", temp]):
                with redirect_stderr(output):
                    result = scanner.main()
        self.assertEqual(result, 1)
        self.assertIn("src/credentials.py", output.getvalue())
        self.assertNotIn(token, output.getvalue())

    def test_secret_scanner_fails_closed_on_oversized_text_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "large.py").write_text("x" * (scanner.MAX_FILE_BYTES + 1))
            with patch.object(sys, "argv", ["scan_repository_secrets.py", temp]):
                with self.assertRaisesRegex(RuntimeError, "oversized text file"):
                    scanner.main()

    def test_rate_limit_retry_delay_honors_github_reset_header(self):
        headers = {"X-RateLimit-Reset": str(int(datetime.now(timezone.utc).timestamp()) + 600)}
        self.assertGreaterEqual(maintenance.retry_delay(headers, 0), 599)
        self.assertLessEqual(maintenance.retry_delay(headers, 0), 601)

    def test_dispatch_sends_one_target_and_dry_run_to_the_worker(self):
        with patch.object(maintenance, "request_json", return_value={}) as request:
            maintenance.dispatch_worker(
                self.repo["full_name"], True, "abc123", "workflow-token"
            )
        args, kwargs = request.call_args
        self.assertIn(
            f"/repos/{maintenance.CENTRAL_REPOSITORY}/actions/workflows/"
            "repository-maintenance-worker.lock.yml/dispatches",
            args[0],
        )
        self.assertEqual(kwargs["method"], "POST")
        self.assertEqual(kwargs["payload"]["inputs"], {
            "target_repository": self.repo["full_name"],
            "dry_run": "true",
            "dispatch_id": "abc123",
        })

    def test_duplicate_readme_pull_requests_are_recognized(self):
        with patch.object(
            maintenance,
            "paginated",
            return_value=[{"title": "docs: maintain README improvements", "head": {"ref": "x"}}],
        ):
            self.assertTrue(maintenance.open_maintenance_pr(self.repo, "token"))

    def test_manual_target_matching_is_case_insensitive(self):
        self.assertEqual(
            maintenance.find_target([self.repo], "debkumar-baksi/SAMPLE"),
            self.repo,
        )

    def test_worker_validates_public_target_and_scans_before_agent(self):
        worker = WORKER.read_text()
        self.assertIn("validate_public_target.py", worker)
        self.assertIn("scan_repository_secrets.py", worker)
        self.assertLess(
            worker.index("validate_public_target.py"),
            worker.index("Checkout validated target"),
        )
        self.assertLess(
            worker.index("scan_repository_secrets.py"),
            worker.index("# Maintain one repository README"),
        )

    def test_worker_is_copilot_read_only_and_limits_output_to_readme(self):
        worker = WORKER.read_text()
        self.assertIn("engine: copilot", worker)
        self.assertIn("COPILOT_GITHUB_TOKEN", worker)
        self.assertIn("contents: read", worker)
        self.assertIn("target-repo: ${{ inputs.target_repository }}", worker)
        self.assertIn("- README.md", worker)
        self.assertIn("persist-credentials: false", worker)
        self.assertIn("max-turns: 8", worker)
        self.assertIn("protected-files: allowed", worker)
        self.assertIn("upload-artifact", worker)
        self.assertIn("Do not call `create_pull_request`", worker)
        self.assertIn(
            "Never commit, push, merge, or directly write",
            " ".join(worker.split()),
        )
        self.assertNotIn("pull-requests: write", worker)
        self.assertNotIn("contents: write", worker)

    def test_scheduler_has_disabled_schedule_gate_and_manual_dry_run(self):
        workflow = WORKFLOW.read_text()
        self.assertIn("vars.REPOSITORY_MAINTENANCE_ENABLED == 'true'", workflow)
        self.assertIn("default: true", workflow)
        self.assertIn("actions/cache/restore@v4", workflow)
        self.assertIn("actions/cache/save@v4", workflow)
        self.assertIn("actions: write", workflow)
        self.assertIn("GITHUB_TOKEN: ${{ github.token }}", workflow)
        self.assertNotIn("COPILOT_GITHUB_TOKEN", workflow)
        self.assertNotIn("npm install", workflow)

    def test_legacy_external_model_and_direct_cli_integrations_are_absent(self):
        files = [
            WORKFLOW,
            WORKER,
            SCRIPT,
            ROOT / "scripts" / "validate_public_target.py",
            ROOT / "scripts" / "scan_repository_secrets.py",
        ]
        content = "\n".join(path.read_text() for path in files)
        for obsolete in (
            "MODEL_API_KEY",
            "MODEL_API_BASE_URL",
            "MODEL_NAME",
            "generativelanguage.googleapis.com",
            "@github/copilot",
        ):
            self.assertNotIn(obsolete, content)


if __name__ == "__main__":
    unittest.main()
