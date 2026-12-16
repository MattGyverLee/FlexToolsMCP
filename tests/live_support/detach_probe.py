#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cycle 2 live probe (project-access-queue, T008): #500 and "detach".

Two questions, answered against real LCM in separate real processes:

  (1) #500: can killing a read-only process that is the shared-project Master
      lose edits another process already saved?
  (2) detach: can a read-only process, right after OpenProject, call
      IUndoStackManager.StopSaveTimer() then ProjectLockingService.
      UnlockCurrentProject(cache), and keep reading from memory, in both
      sharing modes?

Everything runs on disposable `CP4-Scratch-DP-*` copies of "Sena 3" (made with
make_disposable, deleted at the end). Never Target, Sena 3 in place, or
Claude-Swahili. Not collected by pytest (no test_ names, not test_*.py).

    FLEXLIBS_REQUIRE_LIVE=1 python tests/live_support/detach_probe.py            # all
    FLEXLIBS_REQUIRE_LIVE=1 python tests/live_support/detach_probe.py A1 B3 D    # some
    python tests/live_support/detach_probe.py --list

Roles (spawned by the orchestrator; each prints "T=<epoch> message" lines):
  reader   read-only open like the parse worker, optional --detach, then idles
           or runs a busy read loop until a stop file appears
  writer   writable open, one marked edit, close (or --hold to stay open)
  opener   read-only open, report whether the marker is readable, close
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parents[2]
# DP_SRC picks the source tree under test (default: this repo's src). Cycle 4 runs it
# against C:\tmp\paq-500-main\src; every child and helper inherits it.
SRC = Path(os.environ.get("DP_SRC") or os.environ.get("PYTHONPATH", "").split(os.pathsep)[0] or REPO / "src").resolve()
os.environ["DP_SRC"] = str(SRC)
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC / "flextoolsmcp"))  # the legacy bare `server.*` imports
sys.path.insert(0, str(HERE.parent))

from make_disposable import (  # noqa: E402
    delete_disposable,
    make_disposable,
    projects_dir,
    require_disposable,
)

SOURCE = "Sena 3"
PREFIX = "CP4-Scratch-DP-"


def log(msg: str) -> None:
    print(f"T={time.time():.3f} {msg}", flush=True)


# =========================================================================
# Child roles (run inside their own process)
# =========================================================================

def _lcm_init(project_name: str):
    require_disposable(project_name)
    from flexicon import FLExInitialize, FLExProject, HeadlessLcmUI
    log(f"pid={os.getpid()}")
    import flextoolsmcp as _fm
    log(f"SRC {_fm.__file__}")
    FLExInitialize()
    return FLExProject, HeadlessLcmUI


def _service(cache, iface):
    import clr
    return cache.ServiceLocator.GetService(clr.GetClrType(iface))


def _storer_state(cache) -> dict:
    """Backend type, own peer id, Master and generations, by reflection."""
    out: dict = {}
    try:
        import System
        # IDataStorer is internal: look it up by name, not by import.
        itype = cache.GetType().Assembly.GetType("SIL.LCModel.Infrastructure.IDataStorer")
        ds = cache.ServiceLocator.GetService(itype)
        t = ds.GetType()
        out["storer"] = t.Name
        BF = System.Reflection.BindingFlags
        flags = BF.NonPublic | BF.Instance | BF.Public | BF.Static
        f_peer = t.GetField("m_peerID", flags)
        f_meta = t.GetField("m_commitLogMetadata", flags)
        if f_peer is None or f_meta is None:
            return out
        peer = f_peer.GetValue(ds)
        out["peer"] = str(peer)[:8]
        mm = f_meta.GetValue(ds)
        if mm is None:
            return out
        stream = mm.CreateViewStream()
        try:
            gm = t.GetMethod("GetMetadata", flags)
            md = gm.Invoke(None, [stream])
            mt = md.GetType()
            master = mt.GetField("Master").GetValue(md)
            out["master"] = str(master)[:8]
            out["i_am_master"] = str(master) == str(peer)
            for prop in ("CurrentGeneration", "FileGeneration"):
                out[prop] = int(mt.GetField(prop).GetValue(md))
            peers = mt.GetField("Peers").GetValue(md)
            out["peer_count"] = int(peers.Count)
            ints = {}
            for fld in mt.GetFields():
                if str(fld.FieldType.Name) in ("Int32", "Int64", "UInt32", "UInt64"):
                    ints[str(fld.Name)] = int(fld.GetValue(md))
            out["ints"] = ints
        finally:
            stream.Dispose()
    except Exception as exc:  # noqa: BLE001
        out["state_error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
    return out


def _state_line(cache, fwdata: Path, tag: str) -> None:
    st = _storer_state(cache)
    st["lock_file"] = Path(str(fwdata) + ".lock").exists()
    try:
        st["fwdata_mtime"] = round(fwdata.stat().st_mtime, 2)
    except OSError:
        pass
    log(f"STATE {tag} {json.dumps(st)}")


def _marker_in_memory(cache, guid: str, marker: str) -> dict:
    import System
    from SIL.LCModel import ICmObjectRepository
    from SIL.LCModel import ILexEntry
    obj = ILexEntry(_service(cache, ICmObjectRepository).GetObject(System.Guid(guid)))
    ws = cache.DefaultAnalWs
    text = obj.Bibliography.get_String(ws).Text
    return {"in_memory": text == marker, "text": text}


def _entry_count(cache) -> int:
    from SIL.LCModel import ILexEntryRepository
    return int(_service(cache, ILexEntryRepository).Count)


def child_reader(a) -> None:
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    fw = projects_dir() / a.project / f"{a.project}.fwdata"
    p = FLExProject()
    t = time.time()
    log("OPEN begin")
    p.OpenProject(projectName=a.open_as or a.project, writeEnabled=False, undoable=False,
                  ui=HeadlessLcmUI())
    log(f"OPEN done dt={time.time() - t:.2f}")
    cache = p.project
    _state_line(cache, fw, "after_open")
    if a.detach:
        from SIL.LCModel import IUndoStackManager
        from SIL.LCModel.DomainServices import ProjectLockingService
        usm = _service(cache, IUndoStackManager)
        t = time.time()
        usm.StopSaveTimer()
        log(f"DETACH stop_save_timer dt={time.time() - t:.3f}")
        t = time.time()
        try:
            ProjectLockingService.UnlockCurrentProject(cache)
            log(f"DETACH unlock dt={time.time() - t:.3f}")
        except Exception as exc:  # noqa: BLE001
            log(f"DETACH unlock FAILED {type(exc).__name__}: {str(exc)[:200]}")
        _state_line(cache, fw, "after_detach")
    work = Path(a.work)
    if a.real_detach:
        from flextoolsmcp.server.parse import lcm_storer
        from flextoolsmcp.server.parse import project_change as pc
        from flextoolsmcp.server.parse import worker_real_backend as wrb
        kind = lcm_storer.storer_type_name(cache)
        log(f"REAL storer_type={kind}")
        log(f"REAL detach_outcome={wrb.detach_from_shared_project(cache, log)}")
        _state_line(cache, fw, "after_real_detach")
        chg_stamp = pc.stat_fwdata(a.open_as or a.project)
    log("READY")
    last_state = time.time()
    last_chg = 0.0
    busy_n = 0
    parse_words = None
    while not (work / a.stop_name).exists():
        if (work / "state").exists():
            try:
                (work / "state").unlink()
            except OSError:
                pass
            _state_line(cache, fw, "on_demand")
        if (work / "timing").exists() and a.real_detach:
            (work / "timing").unlink()
            ts = []
            for _ in range(400):
                t0 = time.perf_counter()
                lcm_storer.read_commit_state(cache)
                ts.append((time.perf_counter() - t0) * 1000)
            ts.sort()
            log(f"TIMING n=400 median_ms={ts[200]:.3f} p95_ms={ts[380]:.3f} max_ms={ts[-1]:.3f} min_ms={ts[0]:.3f}")
        if a.real_detach and time.time() - last_chg >= 0.2:
            last_chg = time.time()
            st = lcm_storer.read_commit_state(cache)
            val = pc.project_changed_since_open(cache, kind, a.open_as or a.project, chg_stamp)
            log(f"CHG val={val} state={st!r}")
        pf = work / a.probe_name
        if pf.exists():
            guid, marker = pf.read_text().split(",")
            try:
                pf.unlink()
            except OSError:
                pass
            try:
                info = _marker_in_memory(cache, guid, marker)
                info["entries"] = _entry_count(cache)
                log(f"PROBE {json.dumps(info)}")
            except Exception as exc:  # noqa: BLE001
                log(f"PROBE FAILED {type(exc).__name__}: {str(exc)[:200]}")
            if a.parse:
                _parse_probe(p)
        if a.mode == "parse":
            # A real parse loop through the parser facade (grammar load, then
            # one wordform after another), the work a parse worker does.
            if parse_words is None:
                parse_words = []
                for w in p.Wordforms.GetAll():
                    f = p.Wordforms.GetForm(w)
                    if f:
                        parse_words.append(f)
                    if len(parse_words) >= 400:
                        break
            try:
                p.Parser.ParseWord(parse_words[busy_n % len(parse_words)])
            except Exception as exc:  # noqa: BLE001
                log(f"PARSELOOP FAILED {type(exc).__name__}: {str(exc)[:160]}")
                time.sleep(1)
            busy_n += 1
            if time.time() - last_state > 5:
                log(f"PARSELOOP words={busy_n}")
                last_state = time.time()
        elif a.mode == "busy":
            # Long read loop over every entry (a parse is impractical here; the
            # real-parse case is A6). Keeps the LCM data structures hot.
            from SIL.LCModel import ILexEntryRepository
            n = 0
            for e in _service(cache, ILexEntryRepository).AllInstances():
                n += len(e.HeadWord.Text or "")
            busy_n += 1
            if time.time() - last_state > 5:
                log(f"BUSY loops={busy_n}")
                last_state = time.time()
        else:
            time.sleep(0.2)
    t = time.time()
    log("CLOSE begin")
    try:
        p.CloseProject()
    except Exception as exc:  # noqa: BLE001
        log(f"CLOSE FAILED {type(exc).__name__}: {str(exc)[:200]}")
    log(f"CLOSE done dt={time.time() - t:.2f}")
    try:
        from flexicon import FLExCleanup
        FLExCleanup()
    except Exception:  # noqa: BLE001
        pass
    log("EXIT")


def _parse_probe(p) -> None:
    """Parse one existing wordform through flexicon's parser facade."""
    try:
        wf = None
        for w in p.Wordforms.GetAll():
            wf = p.Wordforms.GetForm(w)
            if wf:
                break
        t = time.time()
        res = p.Parser.ParseWord(wf)
        log(f"PARSE ok word={wf!r} result={'None' if res is None else type(res).__name__} "
            f"dt={time.time() - t:.2f}")
    except Exception as exc:  # noqa: BLE001
        log(f"PARSE FAILED {type(exc).__name__}: {str(exc)[:200]}")


def child_writer(a) -> None:
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    fw = projects_dir() / a.project / f"{a.project}.fwdata"
    p = FLExProject()
    t = time.time()
    log("OPEN begin")
    try:
        p.OpenProject(projectName=a.open_as or a.project, writeEnabled=True, ui=HeadlessLcmUI())
    except Exception as exc:  # noqa: BLE001
        log(f"OPEN FAILED {type(exc).__name__}: {str(exc)[:200]}")
        return
    log(f"OPEN done dt={time.time() - t:.2f}")
    cache = p.project
    _state_line(cache, fw, "writer_open")
    work = Path(a.work)
    if a.hold:
        log("READY")
        while not (work / a.go_name).exists():
            time.sleep(0.2)
    from SIL.LCModel import ILexEntryRepository
    from SIL.LCModel.Infrastructure import NonUndoableUnitOfWorkHelper
    import System
    # The held peer P edits the SECOND entry's Comment so that its edit never
    # conflicts with W's (first entry, Bibliography): a same-object clash would
    # be a plain concurrent-edit conflict, not what these tests measure.
    entries = iter(_service(cache, ILexEntryRepository).AllInstances())
    entry = next(entries)
    if a.field == "comment":
        entry = next(entries)
    guid = str(entry.Guid)

    def body():
        from SIL.LCModel.Core.Text import TsStringUtils
        ws = cache.DefaultAnalWs
        field = entry.Comment if a.field == "comment" else entry.Bibliography
        field.set_String(ws, TsStringUtils.MakeString(a.marker, ws))

    t = time.time()
    try:
        NonUndoableUnitOfWorkHelper.Do(cache.ActionHandlerAccessor, System.Action(body))
        log(f"EDIT done guid={guid} marker={a.marker} dt={time.time() - t:.2f}")
    except Exception as exc:  # noqa: BLE001
        log(f"EDIT FAILED {type(exc).__name__}: {str(exc)[:300]}")
    _state_line(cache, fw, "writer_after_edit")
    if a.hold:
        log("HELD")
        while not (work / a.stop_name).exists():
            time.sleep(0.2)
    t = time.time()
    log("CLOSE begin")
    try:
        p.CloseProject()
        log(f"CLOSE done dt={time.time() - t:.2f}")
    except Exception as exc:  # noqa: BLE001
        log(f"CLOSE FAILED {type(exc).__name__}: {str(exc)[:200]}")
    try:
        from flexicon import FLExCleanup
        FLExCleanup()
    except Exception:  # noqa: BLE001
        pass
    log("EXIT")


def child_ws(a) -> None:
    """Writing-system role: --ws-op create | setsize | read, on --ws-tag."""
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    p = FLExProject()
    write = a.ws_op in ("create", "setsize")
    kwargs = {} if write else {"undoable": False}
    try:
        p.OpenProject(projectName=a.open_as or a.project, writeEnabled=write,
                      ui=HeadlessLcmUI(), **kwargs)
    except Exception as exc:  # noqa: BLE001
        log(f"OPEN FAILED {type(exc).__name__}: {str(exc)[:250]}")
        return
    log("OPEN done")
    try:
        if a.ws_op == "create":
            p.WritingSystems.Ensure(a.ws_tag, "CP4 test ws " + a.ws_tag[-6:], is_vernacular=True)
            p.project.ServiceLocator.WritingSystemManager.Save()
            log("WS created+saved")
        elif a.ws_op == "setsize":
            p.WritingSystems.SetFontSize(a.ws_tag, float(a.ws_size))
            p.project.ServiceLocator.WritingSystemManager.Save()
            log(f"WS size set+saved {a.ws_size}")
            if a.hold:
                log("HELD")
                work = Path(a.work)
                while not (work / a.stop_name).exists():
                    time.sleep(0.2)
        else:
            log(f"WS size read {p.WritingSystems.GetFontSize(a.ws_tag)}")
    except Exception as exc:  # noqa: BLE001
        log(f"WS op FAILED {type(exc).__name__}: {str(exc)[:300]}")
    t = time.time()
    try:
        p.CloseProject()
        log(f"CLOSE done dt={time.time() - t:.2f}")
    except Exception as exc:  # noqa: BLE001
        log(f"CLOSE FAILED {type(exc).__name__}: {str(exc)[:200]}")
    try:
        from flexicon import FLExCleanup
        FLExCleanup()
    except Exception:  # noqa: BLE001
        pass
    log("EXIT")


def child_opener(a) -> None:
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    p = FLExProject()
    t = time.time()
    try:
        p.OpenProject(projectName=a.open_as or a.project, writeEnabled=False, undoable=False,
                      ui=HeadlessLcmUI())
    except Exception as exc:  # noqa: BLE001
        log(f"OPEN FAILED {type(exc).__name__}: {str(exc)[:250]}")
        return
    log(f"OPEN done dt={time.time() - t:.2f}")
    if a.guid:
        try:
            log(f"PROBE {json.dumps(_marker_in_memory(p.project, a.guid, a.marker))}")
        except Exception as exc:  # noqa: BLE001
            log(f"PROBE FAILED {type(exc).__name__}: {str(exc)[:200]}")
    p.CloseProject()
    log("CLOSE done")
    log("EXIT")


# =========================================================================
# Orchestrator
# =========================================================================

WORK = Path(tempfile.mkdtemp(prefix="detach_probe_"))
ENV = dict(os.environ)
ENV["PYTHONPATH"] = str(SRC) + os.pathsep + str(HERE.parent)
ENV["DP_SRC"] = str(SRC)
ENV["FLEXLIBS_REQUIRE_LIVE"] = "1"
ENV["FLEXTOOLSMCP_QUEUE_DIR"] = str(WORK / "queue")
ENV["PYTHONIOENCODING"] = "utf-8"
ENV["PYTHONUNBUFFERED"] = "1"
os.makedirs(ENV["FLEXTOOLSMCP_QUEUE_DIR"], exist_ok=True)

SPAWNED: list = []
RESULTS: list = []
TIMINGS: dict = {}


def pid_alive(pid: int) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                         capture_output=True, text=True).stdout
    return str(pid) in out


