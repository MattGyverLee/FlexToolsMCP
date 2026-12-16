"""Locate, fetch and run the PanGloss CLI. Optional dependency, pinned by sha256."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Dict, Iterable, Optional, Sequence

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


def version(exe: Path) -> Optional[str]:
    """What ``<exe> --version`` reports ("pangloss 0.8.1" -> "0.8.1"). None if it does not say."""
    try:
        proc = subprocess.run([str(exe), "--version"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.match(r"pangloss\s+v?(\S+)", proc.stdout.strip(), re.IGNORECASE)
    return m.group(1) if m and proc.returncode == 0 else None


def locate(root: Optional[Path] = None) -> Optional[Path]:
    """``$PANGLOSS_EXE`` (any version), then the pinned install, then a ``PATH`` copy of the
    pinned version (other tools ship their own PanGloss). None if absent."""
    env = os.environ.get(ENV_VAR)
    if env and Path(env).is_file():
        return Path(env)
    pinned = install_path(root)
    if pinned.is_file():
        return pinned
    found = shutil.which("pangloss")
    return Path(found) if found and version(Path(found)) == release()["version"] else None


def require(root: Optional[Path] = None) -> Path:
    exe = locate(root)
    if exe is None:
        other = shutil.which("pangloss")
        raise PanglossError(
            "PanGloss is not installed. Run `python -m flextoolsmcp.regress fetch` "
            f"(pinned v{release()['version']}, sha256-verified) or set {ENV_VAR}."
            + (f" Ignored {other} on PATH: its version is {version(Path(other)) or 'unknown'}." if other else "")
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
    _exec(cmd, tsv, jsonl)
    return tsv, jsonl


def msa_representatives(exe: Path, grammar: Path) -> Dict[str, str]:
    """``{merged MSA guid: the MSA guid PanGloss reports in its place}``, from ``pangloss import``."""
    with tempfile.TemporaryDirectory(prefix="regress-") as tmp:
        out = Path(tmp) / "snapshot.json"
        _exec([str(exe), "import", str(grammar), "--out", str(out)], out)
        return representatives_of(json.loads(out.read_text(encoding="utf-8")))


def representatives_of(snapshot: dict) -> Dict[str, str]:
    """PanGloss's ``MsaMerge::representative_of`` (FieldWorks' ``HCLoader.RepresentativeMSA``):
    the entry's first MSA that equals this one (or is it) and that a sense uses."""
    if not snapshot["morphology"]["parserParameters"].get("mergeMsas", True):  # omitted when true
        return {}
    lexicon = snapshot["lexicon"]
    equal_to = {e["msa"]: e["equalTo"] for e in lexicon["msaEquality"]}
    out: Dict[str, str] = {}
    for entry in lexicon["entries"]:
        in_use = {s.get("msa") for s in entry["senses"]}
        guids = [m["guid"] for m in entry["msas"]]
        for guid in guids:
            same = {guid, *equal_to.get(guid, ())}
            rep = next((g for g in guids if g in same and g in in_use), guid)
            if rep != guid:
                out[guid] = rep
    return out


def _exec(cmd: Sequence[str], *outputs: Path) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0 or not all(p.is_file() for p in outputs):
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-5:]
        raise PanglossError(f"pangloss {cmd[1]} failed (exit {proc.returncode}): " + " | ".join(tail))
