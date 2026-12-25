"""Check event integrity at specified sample spacings using dma_boundaries.py.

Run python tests/dma_cadence.py from the repo root for host and Win32 RTOS.
Repeat --exe to select binaries. Each replay is a fresh process.
Rates describe the input at 5 million pairs/s. The process timeout is a
hang guard only. This cannot verify DMA ownership, interrupts, latency,
memory ordering, CPU load or real-time throughput.
"""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from dma_boundaries import BUILD, ROOT, WIDTH, Case, check_valid, decode, waveform

HALF = 256
CAPACITY = 128


def streams():
    # 1 second sustained, 100 ms burst, and a phase-shifted burst ending
    # on a full buffer with the last filtered release on the final pair.
    for name, pairs, spacing, phase in (
        ("10k-1s", 5_000_000, 500, 30),
        ("20k-100ms", 500_000, 250, 30),
        ("20k-exact-eof", 512_000, 250, 228),
    ):
        yield name, pairs, tuple(range(phase, pairs, spacing))
    # Keep the same detector state across both rate transitions.
    starts = (tuple(range(30, 500_000, 500)) +
              tuple(range(500_030, 1_000_000, 250)) +
              tuple(range(1_000_030, 1_500_000, 500)))
    yield "10k-20k-10k", 1_500_000, starts


def run(exe, path, case, timeout):
    proc = subprocess.run([str(exe), str(path)], cwd=ROOT,
                          stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=timeout)
    frames = decode(proc.stdout)
    if frames and frames[-1][0] == "F":
        raise ValueError(f"exit {proc.returncode}, terminal {frames[-1]}")
    check_valid(case, frames, proc.returncode)
    peak = frames[-3][1][1]
    if peak > CAPACITY:
        raise ValueError(f"reported peak {peak} exceeds {CAPACITY}")
    return peak


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", action="append", type=Path)
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args()
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    exes = [(ROOT / p).resolve() for p in
            (args.exe or [BUILD / "host.exe", BUILD / "rtos.exe"])]
    for exe in exes:
        if not exe.is_file():
            parser.error(f"missing executable {exe}")
    passed = total = 0
    print("binary          stream           pulses full_halves tail crossing peak result")
    with TemporaryDirectory(dir=BUILD, prefix="cadence_") as folder:
        path = Path(folder) / "pairs.bin"
        for name, pairs, starts in streams():
            case = Case(name, waveform(pairs, starts), starts)
            path.write_bytes(case.data)
            full, tail = divmod(pairs, HALF)
            # Includes pulses whose two-sample filter releases in the next half.
            crossing = sum(t // HALF != (t + WIDTH + 1) // HALF for t in starts)
            for exe in exes:
                total += 1
                label = (f"{exe.name:15} {name:16} {len(starts):6} "
                         f"{full:11} {tail:4} {crossing:8}")
                try:
                    peak = run(exe, path, case, args.timeout)
                except subprocess.TimeoutExpired:
                    print(f"{label}    - FAIL timeout after {args.timeout}s")
                except ValueError as err:
                    print(f"{label}    - FAIL {err}")
                else:
                    passed += 1
                    print(f"{label} {peak:4} PASS")
    print(f"{passed}/{total} replays passed")
    return int(passed != total)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except OSError as error:
        print(f"Setup or launch failure: {error}", file=sys.stderr)
        sys.exit(2)