class Proc:
    def __init__(self, role: str, project: str, label: str, extra: list | None = None):
        self.label = label
        self.log_path = WORK / f"{label}-{uuid.uuid4().hex[:6]}.log"
        self.work = WORK / f"{label}-{uuid.uuid4().hex[:6]}"
        self.work.mkdir(exist_ok=True)
        cmd = [sys.executable, str(HERE), "--child", role, "--project", project,
               "--work", str(self.work)] + (extra or [])
        self.fh = open(self.log_path, "w", encoding="utf-8")
        self.p = subprocess.Popen(cmd, stdout=self.fh, stderr=subprocess.STDOUT, env=ENV)
        self.t_spawn = time.time()
        SPAWNED.append(self)

    def text(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def lines(self, token: str) -> list:
        return [ln for ln in self.text().splitlines() if token in ln]

    def wait_for(self, token: str, timeout: float = 240) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if self.lines(token):
                return True
            if self.p.poll() is not None:
                return bool(self.lines(token))
            time.sleep(0.2)
        return False

    def real_pid(self) -> int | None:
        for ln in self.lines("pid="):
            return int(ln.split("pid=")[1].split()[0])
        return None

    def epoch(self, token: str) -> float | None:
        ls = self.lines(token)
        return float(ls[0].split()[0][2:]) if ls else None

    def dt(self, token: str) -> float | None:
        for ln in self.lines(token):
            if " dt=" in ln:
                return float(ln.split(" dt=")[1].split()[0])
        return None

    def signal(self, name: str, content: str = "1") -> None:
        (self.work / name).write_text(content)

    def wait_exit(self, timeout: float = 120) -> bool:
        try:
            self.p.wait(timeout=timeout)
            return True
        except subprocess.TimeoutExpired:
            return False

    def kill(self) -> dict:
        """Hard-kill the real worker pid and the whole launcher tree; verify."""
        rp, lp = self.real_pid(), self.p.pid
        t = time.time()
        if rp:
            try:
                os.kill(rp, 9)  # TerminateProcess on the real worker, immediately
            except OSError:
                pass
        res_t = time.time() - t
        for pid in [x for x in (rp, lp) if x]:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                           capture_output=True, text=True)
        for _ in range(50):
            if not any(pid_alive(x) for x in (rp, lp) if x):
                break
            time.sleep(0.2)
        gone = not any(pid_alive(x) for x in (rp, lp) if x)
        return {"real_pid": rp, "launcher_pid": lp, "gone": gone,
                "terminate_ms": round(res_t * 1000),
                "tree_gone_ms": round((time.time() - t) * 1000)}

    def cleanup(self) -> None:
        if self.p.poll() is None:
            self.kill()
        self.fh.close()


def cleanup_all() -> None:
    for pr in SPAWNED:
        try:
            pr.cleanup()
        except Exception:  # noqa: BLE001
            pass


def project_files(name: str) -> dict:
    base = projects_dir() / name
    return {"fwdata": base / f"{name}.fwdata", "lock": base / f"{name}.fwdata.lock"}


def fwdata_sig(name: str) -> dict:
    f = project_files(name)["fwdata"]
    return {"sha": hashlib.sha1(f.read_bytes()).hexdigest()[:12],
            "mtime": round(f.stat().st_mtime, 2)}


def has_marker(name: str, marker: str) -> bool:
    return marker.encode() in project_files(name)["fwdata"].read_bytes()


def wait_marker_in_fwdata(name: str, marker: str, timeout: float, poll: float = 0.25):
    """Seconds until `marker` is in .fwdata (re-read only when mtime changes)."""
    f = project_files(name)["fwdata"]
    t0, last = time.time(), None
    while time.time() - t0 < timeout:
        m = f.stat().st_mtime
        if m != last:
            last = m
            if marker.encode() in f.read_bytes():
                return time.time() - t0
        time.sleep(poll)
    return None


def settings_sig(name: str) -> dict:
    """Hashes of the WritingSystemStore and SharedSettings trees."""
    out = {}
    base = projects_dir() / name
    for sub in ("WritingSystemStore", "SharedSettings"):
        for fp in sorted((base / sub).rglob("*")) if (base / sub).exists() else []:
            if fp.is_file():
                out[f"{sub}/{fp.relative_to(base / sub)}"] = (
                    hashlib.sha1(fp.read_bytes()).hexdigest()[:10], round(fp.stat().st_mtime, 1))
    return out


def new_copy(shared: bool, tag: str) -> str:
    sena_lock = projects_dir() / SOURCE / f"{SOURCE}.fwdata.lock"
    if sena_lock.exists():
        raise RuntimeError(f"{SOURCE} is held by another process ({sena_lock}); not copying.")
    name = f"{PREFIX}{tag}-{uuid.uuid4().hex[:5]}"
    cp = make_disposable(SOURCE, name=name)
    if shared:
        from shared_mode import make_shared
        make_shared(cp.name)
    return cp.name


def drop_copy(name: str) -> None:
    for _ in range(10):
        try:
            delete_disposable(name)
            return
        except Exception:  # noqa: BLE001
            time.sleep(1)


class Scenario:
    """A fresh copy plus helpers; torn down (processes killed, copy deleted)."""

    def __init__(self, shared: bool, tag: str):
        self.shared = shared
        self.name = new_copy(shared, tag)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        cleanup_all()
        SPAWNED.clear()
        drop_copy(self.name)

    def reader(self, label="R", detach=False, mode="idle", parse=False, open_as=None,
               real_detach=False):
        extra = ["--mode", mode]
        if real_detach:
            extra.append("--real-detach")
        if open_as:
            extra += ["--open-as", open_as]
        if detach:
            extra.append("--detach")
        if parse:
            extra.append("--parse")
        r = Proc("reader", self.name, label, extra)
        if not r.wait_for("READY"):
            raise RuntimeError(f"{label} never ready:\n{r.text()[-1500:]}")
        return r

    def writer(self, label="W", hold=False, marker=None, open_as=None):
        marker = marker or f"CP4MARK-{uuid.uuid4().hex[:10]}"
        # P (the held peer) edits a DIFFERENT field so its edit cannot mask W's.
        extra = ["--marker", marker, "--field", "comment" if hold else "bib"] + (
            ["--hold"] if hold else []) + (["--open-as", open_as] if open_as else [])
        w = Proc("writer", self.name, label, extra)
        w.marker = marker
        return w

    def opener(self, label="O", guid=None, marker=None):
        extra = (["--guid", guid, "--marker", marker] if guid else [])
        o = Proc("opener", self.name, label, extra)
        o.wait_exit(180)
        return o

    def run_writer(self, label="W", strict=True):
        """Writer opens, edits, closes. Returns (proc, guid, ok, exit_epoch).

        strict: a writer that did not edit and close is a SETUP failure and
        raises with its log, so it can never be read as a result.
        """
        w = self.writer(label)
        ok = w.wait_exit(240)
        w.t_end = time.time()  # the process has really ended (not just logged EXIT)
        edit = w.lines("EDIT done")
        guid = edit[0].split("guid=")[1].split()[0] if edit else None
        closed = bool(w.lines("CLOSE done"))
        if strict and not (edit and closed and ok):
            raise RuntimeError("setup: writer failed:\n" + w.text()[-1500:])
        return w, guid, bool(edit) and closed and ok, w.t_end

    def fresh_has_marker(self, guid, marker):
        o = self.opener("OF", guid, marker)
        ls = o.lines("PROBE {")
        if not ls:
            return None, o.text()[-400:]
        return json.loads(ls[0].split("PROBE ", 1)[1]).get("in_memory"), None


def add(test: str, expected: str, observed: str, ok, repeats: str, **extra) -> None:
    RESULTS.append(dict(test=test, expected=expected, observed=observed, ok=ok,
                        repeats=repeats, **extra))
    print(f"[{'PASS' if ok else 'FAIL' if ok is False else 'INFO'}] {test}: {observed[:1500]}",
          flush=True)


def note_timing(kind: str, v) -> None:
    if v is not None:
        TIMINGS.setdefault(kind, []).append(v)


def collect_timings(*procs) -> None:
    for pr in procs:
        note_timing("open_s", pr.dt("OPEN done"))
        note_timing("detach_stop_timer_s", pr.dt("DETACH stop_save_timer"))
        note_timing("detach_unlock_s", pr.dt("DETACH unlock"))
        note_timing("close_s", pr.dt("CLOSE done"))


# ---- tests ---------------------------------------------------------------

REPEATS = int(os.environ.get("DP_REPEATS", "3"))


def t_sanity() -> None:
    """Backend type per copy and the Sena 3 sharing flag, before anything else."""
    from flextoolsmcp.server.project_access import is_project_sharing_enabled
    flag = is_project_sharing_enabled(SOURCE)
    for shared in (False, True):
        with Scenario(shared, "san") as s:
            r = s.reader("R")
            sts = r.lines("STATE after_open")
            r.signal("stop")
            r.wait_exit(120)
            collect_timings(r)
            add("setup", f"{'Shared' if shared else 'plain'} XML backend",
                f"Sena3.projectSharing={flag}; "
                f"{sts[0].split('STATE ', 1)[1] if sts else r.text()[-300:]}",
                None, "1")


def a_core(kill_after, mode="idle", third=False, tag="A", pre_idle=0.0):
    """R (sharing ON, no detach) opens first; W edits and exits; kill R."""
    with Scenario(True, tag) as s:
        p3 = None
        r = s.reader("R", detach=False, mode=mode)
        if third:
            p3 = s.writer("P", hold=True)
            if not p3.wait_for("READY"):
                raise RuntimeError("P never ready " + p3.text()[-500:])
        time.sleep(pre_idle)  # R's age decides where W's commit falls in the save cycle
        w, guid, ok, t_exit = s.run_writer("W")
        marker = w.marker
        res = {"w_ok": ok, "pre_idle_s": pre_idle, "marker_at_w_exit": has_marker(s.name, marker)}
        t_w_exit = t_exit or time.time()
        r.signal("probe", f"{guid},{marker}")
        if kill_after is None:
            t0 = time.time()
            got = wait_marker_in_fwdata(s.name, marker, 75)
            res["appears_s_after_w_exit"] = (None if got is None
                                             else round(got + (t0 - t_w_exit), 1))
            r.signal("stop")
            r.wait_exit(120)
            collect_timings(r, w)
            res["marker_in_fwdata_final"] = has_marker(s.name, marker)
            res["r_state_lines"] = [x.split("STATE ", 1)[1] for x in r.lines("STATE")]
            return res
        wait = kill_after - (time.time() - t_w_exit)
        if wait > 0:
            time.sleep(wait)
        res["marker_before_kill"] = has_marker(s.name, marker)
        res["kill_started_s_after_w_exit"] = round(time.time() - t_w_exit, 1)
        res["kill"] = r.kill()
        collect_timings(w)
        if p3 is not None:
            p3.signal("go")
            p3.wait_for("EDIT", 60)
            res["p_edit"] = (p3.lines("EDIT")[0].split("EDIT ", 1)[1][:200]
                             if p3.lines("EDIT") else None)
            p3.signal("stop")
            p3.wait_exit(120)
            res["p_marker_in_fwdata"] = has_marker(s.name, p3.marker)
            res["p_close_ok"] = bool(p3.lines("CLOSE done"))
            res["p_close_fail"] = [x[-200:] for x in p3.lines("CLOSE FAILED")]
        res["marker_in_fwdata_final"] = has_marker(s.name, marker)
        inmem, err = s.fresh_has_marker(guid, marker)
        res["fresh_open_has_marker"] = inmem
        if err:
            res["fresh_open_err"] = err
        return res


def a1_core(pre: float):
    """R idle (ON, no detach). Two writers in a row; when does each marker land?"""
    with Scenario(True, "A1") as s:
        r = s.reader("R", detach=False)
        time.sleep(pre)  # R's age decides where W's commit falls in the save cycle
        res = {"pre_idle_s": pre}
        marks = []
        for k in (1, 2):
            w, guid, ok, t_end = s.run_writer(f"W{k}")
            t_edit = w.epoch("EDIT done")
            at_end = has_marker(s.name, w.marker)
            t0 = time.time()
            got = wait_marker_in_fwdata(s.name, w.marker, 45)
            t_land = None if got is None else t0 + got
            marks.append({"k": k, "marker_at_w_process_end": at_end,
                          "lands_s_after_commit": None if t_land is None else round(t_land - t_edit, 1),
                          "t_land": t_land})
        res["markers"] = marks
        if all(m["t_land"] for m in marks):
            res["gap_between_saves_s"] = round(marks[1]["t_land"] - marks[0]["t_land"], 1)
        for m in marks:
            m.pop("t_land")
        r.signal("stop")
        r.wait_exit(120)
        collect_timings(r)
        return res


