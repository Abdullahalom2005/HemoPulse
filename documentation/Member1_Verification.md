# HemoPulse | Member 1 verification guide

**Review baseline** `member1-integration` at `105ed79`. The separate `member1` worktree remains at `955157b`. Results below come from development runs through `4d24086`; the ARM sizing figures come from `105ed79`. Rerun on the exact submission commit before quoting them as final results. Academic simulation only.

## What the demonstration establishes

The Windows build demonstrates DMA buffer ownership, ordered processing, fault reporting and FreeRTOS task handoff. The independent desktop mock advances without telemetry acknowledgements. The 51.2 µs acquisition deadline remains unproven. At one estimated cycle per instruction, both tested capture paths exceed the 480 MHz processing budget. The reference detector also fails on a sudden baseline step (see Known failures).

| Mode | Input and scheduling | What to show |
|---|---|---|
| Reference | Default host, Win32 FreeRTOS and C++ model | Compare UART events and summaries, allowing documented queue-depth variation. |
| Adaptive replay | File feeder waits for telemetry after each 256-pair half on Win32 | Compare repeatable outputs with the synchronous adaptive C implementation. The acknowledgements limit throughput. |
| Independent adaptive FAST | Desktop file preloaded before scheduling. The Win32 tick hook advances the source every ten ticks. | Show three application tasks and overwrite refusal. The host driver separately forces controlled stalls. |

Capture runs at priority 3, Classifier at 2 and Telemetry at 1. The replay-only feeder runs at 4. Each DMA half holds 256 pairs of two 16-bit samples. The producer reserves a free half, fills it and marks it ready. Capture owns the half while reading and synchronizing in 32-pair chunks. It releases the half before downstream processing. Classifier consumes eligible waveform slots in FIFO order and produces events. Telemetry emits sequence-numbered CRC frames.

## Known failures and unmet targets

**Baseline step (reference detector).** `tests/baseline_step.py` fails 14 of 18 primary cases. A step of +12 codes or more on Ch1, or +16 or more on Ch2 (the sizes tested), leaves the detector latched: 100 of 201 events are reported, flag 16384 is set and counts are withheld. The +8 Ch1 case passes with the step applied while the detector is idle. The flag is raised because the input file ends while a pulse is still open. A continuous stream has no end of file, and runtime detection has not been demonstrated for this detector.

**Adaptive FAST on the same test.** A development run, not under FreeRTOS, recovered 201 of 201 events in every case. It needed an uncommitted test allowance for its different pulse width. The mid-pulse +20 case still fails because a RECOVERED event is counted but left out of the histogram (200 of 201). The team has not yet agreed a test change.

**Timing.** Real-time operation is not demonstrated. Both capture paths miss the budgets at 80 and 480 MHz (table under ARM budget and SRAM). Mean FAST classification also exceeds 15 µs at 80 MHz. Windows timing is functional evidence only.

## Reproduce from the repository root

Use Windows PowerShell with Python, Git, MinGW GCC, G++ and GNU size on PATH. The ARM checks also require arm-none-eabi-gcc with newlib, pyelftools and Unicorn 2.1.4. Record the commit, working-tree status and tool versions. Run in a disposable clean checkout if running scripts that regenerate tracked results. Keep Python assertions enabled.

The following block stops at the first failed command to avoid testing stale binaries.

```powershell
& {
    $ErrorActionPreference = "Stop"
    function Invoke-HemoPulseCheck {
        param([string[]]$Arguments)
        Write-Host ("Running " + ($Arguments -join " "))
        python -B @Arguments
        if ($LASTEXITCODE -ne 0) { throw "Failed $Arguments" }
    }
    git rev-parse HEAD
    git status --short
    Invoke-HemoPulseCheck @("build.py")
    Invoke-HemoPulseCheck @("tests/dma_ownership.py")
    Invoke-HemoPulseCheck @("tests/dma_boundaries.py")
    Invoke-HemoPulseCheck @("tests/input_integrity.py")
    Invoke-HemoPulseCheck @("tests/stall_matrix.py")
    Invoke-HemoPulseCheck @("tests/dma_cadence.py")
    Invoke-HemoPulseCheck @("tests/dma2_integration.py")
    Invoke-HemoPulseCheck @("tests/dma3c_integration.py")
    Invoke-HemoPulseCheck @("tests/bench.py","fault","2","44","16")
    Invoke-HemoPulseCheck @("tests/bench.py","mixed","2","44","16")
    Invoke-HemoPulseCheck @("tests/equivalence_test.py")
    Invoke-HemoPulseCheck @("build.py","--adaptive-replay")
    Invoke-HemoPulseCheck @("tests/dma3j.py","--long","--trials","3")
    Invoke-HemoPulseCheck @("build.py","--adaptive-replay","--fast")
    Invoke-HemoPulseCheck @("tests/dma3j.py","--long","--trials","3","--fast")
    Invoke-HemoPulseCheck @("build.py","--adaptive-independent")
    Invoke-HemoPulseCheck @("tests/dma3x.py")
    Invoke-HemoPulseCheck @("tests/dma3s.py")
    Invoke-HemoPulseCheck @("tests/dma3y.py")
    Invoke-HemoPulseCheck @("tests/dma3z.py")
    git status --short
}
```

The baseline-step test is run separately because it currently exits with code 1. It needs the default build, so rebuild first:

```powershell
python -B build.py
python -B tests/baseline_step.py
```

Expected last line: `14/18 primary cases failed`.

The targeted benchmark commands exercise the expected fault and leave a mixed stream with noise level 2, seed 44 and gain 16 for the equivalence check. Full benchmark and stress runs belong in an isolated copy because they write results.

