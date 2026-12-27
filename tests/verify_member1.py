"""HemoPulse host regression runner. Run from project root with Python 3.10+.
Requires GCC/G++. Windows runs the FreeRTOS tests. ARM audits run when available.
Exit 0 = selected checks passed, 1 = unexpected failure, 2 = known baseline
limitation reproduced. See summary.txt for skipped groups and limitations.
"""
import argparse, hashlib, importlib.util, os, platform, re, shutil
import subprocess as sp
import sys, tempfile, time
from pathlib import Path

ROOT = Path.cwd()
WIN = sys.platform == "win32"
PY = [sys.executable, "-B"]
SCOPE = ("firmware", "vendor", "tests", "simulation", "model", "dashboard")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-arm", action="store_true", help="fail on missing ARM tools")
    args = parser.parse_args()
    if not (ROOT/"build.py").is_file():
        parser.error("Run from the HemoPulse project root")
    if not __debug__ or os.environ.get("PYTHONOPTIMIZE"):
        parser.error("Enable Python assertions and unset PYTHONOPTIMIZE")
    (ROOT/"build").mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="member1_", dir=ROOT/"build"))
    summary = out/"summary.txt"
    def report(message):
        print(message,flush=True)
        with summary.open("a",encoding="utf-8") as f:
            print(message,file=f)
    report("Evidence folder " + str(out))
    report(platform.platform()+" / Python "+platform.python_version())
    report("Host regression and emulated audits only. No board timing or SRAM certification.")
    report("Reference model only. Adaptive C++ parity and GUI checks excluded.")
    state = 0
    with tempfile.TemporaryDirectory(prefix="hp_verify_") as tmp:
        work=Path(tmp)
        def step(name,*cmd,diagnostic=False):
            log=out/(name+".log")
            print("Running",name,flush=True)
            start=time.monotonic()
            with log.open("wb") as f:
                result=sp.run(cmd,cwd=work,stdout=f,stderr=sp.STDOUT,timeout=900,
                              env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1"))
            elapsed=time.monotonic()-start
            text=log.read_text(encoding="utf-8",errors="replace")
            if result.returncode:
                if (diagnostic and result.returncode==1 and
                    text.strip().endswith("14/18 primary cases failed")):
                    report("KNOWN FAILURE  baseline_step 14/18 primary cases failed. Review log.")
                    return False
                print(text[-1300:],flush=True)
                raise RuntimeError(f"{name} exited {result.returncode}, see {log.name}")
            if name=="mmio" and "78 checks passed." not in text:
                raise RuntimeError("Expected updated 78-case MMIO suite")
            if name=="bounds" and "48 checks passed" not in text:
                raise RuntimeError("Incomplete stall suite")
            report(f"PASS  {name}  {elapsed:.1f}s")
            return True
        def test(name,*extra,tag=None):
            return step(tag or name,*PY,"tests/"+name+".py",*extra)
        def build(tag,*extra):
            step(tag,*PY,"build.py",*extra)
        try:
            for directory in SCOPE:
                shutil.copytree(ROOT/directory,work/directory,
                    ignore=shutil.ignore_patterns("__pycache__","*.pyc","*.exe","*.o",".git"))
            shutil.copyfile(ROOT/"build.py",work/"build.py")
            h=hashlib.sha256()
            for path in sorted(work.rglob("*"),key=lambda f:f.relative_to(work).as_posix()):
                if path.is_file():
                    h.update(path.relative_to(work).as_posix().encode()+b"\0")
                    h.update(path.read_bytes().replace(b"\r\n",b"\n")+b"\0")
            report("Snapshot SHA256 "+h.hexdigest())
            if (ROOT/".git").exists() and shutil.which("git"):
                report("Checkout HEAD (snapshot includes local edits) "+sp.check_output(
                    ["git","rev-parse","HEAD"],cwd=ROOT,text=True).strip())
            (work/"build").mkdir()
            (work/"results").mkdir()
            step("gcc","gcc","--version")
            step("gpp","g++","--version")
            if WIN:
                build("build_and_dsp_verify","verify")
            else:
                report("SKIP  Windows FreeRTOS, Windows build.py verify, cadence, DMA-3C, DMA-3J and three-way tests")
                common="dsp calibration classifier statistics anomaly uart".split()
                step("objects","gcc","-O2","-std=c11","-Ifirmware","-c",
                     *["firmware/"+s+".c" for s in common])
                objects=[s+".o" for s in common]
                step("host","gcc","-O2","-std=c11","-Ifirmware","firmware/main.c",
                     "firmware/acquisition.c","firmware/ring_buffer.c",*objects,"-o","build/host.exe")
                step("model","g++","-O2","-std=c++11","-Ifirmware","model/model.cpp",
                     *objects,"-o","build/model.exe")
                for target in ("integrated","fast","dsp","research"):
                    build("build_"+target,target)
                for name in ("check_integration","gate_limit","common_steps","recovery_noise",
                             "check_dsp","verify_reconstruction"):
                    test(name)
                step("reference_pair",*PY,"-c",PAIR_CHECK)
            test("test_uart_completeness",tag="uart_unit")
            test("test_uart_completeness","--firmware",tag="uart_firmware")
            test("dma_ownership")
            for exe in (["host","model","rtos"] if WIN else ["host","model"]):
                for name in ("dma_boundaries","input_integrity"):
                    test(name,"--exe","build/"+exe+".exe",tag=name+"_"+exe)
            test("stall_matrix")
            test("dma2_integration")
            if WIN:
                for name in ("dma_cadence","dma3c_integration","bench","stress_test","equivalence_test"):
                    test(name)
            for mode,extra in [("standard",[]),("fast",["--fast"])]:
                build("replay_"+mode,"--adaptive-replay",*extra)
                if WIN:
                    test("dma3j","--long","--trials","3",*extra,tag="dma3j_"+mode)
            test("adaptive_baseline")
            build("independent","--adaptive-independent")
            test("dma3x")
            test("dma3s")
            test("dma3h_mmio",tag="mmio")
            test("dma_stall_bounds",tag="bounds")
            if not step("baseline_step",*PY,"tests/baseline_step.py",diagnostic=True):
                state=2
            missing=[t for t in ("arm-none-eabi-gcc","arm-none-eabi-nm")
                     if not shutil.which(t)]
            missing += [m for m in ("elftools","unicorn") if importlib.util.find_spec(m) is None]
            if missing:
                report("SKIP  ARM audits, missing "+", ".join(missing))
                if args.require_arm:
                    raise RuntimeError("ARM audits required")
            else:
                test("dma3y")
                # Only replace the Git identity print in the temporary copy.
                # A source ZIP and the isolated workspace have no .git directory.
                z=work/"tests/dma3z.py"
                src=z.read_text(encoding="utf-8")
                old="print('HEAD',sp.check_output(['git','rev-parse','HEAD'],text=True).strip())"
                if src.count(old)!=1:
                    raise RuntimeError("Review dma3z source attribution")
                z.write_text(src.replace(old,"print('Runner snapshot SHA256 "+h.hexdigest()+"')"),encoding="utf-8")
                test("dma3z")
        except (OSError,sp.SubprocessError,RuntimeError) as exc:
            report("FAIL  "+str(exc))
            state=1
        finally:
            for folder in ("build","results"):
                src=work/folder
                if src.is_dir():
                    for p in src.glob("*.csv"):
                        (out/folder).mkdir(exist_ok=True)
                        shutil.copyfile(p,out/folder/p.name)
            for p in (work/"build").glob("dma3z_*"):
                if p.is_dir():
                    shutil.copytree(p,out/p.name)
    report({0:"Selected checks passed. See SKIP entries.",1:"Verification stopped on error.",
            2:"Regression checks completed with the known baseline failure. See SKIP entries."}[state])
    print(summary)
    return state

PAIR_CHECK="""
import sys
sys.path.insert(0,'tests')
from bench import generate,run
for case in 'normal mixed micro macro wide low clog compound drift fault steady burst'.split():
    for noise in ([2] if case in ('fault','steady','burst') else [1,2,3]):
        truth=generate(case,noise,42+noise,16)
        def payload(exe):
            rows,_=run(exe,int(case=='fault'))
            return [r[:2]+r[3:] if r[0] in ('S','F') else r for r in rows]
        a=payload('host')
        assert a==payload('model'),(case,noise)
        if case=='fault':
            assert a==[['F',16386,0]]
        else:
            events=[r for r in a if r[0]=='E']
            assert len(events)==len(truth)
            assert all(abs(e[1]-t[0])<10 and e[2]==t[1] for e,t in zip(events,truth))
        print(case,noise,'PASS')
"""
if __name__=="__main__":
    sys.exit(main())
