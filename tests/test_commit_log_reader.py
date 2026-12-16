# -*- coding: utf-8 -*-
"""Tests for server/commit_log_reader.py and the D4 clear rule built on it (T026).

The byte samples are built by hand from the protobuf-net layout documented in
the module (and in liblcm CommitLogMetadata.cs). The live test
(test_commit_log_reader_live.py) checks the decoder against real LCM.
"""
import struct
import sys
import uuid

import pytest

from flextoolsmcp.server import commit_log_reader as clr
from flextoolsmcp.server import project_queue as pq

G1 = "04030201-0605-0807-090a-0b0c0d0e0f10"  # .NET bytes 01 02 ... 10
G2 = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"

# Whole message by hand: current=3; one peer (G1, gen 5, pid 300); master G1.
HAND_GUID = "09" + "0102030405060708" + "11" + "090a0b0c0d0e0f10"
HAND_PEER = "0805" + "10ac02"
HAND_ENTRY = "0a12" + HAND_GUID + "1205" + HAND_PEER
HAND_BODY = "0803" + "321b" + HAND_ENTRY + "3a12" + HAND_GUID
HAND = bytes.fromhex("0a33" + HAND_BODY)


def v(n):
    n &= 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def ld(num, payload):
    return v(num << 3 | 2) + v(len(payload)) + payload


def vi(num, n):
    return v(num << 3) + v(n)


def guid_msg(text):
    lo, hi = struct.unpack("<QQ", uuid.UUID(text).bytes_le)
    out = b""
    if lo:
        out += v(1 << 3 | 1) + struct.pack("<Q", lo)
    if hi:
        out += v(2 << 3 | 1) + struct.pack("<Q", hi)
    return out


def message(cur=0, file=0, off=0, length=0, pad=0, peers=(), master=None):
    body = b""
    for num, val in ((1, cur), (2, file), (3, off), (4, length), (5, pad)):
        if val:  # protobuf leaves zero out
            body += vi(num, val)
    for guid, pid, gen in peers:
        peer = (vi(1, gen) if gen else b"") + (vi(2, pid) if pid else b"")
        body += ld(6, ld(1, guid_msg(guid)) + ld(2, peer))
    if master:
        body += ld(7, guid_msg(master))
    return b"\x0a" + v(len(body)) + body


def section(msg, size=4096):
    return msg + b"\x00" * (size - len(msg))


def test_hand_built_message_decodes():
    got = clr.decode_commit_log_metadata(section(HAND))
    assert got.current_generation == 3 and got.file_generation == 0
    assert got.master == G1
    assert [(p.guid, p.pid, p.generation) for p in got.peers] == [(G1, 300, 5)]
    assert got.pids == [300]
    assert message(cur=3, peers=[(G1, 300, 5)], master=G1) == HAND


def test_all_fields_negative_and_zero_values():
    msg = message(cur=7, file=6, off=100, length=8041, pad=12,
                  peers=[(G1, 4242, 0), (G2, 17, 9)], master=G2)
    got = clr.decode_commit_log_metadata(section(msg))
    assert (got.current_generation, got.file_generation, got.log_offset,
            got.log_length, got.padding) == (7, 6, 100, 8041, 12)
    assert [(p.guid, p.pid, p.generation) for p in got.peers] == [(G1, 4242, 0), (G2, 17, 9)]
    # A zero generation is absent on the wire and still decodes as 0; so does a
    # Master that was never set (nothing written for field 7).
    empty_master = clr.decode_commit_log_metadata(section(message(cur=1, peers=[(G1, 9, 0)])))
    assert empty_master.master == "00000000-0000-0000-0000-000000000000"
    assert empty_master.peers[0].generation == 0
    # An int32 negative is ten bytes of varint.
    neg = clr.decode_commit_log_metadata(section(message(peers=[(G1, -1, 0)])))
    assert neg is not None and neg.peers[0].pid == -1


def test_stale_bytes_after_the_message_are_ignored():
    stale = HAND + bytes.fromhex("0a0b0c0d") + b"\x00" * 100
    got = clr.decode_commit_log_metadata(stale)
    assert got is not None and got.pids == [300]


def test_no_peers_decodes_to_an_empty_list():
    got = clr.decode_commit_log_metadata(section(message(cur=2)))
    assert got.peers == [] and got.current_generation == 2