def run_a1():
    out = [a1_core(pre) for pre in (0.0, 3.0, 6.0)]
    add("A1 control, ON, no detach, R idle: when does W's marker reach .fwdata?",
        "not necessarily at W exit; lands via R's idle-save",
        json.dumps(out, default=str),
        all(m["lands_s_after_commit"] is not None for o in out for m in o["markers"]),
        "3")


def _killtest(name, expect, kill_after, mode="idle", third=False, pre=(0.0, 4.0, 7.0)):
    out = [a_core(kill_after, mode=mode, third=third, tag=name[:2], pre_idle=pre[i % len(pre)])
           for i in range(REPEATS)]
    survived = [bool(o["marker_in_fwdata_final"] and o.get("fresh_open_has_marker")) for o in out]
    add(name, expect, json.dumps(out, default=str),
        all(survived) if all(o["w_ok"] for o in out) else None, str(REPEATS))


def run_a2():
    _killtest("A2 kill R 0.3s after W exit (idle)", "marker survives (else #500 reproduces)", 0.3)
    _killtest("A2b as A2, R idle 6-8 s before W starts", "marker survives (else #500 reproduces)",
              0.3, pre=(6.0, 7.0, 8.0))


def run_a3():
    _killtest("A3 kill R >20s after W exit (idle)", "marker survives", 22)


def run_a4():
    _killtest("A4a kill R 0.3s after W exit (real parse loop)", "marker survives", 0.3, mode="parse")
    _killtest("A4b kill R >20s after W exit (real parse loop)", "marker survives", 22, mode="parse")


def run_a5():
    _killtest("A5 as A2 (kill 0.3 s) with third process P attached", "marker survives; P saves normally",
              0.3, third=True)


def run_a6():
    """Real worker: HC made the active parser on the copy so parses really run."""
    import asyncio
    import logging
    from lcm_writer import run_lcm
    from flextoolsmcp.server.parse.worker_client import ParseWorkerClient
    out = []
    for i in range(REPEATS):
        pre = (0.0, 4.0, 7.0)[i % 3]  # worker age decides where W's commit falls
        with Scenario(True, "A6") as s:
            seed = run_lcm(s.name, (
                "lp.MorphologicalDataOA.ActiveParser = 'HC'\n"
                "out['seeded'] = 1"), write=True)
            check = run_lcm(s.name, "out['ap'] = str(lp.MorphologicalDataOA.ActiveParser)")
            if check.get("ap") != "HC":
                raise RuntimeError(f"setup: could not make HC the active parser: {seed} {check}")

            async def go(pre=pre, s=s):
                warns: list = []
                stderr: list = []
                t00 = time.time()

                class _H(logging.Handler):
                    def emit(self, rec):
                        warns.append(rec.getMessage()[:90])
                logging.getLogger("flextoolsmcp.server.parse.worker_client").addHandler(_H())
                c = ParseWorkerClient(
                    s.name, stderr_sink=lambda ln: stderr.append(f"+{time.time() - t00:.1f}s {ln[:110]}"))
                await c.start()
                res = {"worker_pid": c.worker_pid, "pre_idle_s": pre}
                launcher = c.pid
                # First request on its own: proves a parse really returns a result.
                first = await c.parse_word(request_id="p0", run_id="run1", wordform="kubvuna")
                res["first_parse_type"] = first.get("type") if isinstance(first, dict) else str(type(first))
                tasks = [asyncio.create_task(c.parse_word(
                    request_id=f"p{k}", run_id="run1", wordform=f"kubvuna{k}x" * 3))
                    for k in range(1, 31)]
                await asyncio.sleep(1.0 + pre)
                loop = asyncio.get_running_loop()
                w, guid, ok, t_exit = await loop.run_in_executor(None, s.run_writer, "W")
                res.update(w_ok=ok, marker_at_w_exit=has_marker(s.name, w.marker),
                           lock_after_w=project_files(s.name)["lock"].exists(),
                           parses_done_at_aclose=sum(t.done() for t in tasks))
                t0 = time.time()
                await c.aclose()
                res["aclose_s"] = round(time.time() - t0, 2)
                res["kill_fired"] = any("did not exit" in w for w in warns)
                res["exit_code"] = c.exit_code
                res["worker_gone"] = (not pid_alive(c.worker_pid)) if c.worker_pid else None
                res["launcher_gone"] = (not pid_alive(launcher)) if launcher else None
                res["lock_after_aclose"] = project_files(s.name)["lock"].exists()
                res["worker_stderr_tail"] = stderr[-4:]
                for t in tasks:
                    if not t.done():
                        t.cancel()
                await asyncio.sleep(0.5)
                res["marker_in_fwdata"] = has_marker(s.name, w.marker)
                inmem, err = await loop.run_in_executor(None, s.fresh_has_marker, guid, w.marker)
                res["fresh_open_has_marker"] = inmem
                return res
            out.append(asyncio.run(go()))
    add("A6 real ParseWorkerClient (HC active) parsing, W edits, aclose()",
        "edit survives; close vs 5 s kill noted", json.dumps(out, default=str),
        all(o["marker_in_fwdata"] and o["fresh_open_has_marker"] for o in out if o.get("w_ok")),
        str(REPEATS))


def b_core(mode, p_first=False, tag="B"):
    with Scenario(True, tag) as s:
        p3 = None
        if p_first:
            p3 = s.writer("P", hold=True)
            if not p3.wait_for("READY"):
                raise RuntimeError("P never ready " + p3.text()[-500:])
        r = s.reader("R", detach=True)
        res = {"states": [x.split("STATE ", 1)[1] for x in r.lines("STATE")],
               "stop_timer_s": r.dt("DETACH stop_save_timer"),
               "unlock_s": r.dt("DETACH unlock"),
               "detach_failed": r.lines("DETACH unlock FAILED")}
        res["lock_after_detach"] = project_files(s.name)["lock"].exists()
        if mode == "B1":
            time.sleep(30)
            res["lock_after_30s"] = project_files(s.name)["lock"].exists()
            r.signal("stop")
            r.wait_exit(120)
            collect_timings(r)
            return res
        w, guid, ok, t_exit = s.run_writer("W")
        marker = w.marker
        res.update(w_ok=ok, marker_at_w_exit=has_marker(s.name, marker))
        if mode == "B2":
            res["appears_after_s"] = wait_marker_in_fwdata(s.name, marker, 25)
            r.signal("probe", f"{guid},{marker}")
            time.sleep(1.5)
            res["probe"] = [x.split("PROBE ", 1)[1] for x in r.lines("PROBE")]
            r.signal("stop")
            r.wait_exit(120)
            collect_timings(r, w)
            return res
        t_w_exit = t_exit or time.time()
        wait = mode - (time.time() - t_w_exit)
        if wait > 0:
            time.sleep(wait)
        res["marker_before_kill"] = has_marker(s.name, marker)
        res["kill_started_s_after_w_exit"] = round(time.time() - t_w_exit, 1)
        res["kill"] = r.kill()
        collect_timings(w)
        if p3 is not None:
            p3.signal("go")
            p3.wait_for("EDIT", 60)
            res["p_edit"] = (p3.lines("EDIT")[0].split("EDIT ", 1)[1][:200]
                             if p3.lines("EDIT") else None)
            p3.signal("stop")
            p3.wait_exit(120)
            res["p_marker_in_fwdata"] = has_marker(s.name, p3.marker)
            res["p_close_fail"] = [x[-200:] for x in p3.lines("CLOSE FAILED")]
        res["marker_in_fwdata_final"] = has_marker(s.name, marker)
        inmem, err = s.fresh_has_marker(guid, marker)
        res["fresh_open_has_marker"] = inmem
        return res


def run_b1():
    out = [b_core("B1", tag="B1") for _ in range(REPEATS)]
    add("B1 ON, detach: .fwdata.lock gone after detach and after 30 s?",
        "gone both times, Master cleared", json.dumps(out, default=str),
        all((not o["lock_after_detach"]) and (not o["lock_after_30s"]) for o in out), str(REPEATS))


def run_b2():
    out = [b_core("B2", tag="B2") for _ in range(REPEATS)]
    add("B2 ON, detach, R attached: W's marker in .fwdata when W exits?",
        "yes (W became Master)", json.dumps(out, default=str),
        all(o.get("marker_at_w_exit") for o in out if o.get("w_ok")), str(REPEATS))


def run_b3():
    out = [b_core(0.3, tag="B3") for _ in range(REPEATS)]
    out2 = [b_core(22, tag="B3") for _ in range(REPEATS)]
    add("B3 ON, detach, kill R at 0.3 s and 22 s after W exit", "marker survives",
        json.dumps({"0.3s": out, "22s": out2}, default=str),
        all(o["marker_in_fwdata_final"] and o["fresh_open_has_marker"] for o in out + out2),
        str(2 * REPEATS))


def run_b4():
    out = [b_core(0.3, p_first=True, tag="B4") for _ in range(REPEATS)]
    add("B4 ON: P is Master before R opens+detaches; can P save normally?",
        "P's own edit saves; marker(s) survive", json.dumps(out, default=str),
        all(o.get("p_edit") and "FAILED" not in (o.get("p_edit") or "") for o in out),
        str(REPEATS))


def c_core(detach: bool, tag="C"):
    with Scenario(False, tag) as s:
        r = s.reader("R", detach=detach)
        res = {"lock_after_open": project_files(s.name)["lock"].exists(),
               "states": [x.split("STATE ", 1)[1] for x in r.lines("STATE")]}
        o = s.opener("O2")
        res["second_ro_open_ok"] = bool(o.lines("OPEN done"))
        res["second_ro_err"] = [x[-200:] for x in o.lines("OPEN FAILED")]
        w, guid, ok, _ = s.run_writer("W", strict=False)
        res["w_open_ok"] = bool(w.lines("OPEN done"))
        res["w_ok"] = ok
        res["w_err"] = [x[-200:] for x in w.lines("OPEN FAILED") + w.lines("EDIT FAILED")]
        if ok:
            res["marker_in_fwdata"] = has_marker(s.name, w.marker)
            r.signal("probe", f"{guid},{w.marker}")
            time.sleep(2)
            res["r_probe"] = [x.split("PROBE ", 1)[1] for x in r.lines("PROBE")]
        r.signal("stop")
        r.wait_exit(120)
        collect_timings(r)
        return res


def run_c():
    out = [c_core(True, "C1") for _ in range(REPEATS)]
    add("C1/C2 OFF, detach, R alive: second RO open ok, W opens+saves, R still reads",
        "all succeed; R keeps its snapshot (in_memory False = stale snapshot)",
        json.dumps(out, default=str),
        all(o["second_ro_open_ok"] and o["w_ok"] and o.get("marker_in_fwdata") and o.get("r_probe")
            for o in out), str(REPEATS))
    ctl = [c_core(False, "C3") for _ in range(REPEATS)]
    add("C3 control OFF, no detach", "both the second RO open and W open fail",
        json.dumps(ctl, default=str),
        all((not o["second_ro_open_ok"]) and (not o["w_open_ok"]) for o in ctl), str(REPEATS))


def run_c2_parse():
    """C2 with a real parse through the parser facade in a detached reader."""
    with Scenario(False, "C2P") as s:
        r = s.reader("R", detach=True, parse=True)
        w, guid, ok, _ = s.run_writer("W")
        r.signal("probe", f"{guid},{w.marker}")
        time.sleep(40)
        res = {"w_ok": ok, "probe": [x.split("PROBE ", 1)[1] for x in r.lines("PROBE")],
               "parse": [x.split("PARSE ", 1)[1][:250] for x in r.lines("PARSE")]}
        r.signal("stop")
        r.wait_exit(120)
        add("C2b OFF, detach, W saved, R parses a wordform from memory",
            "parse returns normally", json.dumps(res, default=str),
            bool(res["parse"]) and "FAILED" not in res["parse"][0], "1")


def d_core(shared: bool, tag="D"):
    with Scenario(shared, tag) as s:
        r = s.reader("R", detach=True)
        w, guid, ok, _ = s.run_writer("W")
        marker = w.marker
        time.sleep(1)
        before = fwdata_sig(s.name)
        sbefore = settings_sig(s.name)
        r.signal("stop")
        r.wait_exit(120)
        collect_timings(r)
        after = fwdata_sig(s.name)
        safter = settings_sig(s.name)
        changed = sorted(k for k in set(sbefore) | set(safter) if sbefore.get(k) != safter.get(k))
        return {"w_ok": ok, "before": before, "after": after,
                "fwdata_unchanged": before == after,
                "marker_in_fwdata": has_marker(s.name, marker),
                "settings_changed": changed, "r_closed": bool(r.lines("CLOSE done")),
                "r_close_failed": r.lines("CLOSE FAILED")}


def run_d():
    for shared in (False, True):
        out = [d_core(shared, "D") for _ in range(REPEATS)]
        add(f"D sharing {'ON' if shared else 'OFF'}, detach, W edits, R closes normally",
            ".fwdata hash+mtime unchanged by R's close; marker survives; settings unchanged",
            json.dumps(out, default=str),
            all(o["fwdata_unchanged"] and o["marker_in_fwdata"] and not o["settings_changed"]
                for o in out), str(REPEATS))



# =========================================================================
# Cycle 3 (T084): the commit-log section name, seen from outside
# =========================================================================

def section_readings(open_as: str, real_name: str) -> dict:
    """Does a named shared-memory section exist, under every plausible spelling?

    Uses the production functions only: `_section_present` for existence and
    `commit_log_section_name(on_disk_project_stem(..))` for the name D4 would
    compute. Holds no LCM handle (this process never opens the project).
    """
    try:
        from flextoolsmcp.server import project_queue as pq
    except ImportError:   # the tree for main has no project_queue: existence by exact name only
        nm = open_as + "_CommitLogMetadata"
        return {"production_present": _win_exists("section", nm), "as_opened": _win_exists("section", nm)}
    names = {
        "as_opened": open_as + "_CommitLogMetadata",
        "on_disk": real_name + "_CommitLogMetadata",
        "lower": real_name.lower() + "_CommitLogMetadata",
        "upper": real_name.upper() + "_CommitLogMetadata",
        "swapcase": real_name.swapcase() + "_CommitLogMetadata",
    }
    out = {k: pq._section_present(v) for k, v in names.items()}
    prod = pq.commit_log_section_name(pq.on_disk_project_stem(open_as))
    out["production_name"] = prod
    out["production_present"] = pq._section_present(prod)
    out["production_for_real_spelling"] = pq._section_present(
        pq.commit_log_section_name(pq.on_disk_project_stem(real_name)))
    return out


