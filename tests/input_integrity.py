"""Supplement dma_boundaries.py in the same tests directory. Run from repo root.
Proposed fail-stop policy: retain every completed event, discard any incomplete
pulse, report one F with INPUT_ERROR (bit 14, value 16384), exit 1. No S/P/H.
A well-formed one-pair quiet input is valid. No timing or RTOS claims.
"""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from dma_boundaries import BUILD, ROOT, HIGH, QUIET, PAIR, cases, decode, rbc, waveform

INPUT_ERROR = 16384


def fixtures():
    for c in cases():
        if c.kind in ("partial-pair", "active-eof", "bad-adc"):
            yield c.name, c.data, c.starts, c.channel_bit
    yield "empty", b"", (), 0
    for size in (1, 2, 3):
        yield f"fragment/{size}", QUIET[:size], (), 0
    for t in (0, 255, 256, 257, 511, 512, 513, 4095, 4096, 4097):
        prefix = (30,) if t else ()
        for ch in (0, 1):
            for value in (4096, 40000, 65535):
                for mid in ((False, True) if t else (False,)):
                    starts = prefix + ((t-10,) if mid else ()) + (t+100,)
                    data = bytearray(waveform(t+160, starts))
                    pair = [1952, 1448] if mid else [512, 512]
                    pair[ch] = value
                    PAIR.pack_into(data, t*4, *pair)
                    yield f"adc/{t}/{ch}/{value}/mid={mid}", data, prefix, 1 << ch
    yield "both-invalid", waveform(100, (30,)) + PAIR.pack(4096, 65535), (30,), 3
    for n in (4096, 4352, 8192):
        prefix = (30, 4090, n-80) if n == 8192 else (30, n-80)
        data = waveform(n, prefix)
        yield f"late-tail/{n}", data + QUIET[:3], prefix, 0
        yield f"late-active/{n}", data + HIGH*10, prefix, 0
        yield f"late-adc/{n}", data + PAIR.pack(40000, 512), prefix, 1
    flat = waveform(8192, (30, 8112))
    yield "flat-tail", flat + QUIET[:3], (30, 8112), 3
    yield "flat-active", flat + HIGH*10, (30, 8112), 3
    yield "flat-adc", flat + PAIR.pack(40000, 512), (30, 8112), 3
    yield "one-quiet-pair", QUIET, (), None


def check(proc, starts, bits):
    frames = decode(proc.stdout)
    if bits is None:
        if proc.returncode or frames != [("S", (0,)*11), ("P", (0,))]:
            raise ValueError("quiet input failed")
        return
    expected = [rbc(t) for t in starts]
    if proc.returncode != 1 or not frames or frames[-1][0] != "F":
        raise ValueError(f"exit={proc.returncode}, expected exit 1 and terminal F")
    if frames[:-1] != expected:
        raise ValueError("completed prefix differs or extra frames present")
    flags, depth, lost = frames[-1][1]
    if flags != INPUT_ERROR | bits or lost or not (int(bool(starts)) <= depth <= len(starts)):
        raise ValueError(f"unexpected F {frames[-1][1]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=Path("build/host.exe"))
    exe = ROOT / parser.parse_args().exe
    if not exe.is_file():
        parser.error(f"missing executable {exe}")
    passed = 0
    with TemporaryDirectory(dir=BUILD, prefix="integrity_") as folder:
        path = Path(folder) / "stream.bin"
        for total, (name, data, starts, bits) in enumerate(fixtures(), 1):
            path.write_bytes(data)
            try:
                proc = subprocess.run([str(exe), str(path)], cwd=ROOT,
                                      capture_output=True, timeout=15)
                check(proc, starts, bits)
                passed += 1
            except (ValueError, subprocess.TimeoutExpired) as exc:
                print(f"FAIL {name} {exc}")
    print(f"{passed}/{total} input integrity checks passed")
    return int(passed != total)


if __name__ == "__main__":
    raise SystemExit(main())