@pytest.mark.parametrize("data", [
    b"",
    b"\x00" * 4096,                                    # zeroed section
    b"\x0a\x00" + b"\x00" * 50,                        # empty message
    b"\x08\x01",                                       # wrong first key
    b"\x0a",                                           # key without length
    b"\x0a\xff",                                       # length varint cut off
    b"\x0a\x80\x80\x80\x80\x80\x80\x80\x80\x80\x80\x01",  # varint too long
    HAND[:-1],                                         # length overruns the data
    HAND[:20],
    b"\x0a\x05\x08\x01\x08\x02\x00",                   # field 1 twice (+ a stray byte)
    b"\x0a\x02\x78\x01",                               # unknown field 15
    b"\x0a\x02\x0d\x01",                               # field 1 with wire type 5
    b"\x0a\x03\x0b\x08\x01",                           # group start
    b"\x0a\x02\x40\x01",                               # field 8 (unknown)
    b"\x0a\x03\x32\x01\x00",                           # entry whose body overruns
])
def test_bytes_that_do_not_decode_give_none(data):
    assert clr.decode_commit_log_metadata(data) is None


def test_an_entry_with_only_a_default_peer_is_legal():
    # {6: {2: <empty peer>}}: key and peer both default (zero Guid, pid 0).
    got = clr.decode_commit_log_metadata(b"\x0a\x04\x32\x02\x12\x00")
    assert got is not None and got.peers[0].pid == 0


def test_a_bad_byte_inside_a_peer_gives_none_not_a_partial_list():
    msg = message(cur=1, peers=[(G1, 10, 1), (G2, 20, 2)])
    # Corrupt the second peer's value field number (2 -> 3) near the end.
    bad = bytearray(msg)
    idx = msg.rindex(b"\x12\x04\x08\x02\x10\x14") + 2
    bad[idx] = 0x18  # field 3 varint: unknown inside CommitLogPeer
    assert clr.decode_commit_log_metadata(bytes(bad)) is None


def test_int32_out_of_range_is_none():
    assert clr.decode_commit_log_metadata(message(peers=[(G1, 1 << 40, 0)])) is None


def test_never_raises_on_arbitrary_input():
    import random
    rnd = random.Random(7)
    for _ in range(300):
        data = bytes(rnd.getrandbits(8) for _ in range(rnd.randint(0, 80)))
        clr.decode_commit_log_metadata(data)
        mutated = bytearray(HAND)
        mutated[rnd.randrange(len(mutated))] = rnd.getrandbits(8)
        clr.decode_commit_log_metadata(bytes(mutated))


def test_read_needs_three_agreeing_reads():
    # two equal reads after a torn one are still not enough (C-P2a)
    flip = iter([section(HAND), section(HAND), section(message(cur=9))] * 3)
    assert clr.read_commit_log_metadata("x", byte_reader=lambda n: next(flip)) is None
    seq = [section(message(cur=1, peers=[(G1, 1, 0)])), section(HAND), section(HAND), section(HAND)]
    got = clr.read_commit_log_metadata("x", byte_reader=lambda n: seq.pop(0))
    assert got.current_generation == 3  # the torn first read was not trusted
    flip = iter([section(HAND), section(message(cur=9))] * 5)
    assert clr.read_commit_log_metadata("x", byte_reader=lambda n: next(flip)) is None
    assert clr.read_commit_log_metadata("x", byte_reader=lambda n: None) is None

    def boom(_):
        raise RuntimeError("x")
    assert clr.read_commit_log_metadata("x", byte_reader=boom) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shared memory")
def test_a_missing_section_reads_as_none_on_windows():
    assert clr.read_section_bytes("paq-no-such-section-{}".format(uuid.uuid4().hex)) is None
    assert clr.read_commit_log_metadata("paq-no-such-section-" + uuid.uuid4().hex) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Windows shared memory")