def a84_core(shared: bool, open_as_mode: str, tag="T84"):
    """ON: R1 (not detached) and R2 (detached) attach, then close one by one.

    OFF: the lock lets only one process in, so the phases are sequential:
    R1 alone (not detached), closed; then R2 alone (detached), closed.
    """
    with Scenario(shared, tag) as s:
        real = s.name
        open_as = real if open_as_mode == "exact" else real[:len(PREFIX)] + real[len(PREFIX):].swapcase()
        res = {"real": real, "open_as": open_as, "shared": shared}
        res["before_any"] = section_readings(open_as, real)
        r1 = s.reader("R1", detach=False, open_as=open_as)
        res["R1_attached"] = section_readings(open_as, real)
        if shared:
            r2 = s.reader("R2", detach=True, open_as=open_as)
            res["R2_detached_R1_attached"] = section_readings(open_as, real)
            res["R2_detached_state"] = [x.split("STATE ", 1)[1] for x in r2.lines("STATE after_detach")]
            r1.signal("stop")
            r1.wait_exit(120)
            res["only_R2_detached"] = section_readings(open_as, real)
        else:
            r1.signal("stop")
            r1.wait_exit(120)
            res["after_R1_closed"] = section_readings(open_as, real)
            r2 = s.reader("R2", detach=True, open_as=open_as)
            res["R2_detached_R1_attached"] = res["only_R2_detached"] = section_readings(open_as, real)
        r2.signal("stop")
        r2.wait_exit(120)
        res["after_all_closed"] = section_readings(open_as, real)
        time.sleep(3)
        res["after_all_closed_3s"] = section_readings(open_as, real)
        res["lock_file_after_close"] = project_files(real)["lock"].exists()
        res["closed_ok"] = [bool(r1.lines("CLOSE done")), bool(r2.lines("CLOSE done"))]
        return res


def run_t84():
    """T084: is `<name>_CommitLogMetadata` visible from another process?"""
    out_on = [a84_core(True, "exact") for _ in range(REPEATS)]
    pk = lambda o, k: o[k]["production_present"]  # noqa: E731
    add("T84 sharing ON, exact spelling: production section name present while R1 attached / "
        "R2 detached (R1 attached) / only R2 detached; absent after all close",
        "True, True, True, False", json.dumps(out_on, default=str),
        all(pk(o, "R1_attached") is True and pk(o, "R2_detached_R1_attached") is True
            and pk(o, "only_R2_detached") is True and pk(o, "after_all_closed") is False
            and pk(o, "after_all_closed_3s") is False and pk(o, "before_any") is False
            for o in out_on), str(REPEATS))
    out_case = [a84_core(True, "case") for _ in range(REPEATS)]
    add("T84 sharing ON, opener uses a different letter case: which names appear? "
        "(info; the defect test is that production's name reads present while attached)",
        "info: names that appear are recorded; production name should read present",
        json.dumps(out_case, default=str),
        all(pk(o, "R1_attached") is True and pk(o, "only_R2_detached") is True for o in out_case),
        str(REPEATS))
    out_off = [a84_core(False, "exact") for _ in range(REPEATS)]
    add("T84 sharing OFF: section absent throughout (expected: no commit log)",
        "all False", json.dumps(out_off, default=str),
        all(all(pk(o, k) is False for k in ("before_any", "R1_attached", "R2_detached_R1_attached",
                                            "only_R2_detached", "after_all_closed")) for o in out_off),
        str(REPEATS))


# =========================================================================
# Cycle 3 (T085): a writing-system edit made while a (detached) reader lives
# =========================================================================

WS_GLOBAL = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "SIL" / "WritingSystemRepository"


def _global_ws_sig() -> dict:
    out = {}
    if WS_GLOBAL.exists():
        for fp in WS_GLOBAL.rglob("*"):
            if fp.is_file():
                out[str(fp.relative_to(WS_GLOBAL))] = (fp.stat().st_size, round(fp.stat().st_mtime, 1))
    return out


def _clean_global_ws(tag: str) -> list:
    """Delete only files for our own private-use tag from the machine-wide store."""
    gone = []
    for fp in list(WS_GLOBAL.rglob("*")) if WS_GLOBAL.exists() else []:
        if fp.is_file() and tag.lower() in fp.name.lower():
            try:
                fp.unlink()
                gone.append(fp.name)
            except OSError:
                pass
    return gone


def _ldml(name: str, tag: str) -> dict:
    base = projects_dir() / name / "WritingSystemStore"
    cands = [f for f in base.glob("*.ldml") if tag.lower() in f.name.lower()]
    if not cands:
        return {"exists": False}
    txt = cands[0].read_text(encoding="utf-8", errors="replace")
    import re
    m = re.search(r'size="([0-9.]+)"', txt) or re.search(r'defaultFontSize[^0-9]*([0-9.]+)', txt)
    return {"exists": True, "file": cands[0].name, "size_attr": m.group(1) if m else None,
            "sha": hashlib.sha1(txt.encode()).hexdigest()[:10], "mtime": round(cands[0].stat().st_mtime, 2)}


def _wsproc(s, label, op, tag, size="", hold=False):
    extra = ["--ws-op", op, "--ws-tag", tag] + (["--ws-size", str(size)] if size else []) + (
        ["--hold"] if hold else [])
    return Proc("ws", s.name, label, extra)


def b85_core(shared: bool, reader_detached: bool, tag="T85"):
    wstag = "qaa-x-cp4t" + uuid.uuid4().hex[:5]
    g_before = _global_ws_sig()
    try:
        with Scenario(shared, tag) as s:
            res = {"shared": shared, "reader_detached": reader_detached, "ws_tag": wstag}
            c = _wsproc(s, "C", "create", wstag)
            c.wait_exit(180)
            res["create_ok"] = bool(c.lines("WS created+saved")) and bool(c.lines("CLOSE done"))
            res["ldml_after_create"] = _ldml(s.name, wstag)
            r = s.reader("R", detach=reader_detached)
            res["lock_after_reader_open"] = project_files(s.name)["lock"].exists()
            w = _wsproc(s, "W", "setsize", wstag, size=31)
            w.wait_exit(180)
            res["w_opened"] = bool(w.lines("OPEN done"))
            res["w_open_err"] = [x[-160:] for x in w.lines("OPEN FAILED")]
            res["w_ok"] = bool(w.lines("WS size set+saved")) and bool(w.lines("CLOSE done"))
            res["w_fail"] = [x[-200:] for x in w.lines("WS op FAILED") + w.lines("CLOSE FAILED")]
            res["ldml_after_w"] = _ldml(s.name, wstag)
            time.sleep(2.0)
            res["ldml_before_reader_close"] = _ldml(s.name, wstag)
            r.signal("stop")
            res["reader_exited"] = r.wait_exit(120)
            res["reader_close_done"] = bool(r.lines("CLOSE done"))
            res["ldml_after_reader_close"] = _ldml(s.name, wstag)
            res["ldml_edit_survived"] = (res["ldml_after_reader_close"].get("sha") ==
                                         res["ldml_after_w"].get("sha") and res["w_ok"])
            time.sleep(1.0)
            f = _wsproc(s, "F", "read", wstag)
            f.wait_exit(180)
            rd = f.lines("WS size read")
            res["fresh_open_size"] = rd[0].split("read ")[1] if rd else None
            res["fresh_open_has_edit"] = res["fresh_open_size"] in ("31", "31.0")
            return res
    finally:
        g_after = _global_ws_sig()
        changed = sorted(k for k in set(g_before) | set(g_after) if g_before.get(k) != g_after.get(k))
        removed = _clean_global_ws(wstag)
        globals_ = {"global_files_changed": changed, "removed_own_tag_files": removed}
        try:
            res.update(globals_)  # noqa: F821 -- may not exist if the scenario failed early
        except NameError:
            pass
        print("GLOBAL_WS", json.dumps(globals_), flush=True)


def run_t85():
    for shared in (True, False):
        for det in (True, False):
            if not shared and not det:
                # OFF without detach: the reader holds the lock, so W cannot open. Run it
                # once as the recorded expectation (not applicable as a control there).
                out = [b85_core(shared, det, "T85") for _ in range(1)]
                add("T85 sharing OFF, reader NOT detached (control not applicable: lock held)",
                    "W cannot open (FP_FileLockedError)", json.dumps(out, default=str),
                    all(not o["w_opened"] for o in out), "1")
                continue
            out = [b85_core(shared, det, "T85") for _ in range(REPEATS)]
            add(f"T85 sharing {'ON' if shared else 'OFF'}, reader {'detached' if det else 'NOT detached (control)'}: "
                "W edits WS font size + saves, reader closes; edit still in LDML and on fresh open?",
                "edit in LDML after reader close and on a fresh open", json.dumps(out, default=str),
                all(o["w_ok"] and o["ldml_edit_survived"] and o["fresh_open_has_edit"] for o in out),
                str(REPEATS))


# =========================================================================
# Cycle 3 (T082): the REAL ParseWorkerClient with the fixed worker, sharing ON
# =========================================================================

CW: dict = {}


def seed_hc(name: str) -> None:
    from lcm_writer import run_lcm
    run_lcm(name, "lp.MorphologicalDataOA.ActiveParser = 'HC'\nout['x'] = 1", write=True)
    chk = run_lcm(name, "out['ap'] = str(lp.MorphologicalDataOA.ActiveParser)")
    if chk.get("ap") != "HC":
        raise RuntimeError(f"setup: HC not active: {chk}")


def project_words(name: str, n: int = 150) -> list:
    if "words" not in CW:
        from lcm_writer import run_lcm
        r = run_lcm(name, (
            "ws=[]\nfor w in project.Wordforms.GetAll():\n"
            "    f = project.Wordforms.GetForm(w)\n    if f: ws.append(f)\n"
            "out['words'] = ws[:300]"))
        CW["words"] = r["words"]
    return CW["words"][:n]


def _cmdline(pid: int) -> str:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
        capture_output=True, text=True).stdout
    return out.strip()


def owns(pid: int | None, scratch: str) -> bool:
    """True only if the pid's command line names OUR scratch copy."""
    return bool(pid) and scratch in _cmdline(pid)


def kill_client(c, scratch: str) -> dict:
    """Hard-kill OUR worker (pid verified by command line beforehand)."""
    rp, lp = c.worker_pid, c.pid
    t = time.time()
    try:
        os.kill(rp, 9)
    except OSError:
        pass
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(lp)], capture_output=True, text=True)
    for _ in range(50):
        if not any(pid_alive(x) for x in (rp, lp) if x):
            break
        time.sleep(0.2)
    return {"worker_pid": rp, "launcher_pid": lp,
            "gone": not any(pid_alive(x) for x in (rp, lp) if x),
            "took_ms": round((time.time() - t) * 1000)}


class CClient:
    """A real ParseWorkerClient on a scenario copy, with its stderr and warnings kept."""

    def __init__(self, s, module_path=None):
        import logging
        from flextoolsmcp.server.parse.worker_client import ParseWorkerClient
        self.s = s
        self.stderr: list = []
        self.warns: list = []
        t00 = self.t00 = time.time()
        outer = self

        class _H(logging.Handler):
            def emit(self, rec):
                outer.warns.append(rec.getMessage()[:120])
        self._h = _H()
        logging.getLogger("flextoolsmcp.server.parse.worker_client").addHandler(self._h)
        kw = {"module_path": module_path} if module_path else {}
        self.c = ParseWorkerClient(
            s.name, stderr_sink=lambda ln: self.stderr.append(f"+{time.time() - t00:.1f}s {ln[:140]}"), **kw)

    async def start(self):
        await self.c.start()
        self.t_open = time.time()
        return self

    async def parse(self, word, rid):
        return await self.c.parse_word(request_id=rid, run_id="run1", wordform=word)

    def flood(self, words, n):
        return [asyncio.create_task(self.c.parse_word(request_id=f"f{k}", run_id="run1",
                                                       wordform=words[k % len(words)]))
                for k in range(n)]

    @property
    def detach_line(self):
        return any("detached from the shared project" in ln for ln in self.stderr)

    @property
    def reopen_line(self):
        return [ln for ln in self.stderr if "detach" in ln.lower()]




def _run_async(coro):
    return asyncio.run(coro)


async def c_state_core(shared: bool, tag: str):
    """C1 (ON) / C8 (OFF): lock file and Master, after open and during a parse."""
    with Scenario(shared, tag) as s:
        seed_hc(s.name)
        words = project_words(s.name)
        cl = await CClient(s).start()
        c = cl.c
        res = {"shared": shared, "detach_line": cl.detach_line, "stderr_tail": cl.stderr[-3:]}
        res["lock_after_open_before_any_parse"] = project_files(s.name)["lock"].exists()
        first = await cl.parse("kubvuna", "p0")
        res["first_parse"] = first.get("parse")
        res["lock_idle_after_parse"] = project_files(s.name)["lock"].exists()
        loop = asyncio.get_running_loop()

        def probe_state(label):
            if shared:
                pr = s.reader(label, detach=False)
                st = [x.split("STATE ", 1)[1] for x in pr.lines("STATE after_open")]
                pr.signal("stop")
                pr.wait_exit(120)
                try:
                    d = json.loads(st[0].split(" ", 1)[1])
                except Exception:  # noqa: BLE001
                    d = {}
                return {"probe_i_am_master": d.get("i_am_master"), "probe_peer_count": d.get("peer_count"),
                        "probe_master": d.get("master")}
            o = s.opener(label)
            return {"second_open_ok": bool(o.lines("OPEN done")),
                    "second_open_err": [x[-120:] for x in o.lines("OPEN FAILED")]}
        res["attached_idle_before_probe"] = section_readings(s.name, s.name)["production_present"] if shared else None
        res["idle"] = await loop.run_in_executor(None, probe_state, "PR1")
        tasks = cl.flood(words, 60)
        await asyncio.sleep(2.0)
        res["parses_done_when_probing"] = sum(t.done() for t in tasks)
        res["lock_during_parse"] = project_files(s.name)["lock"].exists()
        res["during_parse"] = await loop.run_in_executor(None, probe_state, "PR2")
        res["parses_done_after_probe"] = sum(t.done() for t in tasks)
        res["we_are_master"] = (None if not shared else (res["idle"]["probe_i_am_master"] is False
                                                        or res["during_parse"]["probe_i_am_master"] is False))
        # The worker is Master iff a later undetached opener is NOT.
        for t in tasks:
            t.cancel()
        await c.aclose()
        return res


