"""Run python tests/resource_audit.py with MinGW gcc, nm and objdump.
Report only. Private compile, no link, no edits to the existing build.
The named allocation subtotal excludes other globals, alignment, kernel
internals and runtime. Frame sizes are not task stack high-water marks.
FP scan covers application object instructions and common helper references
only, not libraries, kernel, vendor code, inline data or ARM instructions.
"""
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import sys

ROOT = Path(__file__).resolve().parents[1]
FW = ROOT / "firmware"
FLAGS = ["-O2", "-std=c11", "-fstack-usage", "-I", str(FW)]
RTOS = ["-DRTOS", "-I", str(ROOT/"vendor/include"), "-I", str(ROOT/"vendor/win")]
MODULES = "main acquisition ring_buffer anomaly calibration classifier dsp statistics uart".split()
# Deliberate tentative definitions in a separate, never-linked probe.
# GCC -fcommon encodes each byte count in the COMMON symbol value.
PROBE = r"""
#include "main.c"
#define COUNT(name, expr) unsigned char audit_##name[(expr)]
COUNT(dma, sizeof dma);
COUNT(capture_ring, sizeof ring);
COUNT(tx_ring, sizeof tx);
COUNT(stats, sizeof stats);
COUNT(app_stacks, sizeof stacks);
COUNT(app_controls, sizeof control);
COUNT(idle_stack, configMINIMAL_STACK_SIZE * sizeof(StackType_t));
COUNT(idle_control, sizeof(StaticTask_t));
"""
FP = re.compile(r"^(?:f(?!s$)|v?\w*(?:ss|sd|ps|pd|ph|sh)$|v?(?:cvt|comis|ucomis|mxcsr|ldmxcsr|stmxcsr|bf16))")
HELPER = re.compile(r"\b_+(?:add|sub|mul|div|neg|cmp|eq|ne|lt|le|ge|gt|unord|extend|trunc|fix|float)\w*(?:sf|df|xf|tf)\w*\b")


def scan(disassembly, undefined):
    hits = []
    for line in disassembly.splitlines():
        match = re.match(r"^\s*[\da-fA-F]+:\s+([a-zA-Z][\w.]*)", line)
        if not match:
            continue
        op = match[1].lower()
        if op in ("push", "pushf", "popf", "movs", "movsl", "movsw", "movsb",
                  "movsd", "stosd", "lodsd", "cmpsd", "cmps", "bswap", "sh"):
            if not re.search(r"[xyz]mm\d", line):
                continue
        if FP.match(op):
            hits.append(line.strip())
    hits.extend(line.strip() for line in undefined.splitlines() if HELPER.search(line))
    return hits


def audit(folder):
    def run(*args):
        return subprocess.check_output(args, cwd=folder, text=True, errors="replace")
    target = run("gcc", "-dumpmachine").strip()
    print(run("gcc", "--version").splitlines()[0], target)
    if not re.match(r"^(i[3-6]86|x86_64|mingw32)", target):
        raise ValueError("This instruction screen is for x86 only")
    print("Application flags: -O2 -std=c11 -fstack-usage, main.c with -DRTOS")
    (folder/"probe.c").write_text(PROBE, encoding="ascii")
    run("gcc", *FLAGS, *RTOS, "-fcommon", "-c", "probe.c", "-o", "probe.o")
    sizes = {}
    for line in run("nm", "probe.o").splitlines():
        m = re.fullmatch(r"\s*([0-9a-fA-F]+)\s+C\s+_?audit_(\w+)\s*", line)
        if m:
            sizes[m[2]] = int(m[1], 16)
    if len(sizes) != 8:
        raise ValueError(f"Expected 8 layout symbols, found {sizes}")
    for name, n in sorted(sizes.items()):
        print(f"{name:20} {n:6} bytes")
    print(f"Named subtotal only  {sum(sizes.values()):6} bytes (one idle task)")
    frames, hits = [], []
    for mod in MODULES:
        obj = mod+".o"
        run("gcc", *FLAGS, *(RTOS if mod=="main" else []), "-c", str(FW/(mod+".c")), "-o", obj)
        dis = run("objdump", "-d", "--no-show-raw-insn", obj)
        if not re.search(r"^\s*[0-9a-fA-F]+:\s+\w", dis, re.M):
            raise ValueError(f"No instructions decoded for {obj}")
        hits.extend((mod, s) for s in scan(dis, run("nm", "-u", obj)))
        su = folder/(mod+".su")
        if not su.exists() or not su.stat().st_size:
            raise ValueError(f"Missing stack-usage data for {mod}")
        for line in su.read_text(errors="replace").splitlines():
            where, amount, kind = line.rsplit("\t", 2)
            frames.append((int(amount), mod, where.rsplit(":",1)[-1], kind))
    print("Compiler frame estimates in bytes (individual functions, no callees)")
    for amount, mod, fn, kind in sorted(frames, reverse=True):
        print(f"{mod:14} {fn:30} {amount:5} {kind}")
    print(f"x86 FP or SIMD candidates (moves alone do not imply FP math): {len(hits)} in {len(MODULES)} application objects")
    for mod, line in hits[:30]:
        print(mod, line)
    if len(hits)>30:
        print("Only the first 30 candidates shown.")
    print("Host estimates only. No target RAM, stack or floating-point certification.")


if __name__ == "__main__":
    try:
        with TemporaryDirectory(prefix="hp_audit_") as tmp:
            audit(Path(tmp))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