def test_reads_a_section_made_in_this_process():
    """A section we create ourselves is read back (and read-only access suffices)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileMappingW.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD,
                                     wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR]
    k.CreateFileMappingW.restype = wintypes.HANDLE
    k.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                wintypes.DWORD, ctypes.c_size_t]
    k.MapViewOfFile.restype = ctypes.c_void_p
    name = "paq-clr-{}_CommitLogMetadata".format(uuid.uuid4().hex[:8])
    h = k.CreateFileMappingW(ctypes.c_void_p(-1).value, None, 0x04, 0, 4096, name)
    assert h
    try:
        view = k.MapViewOfFile(h, 0x0002, 0, 0, 0)
        ctypes.memmove(view, HAND, len(HAND))
        got = clr.read_commit_log_metadata(name)
        assert got is not None and got.pids == [300] and got.master == G1
        k.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
        k.UnmapViewOfFile(view)
    finally:
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle(h)


# ---------------------------------------------------------------------------
# The D4 clear rule on top of it (injected metadata, hand-built bytes)
# ---------------------------------------------------------------------------

def _decide(tmp_path, peers, *, registered=(), alive=(), lock="none", meta=True):
    d = tmp_path / "proj"
    d.mkdir(exist_ok=True)
    fw = d / "P.fwdata"
    fw.write_text("x")
    data = section(message(cur=1, peers=peers, master=None)) if meta else b"\x00" * 64
    return pq.project_mutex_clear_decision(
        "P", fwdata_path=fw, open_name="P",
        section_check=lambda name: True,
        lock_holder_state=lambda p: lock,
        metadata_reader=lambda name: clr.read_commit_log_metadata(
            name, byte_reader=lambda n: data),
        reader_pids=lambda: list(registered),
        pid_alive=lambda pid: pid in alive,
    )


def test_registered_and_dead_attached_pids_do_not_block(tmp_path):
    r = _decide(tmp_path, [(G1, 100, 0), (G2, 200, 0)], registered=[100], alive=[100])
    assert r["may_clear"] is True and r["blockers"] == []
    assert r["attached_pids"] == [100, 200] and r["blocking_pids"] == []
    # dead pids alone
    assert _decide(tmp_path, [(G1, 100, 0)], alive=[])["may_clear"] is True
    # nobody listed is not "nobody attached" (C-P2b): see the test below
    assert _decide(tmp_path, [])["may_clear"] is False


def test_a_live_unregistered_pid_blocks_and_is_named(tmp_path):
    r = _decide(tmp_path, [(G1, 100, 0), (G2, 200, 0)], registered=[100], alive=[100, 200])
    assert r["may_clear"] is False
    assert r["blockers"] == [pq.BLOCKER_ATTACHED] and r["blocking_pids"] == [200]


def test_undecodable_metadata_blocks_as_unreadable(tmp_path):
    r = _decide(tmp_path, [(G1, 100, 0)], meta=False)
    assert r["blockers"] == [pq.BLOCKER_SECTION_PRESENT]
    assert r["attached_pids"] is None


def test_a_pid_whose_state_is_unknown_or_zero_counts_as_alive(tmp_path):
    def boom(pid):
        raise OSError("cannot tell")
    data = section(message(cur=1, peers=[(G1, 100, 0), (G2, 0, 0)]))
    d = tmp_path / "proj"
    d.mkdir()
    (d / "P.fwdata").write_text("x")
    r = pq.project_mutex_clear_decision(
        "P", fwdata_path=d / "P.fwdata", open_name="P", section_check=lambda n: True,
        lock_holder_state=lambda p: "none",
        metadata_reader=lambda n: clr.read_commit_log_metadata(n, byte_reader=lambda m: data),
        reader_pids=lambda: [], pid_alive=boom)
    assert r["blocking_pids"] == [100, 0]
    # pid 0 is never "dead", even if the liveness function would say so
    r = _decide(tmp_path, [(G2, 0, 0)], alive=[])
    assert r["blocking_pids"] == [0]


def test_a_present_section_that_lists_no_peer_blocks(tmp_path):
    """C-P2b: a process mid-open is not in Peers yet; nobody listed is not "nobody attached"."""
    r = _decide(tmp_path, [], registered=[], alive=[])
    assert r["may_clear"] is False
    assert r["blockers"] == [pq.BLOCKER_SECTION_PRESENT] and r["attached_pids"] is None


def test_the_other_blockers_still_apply(tmp_path):
    r = _decide(tmp_path, [(G1, 100, 0)], registered=[100], alive=[100], lock="alive")
    assert r["blockers"] == [pq.BLOCKER_LOCK_HOLDER_ALIVE]
    r = _decide(tmp_path, [(G1, 100, 0)], registered=[100], alive=[100], lock="unknown")
    assert r["blockers"] == [pq.BLOCKER_LOCK_HOLDER_UNKNOWN]
    (tmp_path / "proj" / "P.fwdata").unlink()
    r = pq.project_mutex_clear_decision(
        "P", fwdata_path=tmp_path / "proj" / "P.fwdata", open_name="P",
        section_check=lambda n: True, lock_holder_state=lambda p: "none",
        metadata_reader=lambda n: clr.read_commit_log_metadata(
            n, byte_reader=lambda m: section(message(cur=1, peers=[(G1, 100, 0)]))),
        reader_pids=lambda: [], pid_alive=lambda p: False)
    assert r["blockers"] == [pq.BLOCKER_FWDATA_MISSING]
    # an unknown section still blocks without ever reading metadata
    r = pq.project_mutex_clear_decision(
        "P", fwdata_path=tmp_path / "proj" / "P.fwdata", open_name="P",
        section_check=lambda n: None, lock_holder_state=lambda p: "none",
        metadata_reader=lambda n: pytest.fail("must not read"))
    assert pq.BLOCKER_SECTION_UNKNOWN in r["blockers"]