def run_c1():
    out = [_run_async(c_state_core(True, "C1")) for _ in range(REPEATS)]
    add("C1 ON: after open and during a parse: no .fwdata.lock; worker is not Master "
        "(a later undetached probe opens as Master)",
        "lock False idle+parsing; detach line in worker stderr; probe_i_am_master True both times; "
        "parses in flight when probed", json.dumps(out, default=str),
        all(o["detach_line"] and not o["lock_after_open_before_any_parse"] and not o["lock_idle_after_parse"]
            and not o["lock_during_parse"] and o["idle"]["probe_i_am_master"] is True
            and o["during_parse"]["probe_i_am_master"] is True
            and o["parses_done_when_probing"] < 60 for o in out), str(REPEATS))


def run_c8():
    out = [_run_async(c_state_core(False, "C8")) for _ in range(REPEATS)]
    add("C8 OFF: worker keeps its lock as before (lock file present idle and parsing; "
        "a second open fails; no detach line)",
        "lock True; second open fails FP_FileLockedError; no detach line", json.dumps(out, default=str),
        all((not o["detach_line"]) and o["lock_after_open_before_any_parse"] and o["lock_idle_after_parse"]
            and o["lock_during_parse"] and not o["idle"]["second_open_ok"]
            and not o["during_parse"]["second_open_ok"] for o in out), str(REPEATS))


async def c_kill_core(mode: str, parsing: bool, with_p: bool, pre: float, tag: str):
    """Another process edits and exits; the worker is killed 0.3 s later (or aclose())."""
    with Scenario(True, tag) as s:
        seed_hc(s.name)
        words = project_words(s.name)
        cl = await CClient(s).start()
        c = cl.c
        loop = asyncio.get_running_loop()
        res = {"mode": mode, "parsing": parsing, "with_p": with_p, "detach_line": cl.detach_line}
        await cl.parse("kubvuna", "p0")
        res["owned_pids"] = (owns(c.worker_pid, s.name), owns(c.pid, s.name))
        if not all(res["owned_pids"]):
            raise RuntimeError(f"refusing to kill: pids not ours: {res['owned_pids']}")
        tasks = cl.flood(words, 120) if parsing else []
        p3 = None
        if with_p:
            p3 = s.writer("P", hold=True)
            if not await loop.run_in_executor(None, p3.wait_for, "READY"):
                raise RuntimeError("P never ready " + p3.text()[-400:])
        await asyncio.sleep(1.0 + pre)
        res["attached_before_w"] = section_readings(s.name, s.name)["production_present"]
        w, guid, ok, t_exit = await loop.run_in_executor(None, s.run_writer, "W")
        res.update(w_ok=ok, marker_at_w_exit=has_marker(s.name, w.marker),
                   lock_after_w=project_files(s.name)["lock"].exists())
        if mode == "kill":
            wait = 0.3 - (time.time() - t_exit)
            if wait > 0:
                await asyncio.sleep(wait)
            res["attached_at_kill"] = section_readings(s.name, s.name)["production_present"]
            res["parses_done_at_kill"] = sum(t.done() for t in tasks)
            res["parses_total"] = len(tasks)
            res["kill_s_after_w_exit"] = round(time.time() - t_exit, 2)
            res["kill"] = kill_client(c, s.name)
            res["worker_age_at_kill_s"] = round(time.time() - cl.t_open, 1)
        else:
            res["parses_done_at_aclose"] = sum(t.done() for t in tasks)
            res["parses_total"] = len(tasks)
            t0 = time.time()
            await c.aclose()
            res["aclose_s"] = round(time.time() - t0, 2)
            res["kill_fired"] = any("did not exit" in x for x in cl.warns)
            res["worker_gone"] = not pid_alive(c.worker_pid) if c.worker_pid else None
        for t in tasks:
            t.cancel()
        if p3 is not None:
            p3.signal("go")
            await loop.run_in_executor(None, p3.wait_for, "EDIT", 60)
            res["p_edit"] = (p3.lines("EDIT")[0].split("EDIT ", 1)[1][:160] if p3.lines("EDIT") else None)
            p3.signal("stop")
            await loop.run_in_executor(None, p3.wait_exit, 120)
            res["p_marker_in_fwdata"] = has_marker(s.name, p3.marker)
            res["p_close_ok"] = bool(p3.lines("CLOSE done"))
            res["p_close_fail"] = [x[-200:] for x in p3.lines("CLOSE FAILED")]
        res["marker_in_fwdata"] = has_marker(s.name, w.marker)
        inmem, _err = await loop.run_in_executor(None, s.fresh_has_marker, guid, w.marker)
        res["fresh_open_has_marker"] = inmem
        if mode == "kill":
            try:
                await c.aclose()
            except Exception:  # noqa: BLE001
                pass
        return res


def _surv(o):
    return bool(o["w_ok"] and o["marker_in_fwdata"] and o["fresh_open_has_marker"]
                and (not o["with_p"] or (o.get("p_close_ok") and o.get("p_marker_in_fwdata"))))


def run_c2():
    pres = (0.0, 4.0, 7.0)
    idle = [_run_async(c_kill_core("kill", False, False, pres[i % 3], "C2")) for i in range(REPEATS)]
    add("C2a ON, detached worker IDLE: other process edits+exits, worker killed 0.3 s later",
        "edit survives .fwdata + fresh open", json.dumps(idle, default=str),
        all(_surv(o) for o in idle), str(REPEATS))
    par = [_run_async(c_kill_core("kill", True, False, pres[i % 3], "C2")) for i in range(REPEATS)]
    add("C2b ON, worker PARSING (parses in flight at kill): same", "edit survives",
        json.dumps(par, default=str),
        all(_surv(o) and o["parses_done_at_kill"] < o["parses_total"] for o in par), str(REPEATS))
    thr = [_run_async(c_kill_core("kill", True, True, pres[i % 3], "C2")) for i in range(REPEATS)]
    add("C2c ON, worker parsing + third process P attached (Master): P's next save works",
        "W's and P's markers survive, P closes OK", json.dumps(thr, default=str),
        all(_surv(o) for o in thr), str(REPEATS))


def run_c3():
    pres = (0.0, 4.0, 7.0)
    out = [_run_async(c_kill_core("aclose", True, False, pres[i % 3], "C3")) for i in range(REPEATS)]
    add("C3 ON, aclose() during a parse after another process's edit", "edit survives",
        json.dumps(out, default=str), all(_surv(o) for o in out), str(REPEATS))


def run_c2ctl():
    """Positive control (undetached probe reader, A2 timings): does the loss still reproduce today?"""
    run_a2()


async def c4_parse_set(shared: bool, words: list):
    with Scenario(shared, "C4") as s:
        seed_hc(s.name)
        cl = await CClient(s).start()
        out = {}
        for i, w in enumerate(words):
            r = await cl.parse(w, f"w{i}")
            out[w] = (r.get("parse") or {})
        det = cl.detach_line
        await cl.c.aclose()
        return out, det


def run_c4():
    """Parse results of the detached worker (ON) vs the same worker undetached (OFF), same data."""
    s0 = Scenario(False, "C4w")
    try:
        words = project_words(s0.name, 40)
    finally:
        s0.__exit__(None, None, None)
    sel = words[:25]
    on, det_on = _run_async(c4_parse_set(True, sel))
    off, det_off = _run_async(c4_parse_set(False, sel))
    diff = {w: (on[w], off[w]) for w in sel if on[w] != off[w]}
    parsed_on = sum(1 for w in sel if on[w].get("parsed"))
    add("C4 parse results: detached worker (ON) vs undetached worker (OFF) on the same 25 words",
        "identical (parsed, analysis_count) per word; ON detached, OFF not",
        json.dumps({"words": len(sel), "parsed_in_on": parsed_on, "differences": diff,
                    "on_detached": det_on, "off_detached": det_off, "sample": {w: on[w] for w in sel[:6]}},
                   default=str),
        (not diff) and det_on and (not det_off) and parsed_on > 0, "1")


# ---- handler-level (in-process runner), like cp4_scenarios.Live --------------

def ensure_index() -> int:
    """Cycle 3 defect: run_module ran with no API index, so a writing-system script was not
    classified as a write. Load it, install it on the kernel, and ASSERT it is there."""
    from flextoolsmcp.server import APIIndex, kernel
    from flextoolsmcp.server.handlers import execution
    idx = APIIndex.load(kernel.get_index_dir())
    kernel.set_api_index(idx)
    assert kernel.get_api_index() is idx, "index not installed on kernel"
    assert execution.get_api_index() is not None, "execution handler sees no API index"
    n = len(idx.flexicon.get("entities", {}))
    assert n > 0, "API index loaded but has no flexicon entities"
    return n


class Live2:
    def __init__(self, shared=True, tag="C5"):
        self.shared, self.tag = shared, tag

    async def __aenter__(self):
        from flextoolsmcp.server import project_discovery
        from flextoolsmcp.server.filing import claims
        from flextoolsmcp.server.handlers import parse as ph
        from flextoolsmcp.server.parse.runner import ParseRunner
        from flextoolsmcp.server import kernel
        kernel.init_operations_logger()
        self.index_entities = ensure_index()
        self.sc = Scenario(self.shared, self.tag)
        self.name = self.sc.name
        for key in list(project_discovery._cache):
            project_discovery._cache[key] = 0.0 if key == "expires_at" else None
        claims.clear()
        seed_hc(self.name)
        self.ph = ph
        ph.session_state.write_enabled = True
        ph.session_state.filing_plans = {}
        ph.session_state.filing_backed_up_projects = set()
        self.record_dir = Path(tempfile.mkdtemp(prefix="c3-runs-"))
        self.runner = ParseRunner(record_dir=self.record_dir)
        ph.set_runner(self.runner)
        return self

    async def __aexit__(self, *exc):
        import contextlib
        import shutil
        with contextlib.suppress(Exception):
            self.ph.set_runner(None)
            await self.runner.aclose()
        cleanup_all()
        SPAWNED.clear()
        self.sc.__exit__(None, None, None)
        shutil.rmtree(Path.home() / ".flextoolsmcp" / "backups" / self.name, ignore_errors=True)
        shutil.rmtree(self.record_dir, ignore_errors=True)
        return False

    def scope(self, words):
        return {"project_name": self.name, "scope_kind": "words", "scope_value": list(words)}

    @staticmethod
    def _j(resp):
        return json.loads(resp[0].text)

    async def run_module(self, code, intent, skip_api_check=False):
        from flextoolsmcp.server.handlers import execution
        assert ensure_index() > 0   # index loaded and asserted before EVERY run_module call
        args = {"project_name": self.name, "write_enabled": True, "confirmed": True,
                "skip_api_check": skip_api_check, "code": code, "user_intent": intent}
        self.first_response_code = None
        rm = self._j(await execution.handle_run_module(dict(args)))
        if rm.get("error_code") == "api_discovery_required" and not skip_api_check:
            # the documented flow: the gate ran the discovery, "resubmit: the same code now passes"
            self.first_response_code = "api_discovery_required"
            assert ensure_index() > 0
            rm = self._j(await execution.handle_run_module(dict(args)))
        return rm

    async def parse_text(self, **a):
        return self._j(await self.ph.handle_flextools_parse_text(dict(a)))

    async def status(self, run_id):
        return self._j(await self.ph.handle_flextools_parse_status({"run_id": run_id}))

    async def try_word(self, word):
        return self._j(await self.ph.handle_flextools_try_word(
            {"project_name": self.name, "word": word, "level": "plain"}))

    async def log(self, run_id, section="summary"):
        return self._j(await self.ph.handle_flextools_parse_log({"run_id": run_id, "section": section}))

    async def wait(self, run_id, timeout=1800):
        await asyncio.wait_for(self.runner.get(run_id).done.wait(), timeout=timeout)

    async def until_words(self, run_id, n, timeout=600):
        h = self.runner.get(run_id)
        end = time.monotonic() + timeout
        while time.monotonic() < end and not h.is_terminal and h.words_completed < n:
            await asyncio.sleep(0.1)
        return h.words_completed


_RUN_MODULE_EDIT = (
    "if modifyAllowed:\n"
    "    e = next(iter(project.LexEntry.GetAll()))\n"
    "    project.LexEntry.SetBibliography(e, {marker!r})\n"
    "    print('edited', str(e.Guid))\n"
)


def _warned(obj) -> bool:
    from flextoolsmcp.server.parse.project_change import PROJECT_CHANGED_WARNING as W
    txt = json.dumps(obj, default=str)
    return W in txt or '"project_changed_since_open": true' in txt


async def c5_core(variant: str):
    """variant: 'control' (no edit), 'early' (edit as soon as a word is done), 'late' (after 15 s)."""
    async with Live2(True, "C5") as L:
        words = project_words(L.name, 40 if variant == "control" else 300)
        res = {"variant": variant, "batch_words": len(words)}
        t_batch = time.time()
        started = await L.parse_text(**L.scope(words))
        run_id = started["run_id"]
        res["batch_started"] = {k: started.get(k) for k in ("status", "run_id", "error_code")}
        if variant != "early":   # 'early': the edit starts at once, so it lands inside the worker's first ~10 s
            await L.until_words(run_id, 1)
        res["worker_age_at_first_word_s"] = round(time.time() - t_batch, 1)
        marker = f"CP4MARK-{uuid.uuid4().hex[:10]}"
        if variant == "late":
            await asyncio.sleep(15)
        h = L.runner.get(run_id)
        res["flag_before_edit"] = bool(h.project_changed_since_open)
        res["lock_before_edit"] = project_files(L.name)["lock"].exists()
        if variant != "control":
            t_edit0 = time.time()
            rm = await L.run_module(_RUN_MODULE_EDIT.format(marker=marker), "cycle4 edit during a batch")
            res["run_module_full_keys"] = sorted(rm)[:12]
            if rm.get("error_code") in ("api_discovery_required", "undiscovered_entity"):
                res["discovery_gate_hit"] = rm.get("error_code")
                rm = await L.run_module(_RUN_MODULE_EDIT.format(marker=marker), "cycle4 edit during a batch",
                                        skip_api_check=True)
            res["run_module"] = {k: rm.get(k) for k in ("status", "error_code", "message") if k in rm}
            res["run_module_s"] = round(time.time() - t_edit0, 1)
            t_edit = time.time()
            res["words_done_at_edit_return"] = h.words_completed
            res["batch_still_running"] = not h.is_terminal
            got = wait_marker_in_fwdata(L.name, marker, 30)
            res["marker_in_fwdata_after_s"] = None if got is None else round(got, 1)
            flagged_after = None
            for _ in range(240):
                if h.project_changed_since_open:
                    flagged_after = round(time.time() - t_edit, 1)
                    break
                if h.is_terminal:
                    break
                await asyncio.sleep(0.25)
            res["flag_set_s_after_edit_return"] = flagged_after
            res["edit_return_s_after_worker_start"] = round(t_edit - t_batch, 1)
            tw = await L.try_word(words[0])
            res["try_word_status"] = tw.get("status")
            res["try_word_warned"] = _warned(tw)
        st = await L.status(run_id)
        res["status_warned_mid_or_end"] = _warned(st)
        await L.wait(run_id)
        st2 = await L.status(run_id)
        summ = await L.log(run_id)
        res["status_warned_final"] = _warned(st2)
        res["summary_warned"] = _warned(summ)
        res["warnings_in_status"] = st2.get("warnings")
        res["words_completed"] = L.runner.get(run_id).words_completed
        recs = [(str(f.relative_to(L.record_dir)), f.read_text(encoding="utf-8", errors="replace"))
                for f in L.record_dir.rglob("*") if f.is_file()]
        res["record_files"] = [n for n, _ in recs]
        res["record_false"] = [n for n, t in recs if re.search(r'"project_changed_since_open"\s*:\s*false', t)]
        res["record_true"] = [n for n, t in recs if re.search(r'"project_changed_since_open"\s*:\s*true', t)]
        res["record_null_or_absent_only"] = not res["record_false"] and not res["record_true"]
        from flextoolsmcp.server.parse.project_change import PROJECT_CHANGED_WARNING as W
        res["warning_text"] = W
        return res


