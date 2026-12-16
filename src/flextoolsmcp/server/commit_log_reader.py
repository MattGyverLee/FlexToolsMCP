"""Read LCM's shared commit-log metadata without LCM (issue #499, T026, design D4).

With project sharing on, LCM keeps one named shared-memory section,
``<open_name>_CommitLogMetadata``. It holds one protobuf-net message written
with ``SerializeWithLengthPrefix(stream, metadata, PrefixStyle.Base128, 1)``
(liblcm ``SharedXMLBackendProvider.cs`` SaveMetadata, ``CommitLogMetadata.cs``)::

    key 0x0A (field 1, length-delimited), varint length, message
    message:  1 CurrentGeneration  int32   varint
              2 FileGeneration     int32   varint
              3 LogOffset          int32   varint
              4 LogLength          int32   varint
              5 Padding            int32   varint
              6 Peers              repeated entry {1 key Guid, 2 value CommitLogPeer}
              7 Master             Guid
    Guid:     1 fixed64 (low 8 bytes of the .NET byte layout), 2 fixed64 (high 8)
    peer:     1 Generation int32 varint, 2 ProcessID int32 varint

protobuf leaves out zero values, so an absent field means 0. Bytes after the
message are stale or zero and are ignored.

This module only READS: OpenFileMapping and MapViewOfFile with read access, no
LCM, no pythonnet, nothing written. Anything that does not decode (a bad
varint, a wrong wire type, an unknown field, a length that overruns, an empty
message) gives ``None``, never a partial answer. Nothing here raises.
"""

from __future__ import annotations

import struct
import sys
import uuid
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

_IS_WIN = sys.platform == "win32"

#: Largest section we are willing to copy (LCM's is one page).
_MAX_SECTION_BYTES = 1 << 20
#: Reads that must agree, one after another, before the bytes are trusted (LCM
#: does not stop writing). Three, not two: a write torn in the middle can leave
#: the same bytes for two reads in a row.
_AGREEING_READS = 3
#: Most reads taken to get there.
_READ_ATTEMPTS = 6

_WT_VARINT, _WT_FIXED64, _WT_LEN, _WT_FIXED32 = 0, 1, 2, 5


@dataclass(frozen=True)
class CommitLogPeerInfo:
    guid: str
    pid: int
    generation: int


@dataclass(frozen=True)
class CommitLogMetadataInfo:
    current_generation: int
    file_generation: int
    log_offset: int
    log_length: int
    padding: int
    master: str
    peers: List[CommitLogPeerInfo] = field(default_factory=list)

    @property
    def pids(self) -> List[int]:
        return [p.pid for p in self.peers]


class _Bad(Exception):
    """Internal: the bytes are not the message we know."""


