"""Black-box input and EOF regression for the original HemoPulse host detector.

Run from the repository root: python tests/dma_boundaries.py
Use --exe build/rtos.exe for a separate run of the Windows RTOS replay.
Each case is a new process. Only a private temporary input under build/ is used.
No real-time, interrupt, DMA-overwrite or memory-ordering guarantees are tested.

Proposed input policy (separate from the contest's throughput requirements):
* Partial 4-byte pairs, EOF mid-pulse, or samples outside 0..4095 must never
  publish S/P/H. Allow preflight rejection (exit 2, no UART) or a terminal
  nonzero-flag F with zero queue losses, exit 0 or 1. Out-of-range samples
  must identify the affected channel if F is used. No new flag bit is assumed.
* Valid 12-bit rails use the existing ZFAIL/SFAIL contract and must emit F.
* A completed prefix may already have been sent. An incomplete pulse or rail hit may be
  omitted or flagged UNKNOWN, but never emitted as an accepted cell.
* Clean fixtures use the original 2-sample filter and exact Q16.16 features.
Exit 0: checks pass. Exit 1: observed regression. Exit 2: setup/launch error.
"""
import argparse
import binascii
from collections import Counter
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PAIR = struct.Struct("<HH")
QUIET = PAIR.pack(512, 512)
HIGH = PAIR.pack(1952, 1448)
WIDTH = 20
FIRST = 30
BOUNDARIES = (256, 512, 4096)  # half, full ping-pong buffer, host batch
FIELDS = {"E": 8, "S": 11, "P": 1, "H": 3, "F": 3}


class Case(NamedTuple):
    name: str
    data: bytes
    starts: tuple
    kind: str = "clean"
    channel_bit: int = 0
    unknown_at: int = -1


def waveform(length, starts):
    data = bytearray(QUIET * length)
    for t in starts:
        if not 0 <= t <= length - WIDTH:
            raise ValueError("invalid fixture")
        data[4*t:4*(t+WIDTH)] = HIGH * WIDTH
    return bytes(data)


def cases():
    for boundary in BOUNDARIES:
        for n in (boundary-1, boundary, boundary+1):
            # Two quiet pairs after the high part let the moving average release.
            starts = (FIRST, n-WIDTH-2)
            clean = waveform(n, starts)
            yield Case(f"clean/{n}", clean, starts)
            for k in (1, 2, 3):
                yield Case(f"tail{k}/{n}", clean + QUIET[:k], starts, "partial-pair")
            # Exactly ten high samples remain, with no observed falling edge.
            prefix = waveform(n-10, (FIRST,))
            yield Case(f"active/{n}", prefix + HIGH*10, (FIRST,), "active-eof",
                       unknown_at=n-10)

        # The final pulse ends at, straddles, or begins at the boundary.
        for offset in (-WIDTH, -10, -1, 0, 1):
            starts = (FIRST, boundary+offset)
            yield Case(f"edge/{boundary}/{offset:+}", waveform(boundary+64, starts),
                       starts, "edge")

    # Inject into the first pair of the second half, after one complete RBC.
    for ch in (0, 1):
        for value in (0, 4095, 4096, 40000, 65535):
            data = bytearray(waveform(320, (FIRST,)))
            struct.pack_into("<H", data, 4*256 + 2*ch, value)
            kind = "rail" if value <= 4095 else "bad-adc"
            yield Case(f"ch{ch+1}/{value}", bytes(data), (FIRST,), kind, 1 << ch,
                       unknown_at=256 if kind == "rail" else -1)


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def decode(data):
    frames = []
    for seq, line in enumerate(data.splitlines()):
        raw, star, crc = line.partition(b"*")
        require(star and crc.upper() == b"%04X" % binascii.crc_hqx(raw, 0xffff),
                f"bad CRC at frame {seq}")
        number, tag, *fields = raw.decode("ascii").split(",")
        require(number == str(seq), f"bad sequence at frame {seq}")
        require(len(fields) == FIELDS.get(tag), f"bad frame type/length at {seq}")
        frames.append((tag, tuple(map(int, fields))))
    return frames