def run_c5():
    outs = {}
    for v in os.environ.get("C5_VARIANTS", "control,early,late").split(","):
        outs[v] = [_run_async(c5_core(v)) for _ in range(1 if v == "control" else int(os.environ.get("C5_REPEATS", REPEATS)))]
    ok_ctl = all(not (o["flag_before_edit"] or o["status_warned_final"] or o["summary_warned"])
                 and not o["record_false"] and not o["record_true"]
                 for o in outs.get("control", []))
    if "control" in outs:
      add("C5a control: batch with NO edit carries no 'project changed' warning (no false alarm)",
        "no warning", json.dumps(outs["control"], default=str), ok_ctl, "1")
    for v in [x for x in ("early", "late") if x in outs]:
        ok = all(o["run_module"].get("status") in ("success", "ok") and o["marker_in_fwdata_after_s"] is not None
                 and o["batch_still_running"] and o["status_warned_final"] and o["summary_warned"]
                 and o["try_word_warned"] and o["record_true"] and not o["record_false"] for o in outs[v])
        add(f"C5b {v}: run_module write during a batch; batch + try_word carry the warning",
            "write succeeds, reaches .fwdata; batch and try_word warned", json.dumps(outs[v], default=str),
            ok, str(REPEATS))


def run_c5s():
    """The direct, real-LCM check of lcm_storer / project_changed_since_open (own peer's Generation)."""
    outs = []
    for _ in range(REPEATS):
        with Scenario(True, "C5S") as s:
            r = s.reader("R", detach=False, real_detach=True)
            time.sleep(4)
            w, guid, ok, t_exit = s.run_writer("W")
            time.sleep(10)
            allv = [(float(x.split()[0][2:]), x.split("val=")[1].split()[0]) for x in r.lines("CHG val=")]
            w_edit_t = w.epoch("EDIT done")
            pre = [v for t, v in allv if w_edit_t and t < w_edit_t]
            post = [(round(t - w_edit_t, 2), v) for t, v in allv if w_edit_t and t >= w_edit_t]
            first_true = next((dt for dt, v in post if v == "True"), None)
            outs.append({"samples": len(allv), "before_edit_values": sorted(set(pre)),
                         "after_edit_values": sorted(set(v for _, v in post)),
                         "first_true_s_after_edit_logged": first_true,
                         "none_ever": any(v == "None" for _, v in allv),
                         "detach_outcome": r.lines("REAL detach_outcome"),
                         "w_ok": ok})
            r.signal("stop")
            r.wait_exit(120)
    add("C5c lcm_storer own-peer Generation on real LCM: False before the edit, True after, never None",
        "before {False}; after ends True; no None", json.dumps(outs, default=str),
        all(o["w_ok"] and o["before_edit_values"] == ["False"] and "True" in o["after_edit_values"]
            and not o["none_ever"] for o in outs), str(REPEATS))


# ---- C6: filing during a batch ------------------------------------------------

_BREAK_PARSED = r'''
import json
from SIL.LCModel import ILexEntryRepository
from SIL.LCModel.Core.Text import TsStringUtils
vern = cache.DefaultVernWs
targets = [t.lower() for t in __TARGETS__]
changed = []
for e in service(ILexEntryRepository).AllInstances():
    lf = e.LexemeFormOA
    if lf is None or lf.ClassName != "MoStemAllomorph" or e.SensesOS.Count == 0:
        continue
    t = lf.Form.VernacularDefaultWritingSystem.Text
    if not t:
        continue
    t = str(t)
    if len(t) >= 3 and any(t.lower() in w for w in targets):
        lf.Form.set_String(vern, TsStringUtils.MakeString(t + "9", vern))
        changed.append(t)
    if len(changed) >= 40:
        break
out["changed"] = changed
'''

_ANALYSES_OF = r'''
from SIL.LCModel import IWfiWordformRepository
words = set(__WORDS__)
counts = {}
for wf in service(IWfiWordformRepository).AllInstances():
    t = wf.Form.VernacularDefaultWritingSystem.Text
    if t and str(t) in words:
        counts[str(t)] = int(wf.AnalysesOC.Count)
out["counts"] = counts
'''


async def c6_core(change="break"):
    from lcm_writer import run_lcm
    async with Live2(True, "C6") as L:
        words = project_words(L.name, 40)
        res = {}
        # 1. which words parse (also the baseline read-only run the gate needs)
        base = await L.parse_text(**L.scope(words))
        await L.wait(base["run_id"])
        parsed = []
        try:
            lg = await L.log(base["run_id"], "words")
            res["words_log_keys"] = list(lg)[:8]
        except Exception as exc:  # noqa: BLE001
            res["words_log_err"] = str(exc)[:100]
        cl = await CClient(L.sc).start()
        for i, w in enumerate(words):
            r = await cl.parse(w, f"w{i}")
            if (r.get("parse") or {}).get("parsed"):
                parsed.append(w)
        await cl.c.aclose()
        res["parsed_words"] = parsed
        if not parsed:
            res["error"] = "no word parses; cannot run C6"
            return res
        before = run_lcm(L.name, _ANALYSES_OF.replace("__WORDS__", json.dumps(parsed)))
        res["analyses_before"] = before.get("counts")
        # 2. the batch, and a grammar change in the middle of it
        batch = await L.parse_text(**L.scope(words))
        brun = batch["run_id"]
        await L.until_words(brun, 2)
        if change == "none":
            brk = {"changed": []}
        elif change == "parser":
            brk = run_lcm(L.name, "lp.MorphologicalDataOA.ActiveParser = 'XAmple'\nout['changed'] = ['ActiveParser->XAmple']", write=True)
        else:
            brk = run_lcm(L.name, _BREAK_PARSED.replace("__TARGETS__", json.dumps(parsed)), write=True)
        res["grammar_change"] = {"stems_changed": len(brk.get("changed") or []),
                                 "sample": (brk.get("changed") or [])[:6]}
        res["words_done_at_change"] = L.runner.get(brun).words_completed
        res["batch_running_at_change"] = not L.runner.get(brun).is_terminal
        # 3. preview, then confirm
        preview = await L.parse_text(**L.scope(parsed), apply=True)
        res["preview"] = {k: preview.get(k) for k in ("status", "error_code", "plan_id", "message")}
        res["preview_gate"] = (preview.get("gate") or {}).get("status") if isinstance(preview.get("gate"), dict) else None
        confirm = None
        if preview.get("plan_id"):
            confirm = await L.parse_text(**L.scope(parsed), apply=True, confirmed=True, plan_id=preview["plan_id"])
            res["confirm"] = {k: confirm.get(k) for k in ("status", "error_code", "run_id", "message")}
            if confirm.get("run_id"):
                try:
                    await L.wait(confirm["run_id"], timeout=900)
                except Exception as exc:  # noqa: BLE001
                    res["confirm_wait_err"] = str(exc)[:100]
                lg = await L.log(confirm["run_id"])
                fil = (lg.get("content") or {}).get("filing") or {}
                res["filing"] = {k: fil.get(k) for k in ("state", "persisted", "counts", "error", "refusal")}
                res["filed_words_n"] = len(fil.get("filed_words") or [])
                stc = await L.status(confirm["run_id"])
                res["caller_view_status"] = json.dumps(stc, default=str)[:1500]
                res["status_error_code"] = stc.get("error_code")
                res["status_stage"] = stc.get("stage")
                res["pem_in_status"] = "parser_engine_mismatch" in json.dumps(stc, default=str)
                res["pem_in_log"] = "parser_engine_mismatch" in json.dumps(lg, default=str)
                res["caller_view_confirm"] = json.dumps(confirm, default=str)[:700]
                res["caller_view_filing"] = json.dumps(fil, default=str)[:900]
                res["caller_view_log_top"] = {k: (str(v)[:200]) for k, v in lg.items() if k != "content"}
                from flextoolsmcp.server.filing import claims as _cl
                res["claim_after_filing"] = repr(_cl.lookup(L.name))
                res["claims_active_projects"] = _cl.active_projects()
        await L.wait(brun, timeout=900)
        after = run_lcm(L.name, _ANALYSES_OF.replace("__WORDS__", json.dumps(parsed)))
        res["analyses_after"] = after.get("counts")
        b, a = res["analyses_before"] or {}, res["analyses_after"] or {}
        res["words_with_new_analyses"] = sorted(w for w in a if a.get(w, 0) > b.get(w, 0))
        return res


def run_c6():
    out = [_run_async(c6_core("break")), _run_async(c6_core("parser"))]
    o = out[0]
    add("C6b active parser switched to XAmple mid-batch, then preview + confirmed filing: outcome",
        "info (is filing refused or does it go ahead?)", json.dumps(out[1], default=str), None, "1")
    refused = (o.get("preview", {}).get("status") == "error" or o.get("preview", {}).get("error_code")
               not in (None, "confirmation_required")
               or (o.get("confirm") or {}).get("error_code") not in (None,)
               or (o.get("filing") or {}).get("state") in ("refused", "refused_midrun", "failed"))
    ok = (not o.get("error")) and (refused or not o.get("words_with_new_analyses"))
    add("C6 grammar changed mid-batch, then preview + confirmed filing: refused, or filed from the CHANGED "
        "grammar; nothing filed from the old one",
        "refused, or zero analyses filed for words whose stems were broken", json.dumps(out, default=str),
        ok, "1")


# ---- C7: forced unlock failure (injected) --------------------------------------

async def c7_core():
    with Scenario(True, "C7") as s:
        seed_hc(s.name)
        words = project_words(s.name, 10)
        cl = await CClient(s, module_path="unlock_fail_worker").start()
        res = {"detach_line": cl.detach_line,
               "stderr_detach_lines": [x for x in cl.stderr if "detach" in x.lower()][:5]}
        r = await cl.parse(words[0] if words else "kubvuna", "p0")
        r2 = await cl.parse("kubvuna", "p1")
        res["parse_types"] = [r.get("type"), r2.get("type")]
        res["parse_kubvuna"] = r2.get("parse")
        res["lock_after_fallback"] = project_files(s.name)["lock"].exists()
        loop = asyncio.get_running_loop()

        def probe():
            pr = s.reader("PR", detach=False)
            st = [x.split("STATE ", 1)[1] for x in pr.lines("STATE after_open")]
            pr.signal("stop")
            pr.wait_exit(120)
            return st
        tasks = cl.flood(words, 20)
        await asyncio.sleep(1.5)
        res["probe_state_while_parsing"] = await loop.run_in_executor(None, probe)
        for t in tasks:
            t.cancel()
        await cl.c.aclose()
        return res


def run_c7():
    out = [_run_async(c7_core()) for _ in range(REPEATS)]
    ok = all(any("reopen" in x.lower() for x in o["stderr_detach_lines"]) and o["parse_types"] == ["result", "result"]
             and o["parse_kubvuna"] and o["parse_kubvuna"].get("parsed") for o in out)
    add("C7 (INJECTED unlock failure): worker reopens undetached and still parses",
        "stderr says reopen; parse returns results; (undetached worker = Master or lock present)",
        json.dumps(out, default=str), ok, str(REPEATS))


# =========================================================================
# Cycle 3 (D): the commit log, bytes per small edit and per filed word
# =========================================================================

def run_d3():
    """LogLength with a detached reader attached; does it fall after the reader closes and someone saves?"""
    out = []
    for _ in range(REPEATS):
        with Scenario(True, "D3") as s:
            r = s.reader("R", detach=True)

            def st(tag, r=r):
                r.signal("state")
                time.sleep(1.0)
                ls = r.lines("STATE on_demand")
                return json.loads(ls[-1].split("STATE on_demand ", 1)[1]) if ls else None
            res = {"start": st("a")}
            w, guid, ok, _ = s.run_writer("W")        # one small edit (one unit of work)
            res["after_one_edit"] = st("b")
            w2, _g2, ok2, _ = s.run_writer("W2")      # a second, same edit
            res["after_second_edit"] = st("c")
            r.signal("stop")
            r.wait_exit(120)
            w3, _g3, ok3, _ = s.run_writer("W3")      # reader gone; somebody saves
            res["w3_ok"] = ok3
            o = s.reader("R2", detach=True)
            o.signal("state")
            time.sleep(1.0)
            ls = o.lines("STATE on_demand")
            res["after_reader_closed_and_save"] = json.loads(ls[-1].split("STATE on_demand ", 1)[1]) if ls else None
            o.signal("stop")
            o.wait_exit(120)
            out.append(res)

    def ll(x):
        return (x or {}).get("ints", {}).get("LogLength")
    add("D3 commit log: LogLength with a detached reader attached; bytes per small edit; falls after close + save?",
        "info", json.dumps(out, default=str), None, str(REPEATS))
    return out


