"""Locate, fetch and run the PanGloss CLI. Optional dependency, pinned by sha256."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Iterable, Optional, Sequence

USER_DATA_DIR = Path.home() / ".flextoolsmcp"
ENV_VAR = "PANGLOSS_EXE"
DEFAULT_WORD_TIMEOUT_MS = 10_000


class PanglossError(RuntimeError):
    """PanGloss is missing, failed, or produced unreadable output."""


def release() -> dict:
    return json.loads((Path(__file__).with_name("pangloss-release.json")).read_text(encoding="utf-8"))


def asset_key() -> str:
    return "win-x64" if sys.platform == "win32" else "linux-x64"


def install_path(root: Optional[Path] = None) -> Path:
    exe = "pangloss.exe" if sys.platform == "win32" else "pangloss"
    return (root or USER_DATA_DIR) / "pangloss" / f"v{release()['version']}" / exe


def locate(root: Optional[Path] = None) -> Optional[Path]:
    """``$PANGLOSS_EXE``, then the pinned install, then ``PATH``. None if absent."""
    env = os.environ.get(ENV_VAR)
    if env and Path(env).is_file():
        return Path(env)
    pinned = install_path(root)
    if pinned.is_file():
        return pinned
    found = shutil.which("pangloss")
    return Path(found) if found else None


def require(root: Optional[Path] = None) -> Path:
    exe = locate(root)
    if exe is None:
        raise PanglossError(
            "PanGloss is not installed. Run `python -m flextoolsmcp.regress fetch` "
            f"(pinned v{release()['version']}, sha256-verified) or set {ENV_VAR}."
        )
    return exe


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(root: Optional[Path] = None, url: Optional[str] = None, sha256: Optional[str] = None) -> Path:
    """Download the pinned release asset, verify its sha256, install it. Explicit only."""
    asset = release()["assets"][asset_key()]
    url, want = url or asset["url"], (sha256 or asset["sha256"]).lower()
    dest = install_path(root)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        with urllib.request.urlopen(url) as resp, open(part, "wb") as out:  # noqa: S310 (pinned URL)
            shutil.copyfileobj(resp, out)
        got = sha256_of(part)
        if got != want:
            raise PanglossError(f"sha256 mismatch for {url}: expected {want}, got {got}")
        os.replace(part, dest)
    finally:
        part.unlink(missing_ok=True)
    if sys.platform != "win32":
        dest.chmod(0o755)
    return dest


def run_batch(
    exe: Path,
    grammar: Path,
    words_file: Path,
    out_dir: Path,
    *,
    without: Sequence[str] = (),
    word_timeout_ms: int = DEFAULT_WORD_TIMEOUT_MS,
    extra_args: Iterable[str] = (),
) -> tuple[Path, Path]:
    """Run ``pangloss batch``; return (batch TSV, analyses JSONL)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    tsv, jsonl = out_dir / "batch.tsv", out_dir / "analyses.jsonl"
    for p in (tsv, jsonl):
        p.unlink(missing_ok=True)
    cmd = [str(exe), "batch", str(grammar), str(words_file), "--out", str(tsv),
           "--analyses", str(jsonl), "--query-fields", "--word-timeout-ms", str(word_timeout_ms)]
    if without:
        cmd += ["--without", ",".join(without)]
    cmd += list(extra_args)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not tsv.is_file() or not jsonl.is_file():
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        raise PanglossError(f"pangloss batch failed (exit {proc.returncode}): " + " | ".join(tail))
    return tsv, jsonl
