# -*- coding: utf-8 -*-
"""
T026 (project-access-queue, D4): does `commit_log_reader` decode the real shared
metadata exactly as LCM itself reports it?

Two real separate LCM processes attach to a disposable copy of Sena 3 with
sharing ON (one stays attached, one detaches like a parse worker). Each child
reports the metadata by reflection on LCM's own objects (the way
`parse/lcm_storer.py` reads it) when asked. This process holds no LCM handle and
decodes the section with the production reader only; the two must agree on every
peer (guid, pid, generation), the master and the generations, while both are
attached, and again after one has closed.

Live: `FLEXLIBS_REQUIRE_LIVE=1 python -m pytest tests/test_commit_log_reader_live.py -m requires_flex -q`
(unset FLEXTOOLSMCP_LCM_MUTEX_CHECK; it is not needed here).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.requires_flex

HERE = Path(__file__).resolve()
_SUPPORT = str(HERE.parent / "live_support")
if _SUPPORT not in sys.path:
    sys.path.insert(0, _SUPPORT)


def _need_live(reason: str):
    if os.environ.get("FLEXLIBS_REQUIRE_LIVE") == "1":
        pytest.fail(f"live prerequisite missing (FLEXLIBS_REQUIRE_LIVE=1): {reason}")
    pytest.skip(reason)


# ---------------------------------------------------------------------------
# Child: one LCM process that reports the metadata by reflection on demand
# ---------------------------------------------------------------------------

def _reflect(cache) -> dict:
    import System
    itype = cache.GetType().Assembly.GetType("SIL.LCModel.Infrastructure.IDataStorer")
    ds = cache.ServiceLocator.GetService(itype)
    t = ds.GetType()
    bf = System.Reflection.BindingFlags
    flags = bf.NonPublic | bf.Instance | bf.Public | bf.Static
    peer = t.GetField("m_peerID", flags).GetValue(ds)
    mm = t.GetField("m_commitLogMetadata", flags).GetValue(ds)
    stream = mm.CreateViewStream()
    try:
        md = t.GetMethod("GetMetadata", flags).Invoke(None, [stream])
        mt = md.GetType()
        peers = []
        for kv in mt.GetField("Peers").GetValue(md):
            e = kv.Value
            et = e.GetType()
            peers.append({
                "guid": str(kv.Key),
                "pid": int(et.GetField("ProcessID").GetValue(e)),
                "generation": int(et.GetField("Generation").GetValue(e)),
            })
        return {
            "own_peer": str(peer),
            "master": str(mt.GetField("Master").GetValue(md)),
            "current_generation": int(mt.GetField("CurrentGeneration").GetValue(md)),
            "file_generation": int(mt.GetField("FileGeneration").GetValue(md)),
            "log_offset": int(mt.GetField("LogOffset").GetValue(md)),
            "log_length": int(mt.GetField("LogLength").GetValue(md)),
            "padding": int(mt.GetField("Padding").GetValue(md)),
            "peers": peers,
        }
    finally:
        stream.Dispose()


def _child(project: str, work: str, detach: bool) -> None:
    import detach_probe as dp
    FLExProject, HeadlessLcmUI = dp._lcm_init(project)
    p = FLExProject()
    p.OpenProject(projectName=project, writeEnabled=False, undoable=False, ui=HeadlessLcmUI())
    cache = p.project
    if detach:
        from SIL.LCModel import IUndoStackManager
        from SIL.LCModel.DomainServices import ProjectLockingService
        dp._service(cache, IUndoStackManager).StopSaveTimer()
        ProjectLockingService.UnlockCurrentProject(cache)
    print("READY", flush=True)
    wd = Path(work)
    while not (wd / "stop").exists():
        req = wd / "reflect"
        if req.exists():
            try:
                req.unlink()
            except OSError:
                pass
            print("REFLECT " + json.dumps(_reflect(cache)), flush=True)
        time.sleep(0.1)
    p.CloseProject()
    print("EXIT", flush=True)


class _Child:
    def __init__(self, project: str, label: str, detach: bool):
        self.work = Path(tempfile.mkdtemp(prefix=f"clr-{label}-"))
        self.log = self.work / "out.log"
        self.fh = open(self.log, "w", encoding="utf-8")
        cmd = [sys.executable, str(HERE), "--child", project, str(self.work),
               "1" if detach else "0"]
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        self.p = subprocess.Popen(cmd, stdout=self.fh, stderr=subprocess.STDOUT, env=env)
        self.pid = None

    def text(self) -> str:
        return self.log.read_text(encoding="utf-8", errors="replace")

    def wait_for(self, token: str, timeout: float = 240, nth: int = 1) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if sum(1 for ln in self.text().splitlines() if ln.startswith(token)) >= nth:
                return True
            if self.p.poll() is not None:
                return False
            time.sleep(0.2)
        return False

    def real_pid(self) -> int:
        for ln in self.text().splitlines():
            if "pid=" in ln:
                return int(ln.split("pid=")[1].split()[0])
        raise AssertionError("child did not print its pid:\n" + self.text()[-1500:])

    def reflect(self) -> dict:
        n = sum(1 for ln in self.text().splitlines() if ln.startswith("REFLECT "))
        (self.work / "reflect").write_text("1")
        assert self.wait_for("REFLECT ", 60, n + 1), self.text()[-1500:]
        last = [ln for ln in self.text().splitlines() if ln.startswith("REFLECT ")][-1]
        return json.loads(last[len("REFLECT "):])

    def stop(self) -> None:
        (self.work / "stop").write_text("1")
        try:
            self.p.wait(timeout=120)
        except subprocess.TimeoutExpired:
            pass

    def cleanup(self) -> None:
        if self.p.poll() is None:  # only a process this test started
            self.p.kill()
        self.fh.close()


def _decoded(section: str):
    from flextoolsmcp.server.commit_log_reader import read_commit_log_metadata
    return read_commit_log_metadata(section)


def _as_sorted(peers) -> list:
    return sorted(((p["guid"], p["pid"], p["generation"]) for p in peers))


def _assert_equal(reflected: dict, section: str) -> None:
    got = _decoded(section)
    assert got is not None, "reader gave None for a live section"
    assert got.master == reflected["master"]
    assert got.current_generation == reflected["current_generation"]
    assert got.file_generation == reflected["file_generation"]
    assert got.log_offset == reflected["log_offset"]
    assert got.log_length == reflected["log_length"]
    assert got.padding == reflected["padding"]
    assert sorted((p.guid, p.pid, p.generation) for p in got.peers) == _as_sorted(
        reflected["peers"])


@pytest.fixture()
def probe():
    try:
        import detach_probe as dp
        from make_disposable import projects_dir
        if not (projects_dir() / dp.SOURCE / f"{dp.SOURCE}.fwdata").is_file():
            _need_live(f"project {dp.SOURCE!r} not found")
    except (ImportError, FileNotFoundError) as exc:
        _need_live(f"live support unavailable: {exc}")
    return dp


@pytest.mark.live_phase("project_queue", "read")
def test_decoded_metadata_equals_lcm_reflection_attached_detached_and_after_close(probe):
    dp = probe
    from flextoolsmcp.server.project_queue import commit_log_section_name
    kids = []
    with dp.Scenario(True, "CLR") as s:
        section = commit_log_section_name(s.name)
        try:
            r1 = _Child(s.name, "R1", detach=False)
            kids.append(r1)
            assert r1.wait_for("READY"), r1.text()[-1500:]
            r2 = _Child(s.name, "R2", detach=True)
            kids.append(r2)
            assert r2.wait_for("READY"), r2.text()[-1500:]
            pid1, pid2 = r1.real_pid(), r2.real_pid()

            for who in (r1, r2):  # the attached reader and the detached one
                ref = who.reflect()
                assert {p["pid"] for p in ref["peers"]} == {pid1, pid2}, ref
                _assert_equal(ref, section)
            got = _decoded(section)
            print("LIVE both attached:", got)

            # A third process edits and closes: the generations move off zero.
            s.run_writer()
            time.sleep(1.0)
            for who in (r1, r2):
                ref = who.reflect()
                assert ref["current_generation"] > 0, ref
                _assert_equal(ref, section)
            print("LIVE after an edit:", _decoded(section))

            r1.stop()
            assert r1.p.poll() is not None
            time.sleep(1.0)
            ref = r2.reflect()
            assert {p["pid"] for p in ref["peers"]} == {pid2}, ref
            _assert_equal(ref, section)
            print("LIVE after R1 closed:", _decoded(section))
        finally:
            for k in kids:
                k.stop()
            for k in kids:
                k.cleanup()
            dp.cleanup_all()


if __name__ == "__main__" and len(sys.argv) >= 5 and sys.argv[1] == "--child":
    _child(sys.argv[2], sys.argv[3], sys.argv[4] == "1")