async def d4_core():
    """Filing run with a detached reader attached: commit-log bytes per filed word."""
    async with Live2(True, "D4") as L:
        words = project_words(L.name, 40)
        res = {}
        base = await L.parse_text(**L.scope(words))
        await L.wait(base["run_id"])
        r = L.sc.reader("R", detach=True)

        def st():
            r.signal("state")
            time.sleep(1.2)
            ls = r.lines("STATE on_demand")
            return json.loads(ls[-1].split("STATE on_demand ", 1)[1]) if ls else None
        loop = asyncio.get_running_loop()
        res["before"] = await loop.run_in_executor(None, st)
        preview = await L.parse_text(**L.scope(words), apply=True)
        res["preview"] = {k: preview.get(k) for k in ("status", "error_code", "plan_id")}
        if not preview.get("plan_id"):
            res["preview_full"] = preview
            return res
        confirm = await L.parse_text(**L.scope(words), apply=True, confirmed=True, plan_id=preview["plan_id"])
        res["confirm"] = {k: confirm.get(k) for k in ("status", "error_code", "run_id")}
        if confirm.get("run_id"):
            await L.wait(confirm["run_id"], timeout=900)
            lg = await L.log(confirm["run_id"])
            fil = (lg.get("content") or {}).get("filing") or {}
            res["filing"] = {k: fil.get(k) for k in ("state", "persisted", "counts", "error", "refusal")}
            res["filed_words_n"] = len(fil.get("filed_words") or [])
        res["after"] = await loop.run_in_executor(None, st)
        r.signal("stop")
        await loop.run_in_executor(None, r.wait_exit, 120)
        b = ((res.get("before") or {}).get("ints") or {}).get("LogLength")
        a = ((res.get("after") or {}).get("ints") or {}).get("LogLength")
        res["log_bytes_added"] = None if a is None or b is None else a - b
        n = res.get("filed_words_n") or 0
        if res["log_bytes_added"] is not None and n:
            res["bytes_per_filed_word"] = round(res["log_bytes_added"] / n, 1)
            res["share_of_409600000_for_5000_words"] = round(5000 * res["bytes_per_filed_word"] / 409600000, 4)
        return res


def run_d4():
    out = [_run_async(d4_core())]
    add("D4 commit log with a detached reader attached: bytes per filed word; share of 409,600,000 for 5,000 words",
        "info", json.dumps(out, default=str), None, "1")



_WS_SCRIPT = ("if modifyAllowed:\n"
              "    project.WritingSystem.Ensure({tag!r}, 'CP4 gate ws', is_vernacular=True)\n"
              "    print('ws ok')\n")
_CF_SCRIPT = ("if modifyAllowed:\n"
              "    project.CustomField.CreateField('LexEntry', {name!r}, 'String')\n"
              "    print('cf ok')\n")


async def c5g_core(undetached: bool):
    from flextoolsmcp.server.handlers import execution
    from flextoolsmcp.server.parse import worker_client as wc
    orig = wc.ParseWorkerClient.__init__
    if undetached:
        def patched(self, *a, **k):
            k["module_path"] = "unlock_fail_worker"
            orig(self, *a, **k)
        wc.ParseWorkerClient.__init__ = patched
    wstag = "qaa-x-cp4g" + uuid.uuid4().hex[:5]
    g_before = _global_ws_sig()
    res = {"undetached_injected": undetached}
    try:
        async with Live2(True, "C5G") as L:
            words = project_words(L.name, 300)
            started = await L.parse_text(**L.scope(words))
            await L.until_words(started["run_id"], 1)
            res["lock_during_batch"] = project_files(L.name)["lock"].exists()
            res["detach_line_seen"] = None
            for key, code in (("ws", _WS_SCRIPT.format(tag=wstag)),
                              ("custom_field", _CF_SCRIPT.format(name="CP4Gate" + wstag[-5:]))):
                rm = L._j(await execution.handle_run_module({
                    "project_name": L.name, "write_enabled": True, "confirmed": True, "skip_api_check": True, "code": code,
                    "user_intent": "cycle3 gate check"}))
                res[key] = {k: (str(v)[:300]) for k, v in rm.items() if k in ("status", "error_code", "message", "error", "hint", "detail", "reason", "holder")}
                res[key + "_keys"] = sorted(rm)[:15]
            res["batch_running_after"] = not L.runner.get(started["run_id"]).is_terminal
            res["ldml_in_project"] = _ldml(L.name, wstag)
            res["custom_field_in_fwdata"] = ("CP4Gate" + wstag[-5:]).encode() in project_files(L.name)["fwdata"].read_bytes()
            await L.runner.cancel(started["run_id"]) if hasattr(L.runner, "cancel") else None
            f = _wsproc(L.sc, "F", "read", wstag)
            f.wait_exit(180)
            res["fresh_open_ok"] = bool(f.lines("OPEN done")) and bool(f.lines("WS size read"))
            res["fresh_open_err"] = [x[-160:] for x in f.lines("OPEN FAILED") + f.lines("WS op FAILED")]
    finally:
        wc.ParseWorkerClient.__init__ = orig
        res["global_ws_removed"] = _clean_global_ws(wstag)
    return res


def run_c5g():
    out = {"detached": [_run_async(c5g_core(False))], "undetached_injected": [_run_async(c5g_core(True))]}
    add("C5g run_module adds a writing system / custom field during a batch: detached vs undetached worker",
        "info: outcome of each recorded", json.dumps(out, default=str), None, "1 each")


def run_e1():
    """Time read_commit_state (the per-word change check) on real LCM."""
    with Scenario(True, "E1") as s:
        r = s.reader("R", detach=False, real_detach=True, mode="timing")
        r.signal("timing")
        r.wait_for("TIMING", 120)
        ls = r.lines("TIMING")
        r.signal("stop")
        r.wait_exit(120)
        add("E1 read_commit_state timing on real LCM", "info", ls[0] if ls else r.text()[-400:], None, "1")


# =========================================================================
# Cycle 4 (#500 main-tree verification): tests 1-6, 8
# =========================================================================