def rbc(t):
    # 90 fL, scatter 58.5, area 360, filtered width 21 samples (4.2 us).
    return ("E", (t, 1, 98, 5898240, 3833856, 23592960, 275251, 0))


def check_valid(case, frames, rc):
    require(rc == 0, f"exit {rc}")
    n = len(case.starts)
    require(len(frames) == n + 3, f"expected {n} E frames and S/P/H")
    for i, t in enumerate(case.starts):
        require(frames[i] == rbc(t), f"event {i} expected {rbc(t)}, got {frames[i]}")
    tag, s = frames[n]
    require(tag == "S", "missing valid summary")
    require(1 <= s[1] <= n, f"unexpected capture peak {s[1]}")
    require(s == (0, s[1], 0, n, 0, n, 0, n, 5898240, 0, 0),
            f"incorrect summary {s}")
    require(frames[n+1:] == [("P", (0,)), ("H", (0, 90, n))],
            "incorrect corrected count or histogram")


def check_invalid(case, frames, rc):
    if not frames and rc == 2 and case.kind != "rail":
        return  # explicit whole-file rejection before any frame
    require(rc in (0, 1), f"unexpected exit {rc}")
    aggregates = [tag for tag, _ in frames if tag in ("S", "P", "H")]
    require(not aggregates, "published " + "/".join(aggregates))
    require(frames and frames[-1][0] == "F", "missing terminal F")
    flags, depth, lost = frames[-1][1]
    require(flags > 0 and not (flags & 512) and lost == 0 and 0 <= depth <= 128,
            f"invalid F {frames[-1][1]}")
    if case.channel_bit:
        require((flags & 3) == case.channel_bit, f"wrong channel flags {flags}")
    prefix = [rbc(t) for t in case.starts]
    sent = frames[:-1]
    if case.unknown_at >= 0 and sent and sent[-1][0] == "E":
        t, kind = sent[-1][1][:2]
        if t == case.unknown_at and kind == 0:
            sent = sent[:-1]
    require(sent == prefix[:len(sent)], "unexpected, duplicate, or incomplete event")


def main():
    parser = argparse.ArgumentParser(description="HemoPulse input and EOF checks")
    parser.add_argument("--exe", type=Path, default=Path("build/host.exe"),
                        help="executable path relative to the project root or absolute")
    args = parser.parse_args()
    exe = ROOT / args.exe
    if not exe.is_file():
        parser.error(f"Missing {exe}. Build the project first.")
    total, passed = Counter(), Counter()
    with TemporaryDirectory(prefix="dma_boundaries_", dir=BUILD) as directory:
        path = Path(directory) / "pairs.bin"
        for case in cases():
            total[case.kind] += 1
            path.write_bytes(case.data)
            try:
                p = subprocess.run([str(exe), str(path)], cwd=ROOT, capture_output=True,
                                   timeout=15, stdin=subprocess.DEVNULL)
                frames = decode(p.stdout)
                if case.kind in ("clean", "edge"):
                    check_valid(case, frames, p.returncode)
                else:
                    check_invalid(case, frames, p.returncode)
                passed[case.kind] += 1
            except subprocess.TimeoutExpired:
                print(f"FAIL {case.name:20} timeout")
            except ValueError as exc:
                print(f"FAIL {case.name:20} exit={p.returncode} {exc}")
    print("\nGroup            Passed/Total")
    for group, count in total.items():
        print(f"{group:16} {passed[group]:3}/{count}")
    print(f"Overall          {sum(passed.values()):3}/{sum(total.values())}")
    return int(passed != total)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except OSError as exc:
        print(f"Setup/launch error: {exc}", file=sys.stderr)
        raise SystemExit(2)
