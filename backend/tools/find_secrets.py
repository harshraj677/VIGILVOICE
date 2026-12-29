"""Look for keys and passwords in what Git tracks, and in built apps if folders are given.

    python tools/find_secrets.py [FOLDER ...]      exit code 1 if something is found

Prints the file, the line and the kind. Never the secret. Run it before each commit.
"""

import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KINDS = {
    "Google API key": r"AIza[0-9A-Za-z_-]{35}",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{36}",
    "AWS key": r"\bAKIA[0-9A-Z]{16}\b",
    "LiveKit key pair": r"\bAPI[A-Za-z0-9]{12,}: *[A-Za-z0-9]{32,}",
    "secret in a setting": r"(?im)^[ \t]*[A-Z_]*(?:SECRET|PASSWORD|API_KEY|TOKEN)[ \t]*=[ \t]*"
                           r"['\"]?(?!CHANGE_ME)[A-Za-z0-9+/_-]{20,}",
    "database password": r"postgres(?:ql)?(?:\+\w+)?://\w+:(?!CHANGE_ME|PASSWORD|hidden-pass|x@|y@)"
                         r"[^@\s{$<]{6,}@",
}
FORBIDDEN = re.compile(r"(^|/)\.env(\.(?!example$)[^/]*)?$|\.(pem|key|p12|pfx|dump)$")
TEXT_LIMIT = 20_000_000


def look(path: Path, name: str) -> Iterator[str]:
    if FORBIDDEN.search(name):
        yield f"{name}: this kind of file must not be here"
    if not path.is_file() or path.stat().st_size > TEXT_LIMIT:
        return
    words = path.read_bytes().decode("utf-8", "ignore")
    for kind, pattern in KINDS.items():
        for match in re.finditer(pattern, words):
            yield f"{name}:{words.count(chr(10), 0, match.start()) + 1}: {kind}"


def tracked() -> list[str]:
    """Tracked files, and new ones that are not ignored."""
    listed = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            cwd=ROOT, capture_output=True, check=True).stdout
    return [n for n in listed.decode().split("\0") if n]


def main(folders: list[str]) -> int:
    found = [line for name in tracked() for line in look(ROOT / name, name)]
    for folder in map(Path, folders):
        found += [line for p in sorted(folder.rglob("*")) for line in look(p, str(p))]
    print("\n".join(found) or "No secrets found.")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