## Read the results

| Check | Observed result | Interpretation |
|---|---|---|
| Reference | 70 boundary, 174 integrity, 18 stall and 8 cadence checks passed | Includes intentional overloads. Check the exact stream when quoting equivalence frame counts. |
| DMA-3J | 204 checks each for standard and FAST | Includes 27 malformed ADC fixtures. Clean sustained and burst replays emitted 10,000 and 2,000 events. |
| DMA-3X | 51 host fixtures, 9 Win32 smoke cases, 4 forced ownership cases, 8 controlled host cases | Only the 9 smoke cases ran the independent FreeRTOS executable. The long workloads and forced stalls used the host driver. |
| DMA-3S | 35 deterministic checks including fault injection | Injected service costs test ownership boundaries. They do not measure how fast the detector runs. |
| DMA-3Y | ARM and native output agreed within each detector variant | Eight halves per workload. Compare event counts across detectors separately. |
| Baseline step | 14 of 18 primary cases fail on the reference detector | Known defect, described above. |
| DMA-3Z | Six ARM sizing links completed with no float helpers linked. The check was seen to fail without `nano.specs`. | Retain the linker maps, logs and frame reports from the generated build folder. |

**Failure signals.** Inspect event count, the final S or F frame, exit code and the separate skip, capture-loss and TX-loss counters. Quiet input can complete with zero events. In the independent mock, attempted reuse of a busy half produces an overrun diagnostic and exit 8. A passing fault-injection test means the expected fault was observed.

### Capacity and stall limits

The two event queues each hold 128 entries. At a uniform 20,000 arrivals/s, an empty queue holds 6.4 ms of arrivals without service. This assumes one queue entry per arrival. Split events, existing occupancy and bursts can shorten that interval.

Waveform retention is a separate limit. On the 49-candidate fixture, draining every 256 or 512 pairs skipped zero waveforms. At 768 and 4,096 pairs, 3 and 40 were skipped even with zero queue losses. The 150-event overload tests produced 22 TX losses or 22 capture losses depending on which stage stopped. A failed run suppresses final counts. Unrestricted lossless stalls have not been demonstrated.

### ARM budget and SRAM

At 5 million pairs/s, each half lasts 51.2 µs. At 80 and 480 MHz the budgets are 16 and 96 cycles/pair. The 15 µs classification budgets are 1,200 and 7,200 cycles. Unicorn counts instructions. The estimates below assume one cycle per instruction and exclude scheduling, copying and UART drain.

| Cortex-M7 at 20k events/s | Capture instructions/pair | Layer 2 instructions/event, mean | Combined M instructions/s | Estimated 480 MHz demand |
|---|---:|---:|---:|---:|
| Reference | 112.79 | 331.5 | 570.58 | 118.87% |
| Adaptive FAST | 315.72 | 1,716.2 | 1,612.92 | 336.03% |

FAST Layer 2 averages 21.45 µs at 80 MHz and 3.58 µs at 480 MHz on this workload. Isolated decide() calls exclude waveform splitting, statistics and TX enqueue. On the doublet fixture the FAST mean rises to 3,981 instructions per event, about 50 µs at 80 MHz and 8.3 µs at 480 MHz. Averages and per-half maxima cannot certify worst-case per-pulse latency. Replace the legacy 48-cycle capture assumption in any report that uses it to predict measured throughput.

| M7 sizing link | Linked static RAM | Modeled RAM | Margin to 32 KiB | Loaded section bytes |
|---|---:|---:|---:|---:|
| Reference | 19,160 | 25,304 | 7,464 | 14,479 |
| Adaptive standard | 22,128 | 28,272 | 4,496 | 20,451 |
| Adaptive FAST | 22,136 | 28,280 | 4,488 | 20,859 |

The sizing link includes kernel C, three application stacks, the idle stack, four task controls and linked static newlib-nano data. Any real ARM firmware build must also use `--specs=nano.specs`; the full newlib `printf` links software floating point. No such build exists yet. Modeled RAM adds 2,048 bytes for the interrupt stack and 4,096 bytes for the C heap. These reserves are assumptions. The desktop input allocation is excluded. A sizing shim replaces the board port. Startup, drivers and actual stack peaks remain outside this estimate.

## Before selecting the submission build

1. **Member 1 and DSP owners** — Establish a sustainable capture budget and specify the tested downstream stall envelope. Keep the host peripheral mock and deterministic replay clearly labelled.
2. **DSP and classifier owners** — Verify doublet labels and corrected counts against labelled inputs. The reference returned eight AXIS events on the eight-doublet fixture. FAST emitted sixteen components. Event count alone cannot establish accuracy.
3. **Model owner** — Compare the selected detector with the C++ model on the same streams, including malformed input, baseline steps and doublets. The existing reference comparison does not cover adaptive logic.
4. **Member 1** — Repeat the floating-point inspection on the real firmware build. The sizing links use the soft-float ABI and contain no float helpers. Confirm UART evidence for flagged events, including how each decision is linked to its contributing features.
5. **Report owner** — Use the same build identity in the architecture, FMEA, presentation and one-page report. Distinguish measured host behavior, emulated instructions and modeled memory. Keep a reproducible command and fixture for every reported number.

Keep the existing scripts in place. DMA-3Y loads DMA-3O, which uses DMA-3J fixtures. DMA-3S and DMA-3X also reuse DMA-3J. Keep historical optimization and pacing investigations outside the primary demo sequence. No additional Windows timing sweeps are required for this guide.
