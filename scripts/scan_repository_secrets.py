"""Fail closed when likely credentials are present in target repository files."""

from __future__ import annotations

import re
import sys
from pathlib import Path


SKIP_DIRS = {
    ".git", ".idea", ".vscode", ".venv", "__pycache__", "build", "coverage",
    "dist", "node_modules", "target", "vendor",
}
MAX_FILE_BYTES = 1_000_000
MAX_SCANNED_FILES = 5_000
MAX_TOTAL_BYTES = 50_000_000
TEXT_SUFFIXES = {
    ".c", ".cc", ".cfg", ".cpp", ".cs", ".css", ".env", ".go", ".h", ".hpp",
    ".html", ".ini", ".java", ".js", ".json", ".jsx", ".kt", ".md", ".php",
    ".properties", ".py", ".rb", ".rs", ".sh", ".sql", ".swift", ".toml",
    ".ts", ".tsx", ".txt", ".xml", ".yaml", ".yml",
}
SECRET_PATTERN = re.compile(
    r"(?i)(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
    r"AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?:api[_-]?key|password|secret|token)\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{24,})"
)


def main() -> int:
    root = Path(sys.argv[1] if len(sys.argv) > 1 else ".").resolve()
    findings: list[str] = []
    scanned_files = 0
    scanned_bytes = 0
    for path in root.rglob("*"):
        if not path.is_file() or any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        try:
            size = path.stat().st_size
            if size > MAX_FILE_BYTES:
                if path.suffix.lower() in TEXT_SUFFIXES or not path.suffix:
                    raise RuntimeError(
                        f"Credential scan stopped at oversized text file: "
                        f"{path.relative_to(root).as_posix()}"
                    )
                continue
            scanned_files += 1
            scanned_bytes += size
            if scanned_files > MAX_SCANNED_FILES or scanned_bytes > MAX_TOTAL_BYTES:
                raise RuntimeError("Credential scan exceeded its repository size limits")
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if SECRET_PATTERN.search(text):
            findings.append(path.relative_to(root).as_posix())
    if findings:
        print(
            "Potential credentials found; source contents were not sent to the agent: "
            + ", ".join(sorted(findings)),
            file=sys.stderr,
        )
        return 1
    print("No likely credentials found in scanned text files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
