"""
Reading LCM's data-storer (backend) by reflection, for the read worker.

Worker-process only, like `worker_real_backend.py`: every .NET touch is lazy
and sits behind a small function so the mock tests can replace it. Nothing
here imports pythonnet at module load, so the server process can import the
module (the tests do) without FieldWorks.

`IDataStorer` is internal to SIL.LCModel, so it is looked up by NAME through
the cache's own assembly rather than imported. The type name says whether the
project is open through the shared backend (project sharing ON):
`SharedXMLBackendProvider`; any other name is a plain, locked backend.
"""

from __future__ import annotations

from typing import Any, Optional

#: `type(IDataStorer).Name` when the project is shared (project sharing ON).
SHARED_STORER_NAME = "SharedXMLBackendProvider"


def _get_storer(cache: Any) -> Any:
    """The cache's `IDataStorer` service object, or None if it is not found."""
    itype = cache.GetType().Assembly.GetType("SIL.LCModel.Infrastructure.IDataStorer")
    if itype is None:
        return None
    return cache.ServiceLocator.GetService(itype)


def storer_type_name(cache: Any) -> Optional[str]:
    """The backend's class name, or None when it cannot be read.

    None means "unknown", never "plain": a caller must not treat an unreadable
    backend as one of the two known kinds.
    """
    try:
        storer = _get_storer(cache)
        if storer is None:
            return None
        name = str(storer.GetType().Name)
        return name or None
    except Exception:  # noqa: BLE001 -- unknown, never a guess
        return None


# ---------------------------------------------------------------------------
# The commit log (sharing ON): has the project changed since this peer last saw it?
# ---------------------------------------------------------------------------


class CommitState:
    """Two generation counters read from the shared commit log."""

    __slots__ = ("current_generation", "own_generation", "log_length", "log_size")

    def __init__(self, current_generation: int, own_generation: int,
                 log_length: Optional[int] = None, log_size: Optional[int] = None) -> None:
        self.current_generation = current_generation
        self.own_generation = own_generation
        # T027: not part of equality; None when unreadable.
        self.log_length = log_length
        self.log_size = log_size

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, CommitState)
            and self.current_generation == other.current_generation
            and self.own_generation == other.own_generation
        )

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return (f"CommitState(current={self.current_generation}, "
                f"own={self.own_generation})")


#: T027: the share of the shared commit log a detached reader may see used
#: before its run stops. A module constant so a test can lower it.
COMMIT_LOG_LIMIT = 0.5


def _int_member(obj: Any, name: str) -> Optional[int]:
    """A field or property of a .NET object as an int, or None if unreadable."""
    try:
        t = obj.GetType()
        field = t.GetField(name)
        return int(field.GetValue(obj) if field is not None
                   else t.GetProperty(name).GetValue(obj, None))
    except Exception:  # noqa: BLE001 -- unreadable means carry on
        return None


def commit_log_filling_state(cache: Any) -> Optional[bool]:
    """Is the shared commit log more than `COMMIT_LOG_LIMIT` full? None = cannot tell.

    None when the state, the log length or the log size cannot be read (a
    length of 0 is a readable, empty log). Never raises.
    """
    try:
        state = read_commit_state(cache)
        if state is None or state.log_length is None or not state.log_size:
            return None
        return state.log_length / state.log_size > COMMIT_LOG_LIMIT
    except Exception:  # noqa: BLE001
        return None


def commit_log_filling(cache: Any) -> bool:
    """`commit_log_filling_state`, with "cannot tell" read as False (carry on)."""
    return commit_log_filling_state(cache) is True


def _read_commit_state_once(cache: Any) -> CommitState:
    """One reflection read of the commit-log metadata. Raises on any failure.

    Same reads as `tests/live_support/detach_probe.py::_storer_state`:
    `m_peerID` and `m_commitLogMetadata` on the storer, then the static
    `GetMetadata(stream)`; `CurrentGeneration` from the metadata and this
    peer's own `Generation` from `Peers[m_peerID]`. The read does not take
    the commit-log mutex, so a concurrent commit can tear it; the caller
    (`read_commit_state`) only trusts two agreeing reads.
    """
    import System  # type: ignore[import-not-found]

    storer = _get_storer(cache)
    if storer is None:
        raise RuntimeError("no IDataStorer service")
    t = storer.GetType()
    bf = System.Reflection.BindingFlags
    flags = bf.NonPublic | bf.Instance | bf.Public | bf.Static
    f_peer = t.GetField("m_peerID", flags)
    f_meta = t.GetField("m_commitLogMetadata", flags)
    f_set = t.GetField("m_settings", flags)
    if f_peer is None or f_meta is None:
        raise RuntimeError("commit-log fields not found")
    peer = f_peer.GetValue(storer)
    mapped = f_meta.GetValue(storer)
    if mapped is None:
        raise RuntimeError("commit-log metadata is not mapped")
    stream = mapped.CreateViewStream()
    try:
        md = t.GetMethod("GetMetadata", flags).Invoke(None, [stream])
        mt = md.GetType()
        current = int(mt.GetField("CurrentGeneration").GetValue(md))
        peers = mt.GetField("Peers").GetValue(md)
        entry = peers[peer]
        own = int(entry.GetType().GetField("Generation").GetValue(entry))
        log_length = _int_member(md, "LogLength")
    finally:
        stream.Dispose()
    return CommitState(current, own, log_length,
                       _int_member(f_set.GetValue(storer) if f_set is not None else None,
                                   "SharedXMLBackendCommitLogSize"))


def read_commit_state(cache: Any, attempts: int = 3) -> Optional[CommitState]:
    """The commit-log generations, or None when they cannot be trusted.

    None means "unknown": a failed read, a torn read (two consecutive reads
    never agreed within `attempts`), or values that cannot be right (negative,
    or our own Generation ahead of the log's current one). It is never
    converted into "unchanged" by any caller.
    """
    previous: Optional[CommitState] = None
    for _ in range(max(2, attempts)):
        try:
            state = _read_commit_state_once(cache)
        except Exception:  # noqa: BLE001 -- unknown, never "unchanged"
            return None
        if state.current_generation < 0 or state.own_generation < 0:
            return None
        if state.own_generation > state.current_generation:
            return None
        if previous is not None and state == previous:
            return state
        previous = state
    return None