def _varint(buf: bytes, pos: int) -> Tuple[int, int]:
    result = 0
    shift = 0
    while True:
        if pos >= len(buf) or shift > 63:
            raise _Bad("varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result & 0xFFFFFFFFFFFFFFFF, pos
        shift += 7


def _fields(buf: bytes) -> List[Tuple[int, int, object]]:
    """Every (field number, wire type, value) of one message; raises _Bad."""
    out: List[Tuple[int, int, object]] = []
    pos = 0
    while pos < len(buf):
        key, pos = _varint(buf, pos)
        num, wt = key >> 3, key & 7
        if num == 0:
            raise _Bad("field 0")
        if wt == _WT_VARINT:
            val, pos = _varint(buf, pos)
        elif wt == _WT_FIXED64:
            if pos + 8 > len(buf):
                raise _Bad("fixed64")
            val, pos = struct.unpack_from("<Q", buf, pos)[0], pos + 8
        elif wt == _WT_FIXED32:
            if pos + 4 > len(buf):
                raise _Bad("fixed32")
            val, pos = struct.unpack_from("<I", buf, pos)[0], pos + 4
        elif wt == _WT_LEN:
            n, pos = _varint(buf, pos)
            if n > len(buf) - pos:
                raise _Bad("length")
            val, pos = bytes(buf[pos:pos + n]), pos + n
        else:
            raise _Bad("wire type")
        out.append((num, wt, val))
    return out


def _int32(raw: object) -> int:
    v = int(raw)  # type: ignore[call-overload]
    if v >= 1 << 63:
        v -= 1 << 64
    if not -(1 << 31) <= v < (1 << 31):
        raise _Bad("int32 range")
    return v


def _guid(body: bytes) -> str:
    lo = hi = 0
    seen = set()
    for num, wt, val in _fields(body):
        if num not in (1, 2) or wt != _WT_FIXED64 or num in seen:
            raise _Bad("guid")
        seen.add(num)
        if num == 1:
            lo = int(val)  # type: ignore[call-overload]
        else:
            hi = int(val)  # type: ignore[call-overload]
    return str(uuid.UUID(bytes_le=struct.pack("<QQ", lo, hi)))


def _peer(body: bytes) -> Tuple[int, int]:
    """(generation, pid) of one CommitLogPeer."""
    gen = pid = 0
    seen = set()
    for num, wt, val in _fields(body):
        if num not in (1, 2) or wt != _WT_VARINT or num in seen:
            raise _Bad("peer")
        seen.add(num)
        if num == 1:
            gen = _int32(val)
        else:
            pid = _int32(val)
    return gen, pid


_ZERO_GUID = "00000000-0000-0000-0000-000000000000"


def decode_commit_log_metadata(data: bytes) -> Optional[CommitLogMetadataInfo]:
    """Decode the section's bytes; None unless EVERY byte of the message decodes."""
    try:
        key, pos = _varint(data, 0)
        if key != 0x0A:  # field 1, length-delimited
            return None
        length, pos = _varint(data, pos)
        if length <= 0 or length > len(data) - pos:
            return None
        body = bytes(data[pos:pos + length])
        ints = {}
        peers: List[CommitLogPeerInfo] = []
        master: Optional[str] = None
        for num, wt, val in _fields(body):
            if 1 <= num <= 5:
                if wt != _WT_VARINT or num in ints:
                    return None
                ints[num] = _int32(val)
            elif num == 6:
                if wt != _WT_LEN:
                    return None
                key_guid: Optional[str] = None
                gen = pid = 0
                have_value = False
                for n2, w2, v2 in _fields(val):  # type: ignore[arg-type]
                    if w2 != _WT_LEN:
                        return None
                    if n2 == 1 and key_guid is None:
                        key_guid = _guid(v2)  # type: ignore[arg-type]
                    elif n2 == 2 and not have_value:
                        gen, pid = _peer(v2)  # type: ignore[arg-type]
                        have_value = True
                    else:
                        return None
                peers.append(CommitLogPeerInfo(key_guid or _ZERO_GUID, pid, gen))
            elif num == 7:
                if wt != _WT_LEN or master is not None:
                    return None
                master = _guid(val)  # type: ignore[arg-type]
            else:
                return None
        return CommitLogMetadataInfo(
            ints.get(1, 0), ints.get(2, 0), ints.get(3, 0), ints.get(4, 0),
            ints.get(5, 0), master or _ZERO_GUID, peers,
        )
    except (_Bad, ValueError, struct.error, OverflowError):
        return None
    except Exception:  # noqa: BLE001 - never raise
        return None


# ---------------------------------------------------------------------------
# Native read (Windows). Read-only: OpenFileMapping + MapViewOfFile(FILE_MAP_READ).
# ---------------------------------------------------------------------------

def read_section_bytes(name: str) -> Optional[bytes]:
    """One copy of the named section's bytes, or None (absent, no access, not Windows)."""
    if not _IS_WIN:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        file_map_read = 0x0004

        class _MBI(ctypes.Structure):
            _fields_ = [
                ("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wintypes.DWORD), ("PartitionId", wintypes.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wintypes.DWORD),
                ("Protect", wintypes.DWORD), ("Type", wintypes.DWORD),
            ]

        k32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenFileMappingW.restype = wintypes.HANDLE
        k32.MapViewOfFile.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
        ]
        k32.MapViewOfFile.restype = ctypes.c_void_p
        k32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k32.UnmapViewOfFile.restype = wintypes.BOOL
        k32.VirtualQuery.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MBI), ctypes.c_size_t]
        k32.VirtualQuery.restype = ctypes.c_size_t
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL

        h = k32.OpenFileMappingW(file_map_read, False, name)
        if not h:
            return None
        try:
            view = k32.MapViewOfFile(h, file_map_read, 0, 0, 0)
            if not view:
                return None
            try:
                mbi = _MBI()
                if not k32.VirtualQuery(view, ctypes.byref(mbi), ctypes.sizeof(mbi)):
                    return None
                size = int(mbi.RegionSize)
                if size <= 0 or size > _MAX_SECTION_BYTES:
                    return None
                return ctypes.string_at(view, size)
            finally:
                k32.UnmapViewOfFile(view)
        finally:
            k32.CloseHandle(h)
    except Exception:  # noqa: BLE001 - never raise
        return None


def read_commit_log_metadata(
    section_name: str,
    *,
    byte_reader: Optional[Callable[[str], Optional[bytes]]] = None,
) -> Optional[CommitLogMetadataInfo]:
    """The decoded metadata of ``section_name``, or None. Never raises, never writes.

    LCM writes the section under a mutex we do not take, so a read can be torn:
    the answer is trusted only when ``_AGREEING_READS`` successive reads give the
    same bytes (up to ``_READ_ATTEMPTS`` tries), and then only if every byte
    decodes.
    ``byte_reader(name)`` is injectable for tests.
    """
    try:
        read = byte_reader or read_section_bytes
        previous: Optional[bytes] = None
        agreeing = 0
        for _ in range(_READ_ATTEMPTS):
            current = read(section_name)
            if current is None:
                return None
            agreeing = agreeing + 1 if current == previous else 1
            if agreeing >= _AGREEING_READS:
                return decode_commit_log_metadata(current)
            previous = current
        return None
    except Exception:  # noqa: BLE001
        return None
