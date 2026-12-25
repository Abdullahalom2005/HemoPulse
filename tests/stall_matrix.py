"""Run with python tests/stall_matrix.py (Python 3.10+, GCC, no dependencies).

Exercise the default host pipeline with deterministic consumer pauses. Each
case starts in a fresh process. No scheduling, DMA or wall-clock claims.
This does not test publish/consume memory ordering, concurrent completion,
or the EOF path in Pulse_ISR_Task.
The temporary driver includes main.c once so it can observe the private TX
queue without exporting hooks or modifying the normal build. Uses the
existing STALL_TEST guard. The final UART output and exit are production code.
"""
import binascii
from collections import Counter
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CAPACITY = 128
REFILL = 17
LOSS = 512
SOURCES = "acquisition ring_buffer dsp calibration classifier statistics anomaly uart"

DRIVER = r"""
#define STALL_TEST
#include "main.c"
#include <assert.h>

_Static_assert(HP_CAPACITY == 128, "Review the boundary tests");
_Static_assert(UINT_MAX == 0xffffffffu, "Expected 32-bit unsigned counters");

/* A 20-sample rectangular RBC every 250 sample pairs, as in stall.c.
   Unique timestamps expose reordering. Vary heights to detect stale payloads. */
static void feed(unsigned id) {
    for (unsigned j = 0; j < 250; ++j) {
        Sample x = {512, 512};
        if (j >= 30 && j < 50) {
            x.z += 16 * (88 + id % 5);
            x.s += 936;
        }
        capture(x);
    }
    assert(!active && !fault);
}

int main(int argc, char **argv) {
    assert(argc == 6);
    unsigned pause_tx = (unsigned)atoi(argv[1]);
    unsigned n = (unsigned)atoi(argv[2]);
    unsigned rollover = (unsigned)atoi(argv[3]);
    unsigned refill = (unsigned)atoi(argv[4]);
    unsigned extra = (unsigned)atoi(argv[5]);
    /* Empty at slot 64, then cross both the physical end and UINT_MAX. */
    unsigned start = rollover ? UINT_MAX - 63u : 0u;
    in = out = put = get = start;

    for (unsigned i = 0; i < n; ++i) {
        feed(i);
        if (pause_tx) Classify_Task(NULL);
        unsigned sent = i + 1;
        unsigned held = sent > HP_CAPACITY ? HP_CAPACITY : sent;
        assert(in - out == (pause_tx ? 0u : held));
        assert(put - get == (pause_tx ? held : 0u));
        assert(lost == (pause_tx ? 0u : sent - held));
        assert(txlost == (pause_tx ? sent - held : 0u));
        assert(stats.total == (pause_tx ? sent : 0u));
    }
    unsigned kept = n > HP_CAPACITY ? HP_CAPACITY : n;
    unsigned dropped = n - kept;
    assert(peak == (pause_tx ? 1u : kept));
    if (!pause_tx) {
        for (unsigned i = 0; i < kept; ++i)
            assert(ring[(out+i) % HP_CAPACITY].start == 250*i + 30);
        Classify_Task(NULL);
    }
    assert(in == out && put-get == kept);
    for (unsigned i = 0; i < kept; ++i)
        assert(tx[(get+i) % HP_CAPACITY].t == 250*i + 30);
    /* Mixed loss: classify IDs 130..132 while TX still holds IDs 0..127. */
    for (unsigned i = 0; i < extra; ++i) {
        feed(n+i);
        Classify_Task(NULL);
        assert(in == out && put-get == HP_CAPACITY);
        assert(lost == 2 && txlost == i+1);
    }
    Telemetry_Task(NULL);
    assert(get == put);

    /* Resume both consumers. Dropped events must never reappear.
       Keep the original loss counters through finalization. */
    for (unsigned i = 0; i < refill; ++i) {
        feed(n+i);
        Classify_Task(NULL);
    }
    assert(in == out && put-get == refill);
    assert(lost == (pause_tx ? 0u : dropped));
    assert(txlost == (pause_tx ? dropped : extra));
    assert(stats.total == n + extra + refill - lost);
    assert(stats.count[0] == stats.total && stats.count[1] == 0);
    assert(in == start + stats.total && put == start + kept + refill);
    fprintf(stderr, "%u %u %u %u\n", lost, txlost, peak, stats.total);
    done = 1;
    Classify_Task(NULL);
    assert(finished);
    Telemetry_Task(NULL);  /* drains refill, emits S/P/H or F, exits */
    return 99;
}
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def decode(data):
    frames = []
    for seq, line in enumerate(data.splitlines()):
        raw, star, crc = line.partition(b"*")
        expected = b"%04X" % binascii.crc_hqx(raw, 0xffff)
        require(star and crc == expected, f"CRC error at frame {seq}")
        number, tag, *fields = raw.decode("ascii").split(",")
        require(number == str(seq), f"sequence error at frame {seq}")
        frames.append((tag, tuple(map(int, fields))))
    return frames


def check(exe, mode, n, rollover):
    pause_tx = mode == "telemetry"
    extra, refill = (3, 0) if mode == "mixed" else (0, REFILL)
    result = subprocess.run([str(exe), str(int(pause_tx)), str(n),
                             str(int(rollover)), str(refill), str(extra)],
                            capture_output=True, timeout=10)
    drops = max(0, n - CAPACITY)
    cap_loss, tx_loss = (0, drops) if pause_tx else (drops, 0)
    peak = 1 if pause_tx else min(n, CAPACITY)
    classified = n + refill - cap_loss
    if mode == "mixed":
        cap_loss, tx_loss, peak, classified = 2, 3, 128, 131
        drops = cap_loss + tx_loss
    diagnostic = result.stderr.decode(errors="replace").strip()
    require(result.returncode == int(bool(drops)),
            f"unexpected exit {result.returncode}: {diagnostic}")
    require(diagnostic == f"{cap_loss} {tx_loss} {peak} {classified}",
            f"unexpected counter report: {diagnostic}")

    frames = decode(result.stdout)
    ids = list(range(min(n, CAPACITY))) + list(range(n, n + refill))
    require(len(frames) > len(ids), "missing events or trailer")
    for pos, event_id in enumerate(ids):
        tag, fields = frames[pos]
        require(tag == "E" and len(fields) == 8, f"missing E at {pos}")
        k = event_id % 5
        h = (88 + k) << 16
        expected = (250 * event_id + 30, 1, 98, h, 3833856, 4 * h, 275251, 0)
        require(fields == expected, f"FIFO/payload {pos}: {fields} != {expected}")

    trailer = frames[len(ids):]
    if drops:
        # No S, corrected P or histogram H may appear anywhere after a loss.
        require(trailer == [("F", (LOSS, peak, drops))],
                f"expected only F with LOSS, received {trailer[:3]}")
    else:
        tag, summary = trailer[0]
        require(tag == "S" and len(summary) == 11 and
                summary[:8] == (0, peak, 0, classified, 0, classified, 0, classified),
                f"invalid valid-run summary: {trailer[0]}")
        bins = Counter(88 + i % 5 for i in ids)
        expected = [("P", (0,))] + [("H", (0, k, bins[k])) for k in sorted(bins)]
        require(trailer[1:] == expected, "invalid corrected platelet count or histogram")
    return f"{peak:4} {cap_loss:8} {tx_loss:7} {classified:10} {len(ids):7} {trailer[0][0]:>5}"


def main():
    failures = 0
    with tempfile.TemporaryDirectory(prefix="hemopulse_stall_") as temp:
        exe = Path(temp) / "stall_matrix.exe"
        # main.c is included by the driver. Never compile it a second time.
        subprocess.run(["gcc", "-O2", "-std=c11", "-Ifirmware", "-UNDEBUG",
                        "-x", "c", "-", *(f"firmware/{s}.c" for s in SOURCES.split()),
                        "-o", str(exe)], cwd=ROOT, input=DRIVER.encode("ascii"),
                       check=True, timeout=90)
        print("Paused      Start     N peak cap_loss tx_loss classified emitted frame")
        cases = [(mode, n, wrap) for mode in ("classifier", "telemetry")
                 for wrap in (False, True) for n in (127, 128, 129, 200)]
        cases.extend(("mixed", 130, wrap) for wrap in (False, True))
        for mode, n, rollover in cases:
            start = "wrap" if rollover else "zero"
            prefix = f"{mode:11} {start:5} {n:5}"
            try:
                print(prefix, check(exe, mode, n, rollover), "PASS")
            except (ValueError, subprocess.TimeoutExpired) as exc:
                failures += 1
                print(prefix, "FAIL", exc)
    total = len(cases)
    print(f"{total - failures}/{total} passed. Boundary cases include {REFILL} post-stall events.")
    return int(failures != 0)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"Build or launch error: {exc}", file=sys.stderr)
        raise SystemExit(2)