def _win_exists(kind: str, name: str):
    """Existence check ONLY (never takes or maps anything). kind: 'section' | 'mutex'."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    if kind == "section":
        k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenFileMappingW.restype = wintypes.HANDLE
        h = k32.OpenFileMappingW(0x0004, False, name)   # FILE_MAP_READ
    else:
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenMutexW.restype = wintypes.HANDLE
        h = k32.OpenMutexW(0x00100000, False, name)      # SYNCHRONIZE only: no WaitFor, no acquire
    if h:
        k32.CloseHandle(h)
        return True
    err = ctypes.get_last_error()
    return False if err in (2, 3) else f"err{err}"


def child_cf(a) -> None:
    """Custom-field peer, like specs/_archive/exclusive-access-gate/evidence/live_cf_peer.py,
    but on a disposable copy only. --ws-op add|check, --marker <field name>."""
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    name, op = a.marker, a.ws_op
    fw = projects_dir() / a.project / f"{a.project}.fwdata"
    p = FLExProject()
    t = time.time()
    try:
        if op == "add":
            p.OpenProject(projectName=a.project, writeEnabled=True, ui=HeadlessLcmUI())
        else:
            p.OpenProject(projectName=a.project, writeEnabled=False, undoable=False, ui=HeadlessLcmUI())
    except Exception as exc:  # noqa: BLE001
        log(f"OPEN FAILED {type(exc).__name__}: {str(exc)[:250]}")
        return
    log(f"OPEN done dt={time.time() - t:.2f}")
    cache = p.project
    _state_line(cache, fw, "after_open")
    from SIL.LCModel import FieldDescription

    def defined():
        for fd in FieldDescription.FieldDescriptors(cache):
            try:
                if fd.IsCustomField and fd.Name == name:
                    return True
            except Exception:  # noqa: BLE001
                continue
        return False
    if op == "add":
        from System import Action
        from SIL.LCModel import LexEntryTags
        from SIL.LCModel.Core.Cellar import CellarPropertyType
        from SIL.LCModel.DomainServices import WritingSystemServices
        from SIL.LCModel.Infrastructure import NonUndoableUnitOfWorkHelper
        log(f"CFPRE defined={defined()}")

        def _add():
            fd = FieldDescription(cache)
            fd.Class = LexEntryTags.kClassId
            fd.Name = name
            fd.Userlabel = name
            fd.HelpString = "cycle4 verification; disposable copy"
            fd.Type = CellarPropertyType.MultiUnicode
            fd.WsSelector = WritingSystemServices.kwsAnal
            fd.UpdateCustomField()
            try:
                FieldDescription.ClearDataAbout()
            except Exception as exc:  # noqa: BLE001
                log(f"WARN ClearDataAbout {exc}")
        try:
            NonUndoableUnitOfWorkHelper.Do(cache.ActionHandlerAccessor, Action(_add))
            log(f"CF added in_process_defined={defined()}")
        except Exception as exc:  # noqa: BLE001
            log(f"CF add FAILED {type(exc).__name__}: {str(exc)[:250]}")
        _state_line(cache, fw, "after_add")
    else:
        log(f"CFDEF {defined()}")
    try:
        p.CloseProject()
        log("CLOSE done")
    except Exception as exc:  # noqa: BLE001
        log(f"CLOSE FAILED {type(exc).__name__}: {str(exc)[:200]}")
    log("EXIT")


def child_cstate(a) -> None:
    """Real-LCM reads of the commit-log guard's inputs. Each file `read*` in the work dir
    triggers one print; `stop` ends it. Detaches like the worker does."""
    FLExProject, HeadlessLcmUI = _lcm_init(a.project)
    fw = projects_dir() / a.project / f"{a.project}.fwdata"
    p = FLExProject()
    p.OpenProject(projectName=a.project, writeEnabled=False, undoable=False, ui=HeadlessLcmUI())
    cache = p.project
    from flextoolsmcp.server.parse import lcm_storer, worker_real_backend as wrb
    log(f"REAL storer_type={lcm_storer.storer_type_name(cache)}")
    log(f"REAL detach_outcome={wrb.detach_from_shared_project(cache, log)}")
    work = Path(a.work)
    done = set()
    log("READY")
    while not (work / "stop").exists():
        for f in sorted(work.glob("read*")):
            if f.name in done:
                continue
            done.add(f.name)
            try:
                once = lcm_storer._read_commit_state_once(cache)
                once_s = f"once log_length={once.log_length} log_size={once.log_size} cur={once.current_generation} own={once.own_generation}"
            except Exception as exc:  # noqa: BLE001
                once_s = f"once RAISED {type(exc).__name__}: {str(exc)[:200]}"
            st = lcm_storer.read_commit_state(cache)
            if st is None:
                red = "read_commit_state=None"
            else:
                red = f"log_length={st.log_length} log_size={st.log_size} cur={st.current_generation} own={st.own_generation}"
            ratio = (st.log_length / st.log_size) if st and st.log_length is not None and st.log_size else None
            log(f"CSTATE {f.name} {red} ratio={ratio} filling_default={lcm_storer.commit_log_filling(cache)} | {once_s}")
        time.sleep(0.2)
    p.CloseProject()
    log("CLOSE done")
    log("EXIT")


def _kv(line: str, key: str):
    m = re.search(rf"{key}=(\S+)", line)
    return m.group(1) if m else None


def t5_raw_core(tag="T5R"):
    with Scenario(True, tag) as s:
        r = Proc("cstate", s.name, "CS", [])
        if not r.wait_for("READY", 240):
            raise RuntimeError("cstate never ready:\n" + r.text()[-1500:])
        res = {"detach": r.lines("REAL detach_outcome"), "storer": r.lines("REAL storer_type"),
               "src": r.lines("SRC")[:1]}
        r.signal("read1")
        r.wait_for("CSTATE read1")
        for i in range(1, 4):
            w, guid, ok, _ = s.run_writer(f"W{i}")
            if i == 1:
                r.signal("read2")
                r.wait_for("CSTATE read2")
        r.signal("read3")
        r.wait_for("CSTATE read3")
        res["lines"] = r.lines("CSTATE")
        r.signal("stop")
        r.wait_exit(120)
        return res


def run_t5_raw():
    out = [t5_raw_core() for _ in range(REPEATS)]
    ok = True
    for o in out:
        ls = o["lines"]
        if len(ls) != 3:
            ok = False
            continue
        sizes = [_kv(x, "log_size") for x in ls]
        lens = [_kv(x, "log_length") for x in ls]
        ok &= all(z == "409600000" for z in sizes)
        try:
            li = [int(z) for z in lens]
            ok &= li[0] < li[1] < li[2]
        except (TypeError, ValueError):
            ok = False
    add("T5 raw reads: lcm_storer.read_commit_state on real LCM (no fakes): log_size 409600000, log_length grows "
        "(before any edit / after one / after three)", "size 409600000 each time; length strictly increasing",
        json.dumps(out, default=str), ok, str(REPEATS))


async def t5_core(limit: str | None, tag="T5"):
    """limit None: the production constant. Else COMMIT_LOG_LIMIT is lowered in the worker only."""
    from flextoolsmcp.server.parse import worker_client as wc
    orig = wc.ParseWorkerClient.__init__
    if limit is not None:
        os.environ["DP_COMMIT_LIMIT"] = limit

        def patched(self, *a, **k):
            k["module_path"] = "commit_limit_worker"
            orig(self, *a, **k)
        wc.ParseWorkerClient.__init__ = patched
    res = {"limit": limit or "production(0.5)"}
    try:
        async with Live2(True, tag) as L:
            words = project_words(L.name, 300)
            started = await L.parse_text(**L.scope(words))
            run_id = started["run_id"]
            h = L.runner.get(run_id)
            res["words_before_edit"] = await L.until_words(run_id, 3)
            res["lock_while_parsing"] = project_files(L.name)["lock"].exists()
            w, guid, ok, _ = L.sc.run_writer("W")
            res["edit_ok"] = ok
            if limit is None:
                await asyncio.sleep(25)
                res["still_running_25s_after_edit"] = not h.is_terminal
                res["words_after_25s"] = h.words_completed
                await L.runner.cancel_run(run_id)
                await asyncio.sleep(2)
                st = await L.status(run_id)
                res["status_text"] = json.dumps(st, default=str)[:600]
                res["commit_log_filling_seen"] = "CommitLogFilling" in json.dumps(st, default=str)
                return res
            try:
                await L.wait(run_id, timeout=300)
            except Exception as exc:  # noqa: BLE001
                res["wait_err"] = str(exc)[:100]
            st = await L.status(run_id)
            res["status_json"] = json.dumps(st, default=str)[:1200]
            res["terminal"] = h.is_terminal
            res["words_completed_at_end"] = h.words_completed
            res["error_type_seen"] = "CommitLogFilling" in json.dumps(st, default=str)
            try:
                lg = await L.log(run_id)
                res["log_has_CommitLogFilling"] = "CommitLogFilling" in json.dumps(lg, default=str)
                res["log_top"] = {k: str(v)[:160] for k, v in lg.items() if k != "content"}
            except Exception as exc:  # noqa: BLE001
                res["log_err"] = str(exc)[:100]
            # the worker closes the project: its commit-log section goes away (existence only)
            sec = L.name + "_CommitLogMetadata"
            gone = False
            for _ in range(60):
                if _win_exists("section", sec) is False:
                    gone = True
                    break
                await asyncio.sleep(0.5)
            res["worker_closed_project_section_gone"] = gone
            res["lock_after"] = project_files(L.name)["lock"].exists()
            # a new run works (reopen; the log is not freed by closing, so a tiny limit may trip again:
            # record what happens with the limit, and with the log read as it stands)
            started2 = await L.parse_text(**L.scope(words[:2]))
            res["new_run_started"] = {k: started2.get(k) for k in ("status", "run_id", "error_code")}
            if started2.get("run_id"):
                try:
                    await L.wait(started2["run_id"], timeout=300)
                except Exception as exc:  # noqa: BLE001
                    res["new_run_wait_err"] = str(exc)[:100]
                st2 = await L.status(started2["run_id"])
                res["new_run_status"] = json.dumps(st2, default=str)[:700]
                res["new_run_words_completed"] = L.runner.get(started2["run_id"]).words_completed
        return res
    finally:
        wc.ParseWorkerClient.__init__ = orig
        os.environ.pop("DP_COMMIT_LIMIT", None)


def run_t5():
    lim = os.environ.get("T5_LIMIT", "0.00001")
    fire = [_run_async(t5_core(lim)) for _ in range(REPEATS)]
    add("T5 guard lowered (COMMIT_LOG_LIMIT=%s, real reads): other process edits mid-batch -> run ends failed with "
        "CommitLogFilling, earlier results kept, worker closes project, new run works" % lim,
        "failed + CommitLogFilling; words_completed>=3 kept; section gone; new run starts",
        json.dumps(fire, default=str),
        all(o.get("error_type_seen") and o.get("terminal") and o.get("words_completed_at_end", 0) >= 3
            and o.get("worker_closed_project_section_gone") and o.get("new_run_started", {}).get("run_id")
            for o in fire), str(REPEATS))
    norm = [_run_async(t5_core(None)) for _ in range(REPEATS)]
    add("T5 guard, production limit: same edit does not fire", "run continues; no CommitLogFilling",
        json.dumps(norm, default=str),
        all(o.get("still_running_25s_after_edit") and not o.get("commit_log_filling_seen") for o in norm),
        str(REPEATS))


async def t4_core():
    fname = "CP4Cf" + uuid.uuid4().hex[:6]
    res = {"field": fname}

    def defined_in_fwdata(name):
        return fname.encode() in project_files(name)["fwdata"].read_bytes()

    def check(s, label):
        o = Proc("cf", s.name, label, ["--ws-op", "check", "--marker", fname])
        o.wait_exit(240)
        ls = o.lines("CFDEF")
        return {"defined_fresh_open": (ls[0].split("CFDEF ")[1].strip() if ls else None),
                "open_err": [x[-160:] for x in o.lines("OPEN FAILED")],
                "in_fwdata": defined_in_fwdata(s.name)}
    async with Live2(True, "T4") as L:
        words = project_words(L.name, 300)
        started = await L.parse_text(**L.scope(words))
        run_id = started["run_id"]
        h = L.runner.get(run_id)
        await L.until_words(run_id, 2)
        res["worker_parsing"] = not h.is_terminal
        res["lock_while_parsing"] = project_files(L.name)["lock"].exists()
        cf = Proc("cf", L.name, "CF", ["--ws-op", "add", "--marker", fname])
        cf.wait_exit(240)
        res["cf_add"] = {"added": bool(cf.lines("CF added")), "closed": bool(cf.lines("CLOSE done")),
                         "fail": cf.lines("FAILED"),
                         "state_after_open": [x.split("STATE ", 1)[1][:200] for x in cf.lines("STATE after_open")],
                         "state_after_add": [x.split("STATE ", 1)[1][:200] for x in cf.lines("STATE after_add")],
                         "src": cf.lines("SRC")[:1]}
        res["worker_still_parsing_after_add"] = not h.is_terminal
        res["in_fwdata_after_add"] = defined_in_fwdata(L.name)
        res["A_worker_attached"] = check(L.sc, "CFA")
        res["worker_still_parsing_after_A"] = not h.is_terminal
        await L.runner.cancel_run(run_id)
        await L.runner.aclose()
        time.sleep(2)
        res["lock_after_worker_close"] = project_files(L.name)["lock"].exists()
        res["section_after_worker_close"] = _win_exists("section", L.name + "_CommitLogMetadata")
        res["B_worker_closed"] = check(L.sc, "CFB")
        w, guid, ok, _ = L.sc.run_writer("W")
        res["further_edit_ok"] = ok
        res["C_after_further_edit"] = check(L.sc, "CFC")
        res["in_fwdata_final"] = defined_in_fwdata(L.name)
    return res


def run_t4():
    out = []
    for _ in range(REPEATS):
        out.append(_run_async(t4_core()))
        print("T4 rep:", json.dumps(out[-1], default=str)[:1500], flush=True)
    ok = all(o["cf_add"]["added"] and o["cf_add"]["closed"]
             and o["A_worker_attached"]["defined_fresh_open"] == "True"
             and o["B_worker_closed"]["defined_fresh_open"] == "True"
             and o["C_after_further_edit"]["defined_fresh_open"] == "True" for o in out)
    add("T4 custom field added by a separate process while the real detached worker parses: defined in a fresh open "
        "(A) worker attached, (B) after worker closes, (C) after a further edit + close by another process",
        "True at A, B and C (any False = loss: #500 must not go to main)", json.dumps(out, default=str), ok, str(REPEATS))


_T3_WS = ("if modifyAllowed:\n"
          "    project.WritingSystems.Ensure({tag!r}, 'CP4 gate ws', is_vernacular=True)\n"
          "    print('ws ok')\n")


async def t3_core(undetached: bool):
    from flextoolsmcp.server.parse import worker_client as wc
    orig = wc.ParseWorkerClient.__init__
    if undetached:
        def patched(self, *a, **k):
            k["module_path"] = "unlock_fail_worker"
            orig(self, *a, **k)
        wc.ParseWorkerClient.__init__ = patched
    wstag = "qaa-x-cp4t" + uuid.uuid4().hex[:5]
    res = {"undetached_injected": undetached, "tag": wstag}
    try:
        async with Live2(True, "T3") as L:
            res["index_entities"] = L.index_entities
            words = project_words(L.name, 300)
            started = await L.parse_text(**L.scope(words))
            await L.until_words(started["run_id"], 1)
            res["lock_during_batch"] = project_files(L.name)["lock"].exists()
            rm = await L.run_module(_T3_WS.format(tag=wstag), "cycle4 WS ensure during a batch")
            res["first_response_code"] = L.first_response_code
            res["run_module"] = {k: str(v)[:300] for k, v in rm.items()
                                 if k in ("status", "error_code", "message", "error", "hint", "detail", "reason", "holder")}
            res["run_module_keys"] = sorted(rm)[:15]
            res["batch_running_after"] = not L.runner.get(started["run_id"]).is_terminal
            res["ldml_in_project"] = _ldml(L.name, wstag)
            await L.runner.cancel_run(started["run_id"])
            f = _wsproc(L.sc, "F", "read", wstag)
            f.wait_exit(180)
            res["fresh_open_ok"] = bool(f.lines("OPEN done")) and bool(f.lines("WS size read"))
    finally:
        wc.ParseWorkerClient.__init__ = orig
        res["global_ws_removed"] = _clean_global_ws(wstag)
    return res


def run_t3():
    det = _run_async(t3_core(False))
    und = _run_async(t3_core(True))
    ok_d = (det["run_module"].get("status") in ("success", "ok") and det["ldml_in_project"].get("exists") and det["fresh_open_ok"])
    ok_u = (und["run_module"].get("error_code") == "project_locked" and not und["ldml_in_project"].get("exists"))
    add("T3 WritingSystems.Ensure (plural) via run_module during a batch, DETACHED worker", "allowed; LDML present; fresh open ok",
        json.dumps(det, default=str), bool(ok_d), "1")
    add("T3 same, UNDETACHED worker (injected unlock failure)", "refused project_locked; nothing written",
        json.dumps(und, default=str), bool(ok_u), "1")


def run_t1():
    outs = [_run_async(c6_core("parser")) for _ in range(3)]
    for o in outs:
        o["_refused"] = ((o.get("filing") or {}).get("state") in ("refused_midrun", "refused")
                         and (o.get("pem_in_status") or o.get("pem_in_log"))
                         and not o.get("words_with_new_analyses") and o.get("claim_after_filing") == "None")
    add("T1 active parser switched to XAmple mid-batch, then confirmed filing: refused parser_engine_mismatch, 0 analyses, claim released",
        "refused; no analyses; claim None", json.dumps(outs, default=str), all(o["_refused"] for o in outs), "3")
    ctl = _run_async(c6_core("none"))
    ok = (ctl.get("filing") or {}).get("state") in ("complete", "completed", "done", "filed") or bool(ctl.get("words_with_new_analyses"))
    add("T1 control: HC still active, filing completes", "filing completes; analyses created",
        json.dumps(ctl, default=str), ok, "1")


def run_t2():
    o = _run_async(c6_core("break"))
    refused = (o.get("filing") or {}).get("state") in ("refused_midrun", "refused") and not o.get("words_with_new_analyses")
    add("T2 stems broken mid-batch, then filing: still refused, nothing filed", "refused; no analyses",
        json.dumps(o, default=str), refused, "1")


def run_t8():
    """Existence only, from the branch tree: a copy opened with another letter case."""
    with Scenario(True, "T8") as s:
        real = s.name
        as_opened = real[:len(PREFIX)] + real[len(PREFIX):].swapcase()
        r = s.reader("R", detach=False, open_as=as_opened)
        res = {"real": real, "as_opened": as_opened,
               "mutex_as_opened": _win_exists("mutex", as_opened + "_Mutex"),
               "mutex_on_disk": _win_exists("mutex", real + "_Mutex"),
               "mutex_global_as_opened": _win_exists("mutex", "Global\\" + as_opened + "_Mutex"),
               "section_as_opened": _win_exists("section", as_opened + "_CommitLogMetadata"),
               "section_on_disk": _win_exists("section", real + "_CommitLogMetadata")}
        try:
            from flextoolsmcp.server import project_queue as pq
            res["production_stem"] = pq.on_disk_project_stem(as_opened)
        except Exception as exc:  # noqa: BLE001
            res["production_err"] = str(exc)[:120]
        r.signal("stop")
        r.wait_exit(120)
        res["mutex_as_opened_after_close"] = _win_exists("mutex", as_opened + "_Mutex")
    add("T8 mutex name with another letter case (existence only)", "<as opened>_Mutex exists; <on-disk>_Mutex does not",
        json.dumps(res, default=str), res["mutex_as_opened"] is True and res["mutex_on_disk"] is False, "1")


TESTS = {"sanity": t_sanity, "A1": run_a1, "A2": run_a2, "A3": run_a3, "A4": run_a4,
         "A5": run_a5, "A6": run_a6, "B1": run_b1, "B2": run_b2, "B3": run_b3,
         "B4": run_b4, "T84": run_t84, "T85": run_t85, "C1": run_c1, "C2": run_c2, "C2ctl": run_c2ctl, "C3": run_c3, "C4": run_c4, "C5": run_c5, "C5S": run_c5s, "C6": run_c6, "C7": run_c7, "C8": run_c8, "D3": run_d3, "D4": run_d4, "C5G": run_c5g, "E1": run_e1, "C": run_c, "C2P": run_c2_parse, "D": run_d, "T1": run_t1, "T2": run_t2, "T3": run_t3, "T4": run_t4, "T5R": run_t5_raw, "T5": run_t5, "T8": run_t8}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("tests", nargs="*")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--child")
    ap.add_argument("--project")
    ap.add_argument("--work")
    ap.add_argument("--detach", action="store_true")
    ap.add_argument("--mode", default="idle")
    ap.add_argument("--parse", action="store_true")
    ap.add_argument("--hold", action="store_true")
    ap.add_argument("--field", default="bib")
    ap.add_argument("--marker", default="")
    ap.add_argument("--guid", default="")
    ap.add_argument("--open-as", default="")
    ap.add_argument("--real-detach", action="store_true")
    ap.add_argument("--ws-op", default="")
    ap.add_argument("--ws-tag", default="")
    ap.add_argument("--ws-size", default="")
    ap.add_argument("--stop-name", default="stop")
    ap.add_argument("--probe-name", default="probe")
    ap.add_argument("--go-name", default="go")
    a = ap.parse_args()
    if a.list:
        print(" ".join(TESTS))
        return 0
    if a.child:
        {"reader": child_reader, "writer": child_writer, "opener": child_opener, "ws": child_ws, "cf": child_cf, "cstate": child_cstate}[a.child](a)
        return 0
    if os.environ.get("FLEXLIBS_REQUIRE_LIVE") != "1":
        print("[FAIL] set FLEXLIBS_REQUIRE_LIVE=1")
        return 2
    os.environ.update({k: ENV[k] for k in ("PYTHONPATH", "FLEXLIBS_REQUIRE_LIVE", "FLEXTOOLSMCP_QUEUE_DIR")})
    os.environ.setdefault("FLEXTOOLSMCP_LOG_DIR", str(WORK / "logs"))
    os.environ.setdefault("FLEXTOOLSMCP_NO_UPDATE_CHECK", "1")
    import flextoolsmcp as _fm
    print("SRC_CHECK flextoolsmcp from", _fm.__file__, flush=True)
    if not str(Path(_fm.__file__).resolve()).lower().startswith(str(SRC).lower()):
        print("[FAIL] flextoolsmcp is not imported from DP_SRC")
        return 2
    chosen = a.tests or list(TESTS)
    try:
        for name in chosen:
            print(f"=== {name}", flush=True)
            TESTS[name]()
    finally:
        cleanup_all()
        out = {"results": RESULTS, "timings": {
            k: {"n": len(v), "min": round(min(v), 3), "max": round(max(v), 3),
                "mean": round(sum(v) / len(v), 3)} for k, v in TIMINGS.items()}}
        dest = Path(os.environ.get("DETACH_PROBE_OUT", WORK / "results.json"))
        dest.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
        print("RESULTS_FILE", dest)
        print(json.dumps(out["timings"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
