# Isolated Block16 v5 feature freeze

Standalone review experiment based on b33495e. Production builds and model.cpp are unchanged.
From that project root, using Python with NumPy, GCC, Unicorn 2.1.4 and pyelftools, run

    python -B tests/block16/matrix.py local.csv
    python -B tests/block16/matrix.py ref.csv --reference
    python -B tests/block16/report.py local.csv ref.csv
    python -B tests/block16/aggregate.py local.csv grouped.csv
    python -B tests/block16/controls.py
    python -B tests/block16/parity.py
    python -B tests/block16/profile5.py

The last command defaults to arm-none-eabi-gcc. For the Clang 18.1.6 results supplied here use instead

    python -B tests/block16/clang_profile.py ABSOLUTE_PATH_TO_ZIG

## Guard

The v3 quiet-learning thresholds, pulse features and classifier stay unchanged. Threshold elevation by itself is no longer a fault. HIGH_NOISE is a separate experimental run fault requiring team agreement. noise.h checks sizes. detector.c ORs 1u<<16 only into unsigned fault. Pulse and Event QC stay 16-bit. replay.c finish_run emits the sole F trailer with unsigned flags and returns 1 before calling summary on high noise. Earlier E frames remain diagnostics. The production summary and dashboard do not implement this experimental rule.

The guard resets counters every 512 pairs from startup. Ten complete 16-pair blocks in one epoch with either minimum strictly more than 18 codes below its current baseline latch HIGH_NOISE. A separate fallback latches on 12 starts before any eligible background update in that epoch. Both are sticky until EOF.

## Skip equivalence

After a pulse reaches 96 samples, the only possible feature-path transition is release. On full blocks the skip requires both the previous delta and every new delta in one channel to exceed 5 codes for Z or 6 for S. Every two-point average in that channel then exceeds its release threshold (4 or 5). Active baselines are fixed. No sample can publish, update features or begin another pulse. Only tick and the two previous deltas advance, so assigning the last pair and adding 16 preserves the state. The watchdog, input monitors and eight-block recovery still run. Short tails always take the ordinary loop.

parity.py builds temporary probes with and without DISABLE_SKIP. All 509 inputs had identical raw UART, return code, per-half state headers and published Pulse records. The probe counted 1368 skipped blocks on 121 streams. This is a finite comparison. The probe does not change the ARM build.

Random arrivals use 400 triangular 3 fL platelets at gain 16 per 100000 pairs (20k/s average), 32-pair minimum separation, seeds 83100..83107. At +/-1 and +/-8 v5 returned S with 400 events in all 16 tests. V4 rejected 2/8 and 7/8 respectively. Counts alone cannot exclude compensating errors. Single-channel +/-30 and +/-200 were rejected on both channels.

## Windows verification

ARM GCC 16.2.1, Thumb Cortex-M7, -O2, soft float, Unicorn 2.1.4. The profiler explicitly links standard libc for GCC-generated memmove calls. profile_gcc.txt contains the Windows results. profile.txt contains the separate Linux Clang results. Both use 480 MHz and 1.5 cycles per instruction as assumptions.

| GCC workload | Estimated CPU | Worst combined half (us) | Trailer |
|---|---:|---:|---|
| dense | 56.617% | 31.559 | S |
| dense16 | 57.389% | 33.369 | S |
| step20k16 | 59.392% | 45.281 | F |
| busy | 156.735% | 80.378 | F |

At 80 MHz clean dense traffic would require about 340% CPU at the same CPI. Fault trailers withhold counts independently of timing estimates. Neither build establishes real-time operation on a board. Windows and Linux results matched across 509 skip comparisons and four CSV files totaling 1,500 data rows including aggregates.

## Evidence

matrix.py decodes every UART stream including CRC and checks exits and fault suffixes. report.py verifies the requested boundaries for signals and blanks. 600 signal runs per detector, same four seeds and background per gain/class, 200 triangles each. Uniform integer +/-1 through 20 or rounded Gaussian sigma 2,4,6,8,10. Gains 12,14,16 using a shared calibrated DSP wrapper. Reference uses original acquisition.c. PLT 2 fL ratio 1.15, RBC 90 fL ratio 0.65. Match one window starting at most 12 samples before or on the true peak and covering it. MAE relative to ideal 4 us width and area 4 fL us for PLT. No feature changes. Totals include diagnostics on rejected runs. Noise coincidences bias matching. Full per-seed and grouped CSVs plus comparison.txt included. Some successful runs contain extra events.

Recovery uses eight fully active aligned blocks. Each channel span <=40 per block, each subsequent sum within 64 of the first. Slides by one block. controls.txt tests all 16 alignments per rectangle and 10k/20k triangular +40 steps at sample 50000. Clean repetitions are identical. Matched RBC uses starts within nine samples of onset. At 20k the next onset is only 125 samples away. Delayed recovery can absorb it. All step and rectangle controls withheld counts. The +9 edge is at 50270. Event fields are start, kind, confidence, Q16.16 height, scatter, area, width and rise.

profile.txt old = v4, slow = v5 without skip, block = v5. ARM/native capture and event checks with Thumb M7 soft float -O2 via Zig cc. Direct Unicorn function entry with minimal headers, no board startup. Dense = 128 rectangular events in 125 halves at gain 16. step20k0/12/16 = 4096 pairs, +40 at 1024, seed 44. Busy repeats 10 high and 6 quiet pairs. Assumed 480 MHz, CPI 1.5 and 5 million pairs/s. Average CPU cap 70%, worst combined half 51.2 us. Includes classification, statistics and enqueue. Excludes UART, DMA, interrupts, RTOS, memory stalls and board effects. Timings are estimates. No simulated deadline enforcement. The highest estimate across the three short 20k step fixtures was 44.3625 us. The 20k step results are withheld even when within the estimated budget.

## Remaining limitations

- A -100 code downward step now triggers F 65548. Releasing a long plateau after rebasing can also set HIGH_NOISE. The guard cannot identify the cause.
- Uniform +/-17 is a transition region (13/24 matrix rejections and 7/8 random rejections). Short or epoch-straddling disturbances may escape. High trigger density can suppress valid traffic. Lower noise can still produce false events and biased platelet features.
- A rectangular plateau remains ambiguous. Recovery occurred in 0/16, 1/16, 16/16 and 16/16 alignments at widths 100, 128, 160 and 200. All were withheld. At 20k a midpoint step left 396 to 399 of 400 RBC labels. The +9 edge emitted UNKNOWN and F 41984.
- Sustained triggering exceeded the estimated budget (179.76%, 92.097 us). No hardware deadline, stack or SRAM certification. Windows host verification completed. C++ parity for v5 remains open. This is a frozen isolated experiment only.
- Proposed team contract pending agreement: reserve unsigned run bit 0x10000. Member 3 to include it in the production fatal summary mask and exit path. Member 5 to reject S with this bit, display a noise or baseline disturbance warning and withhold counts and histograms. Never serialize this bit in 16-bit QC. Command completion does not imply timing acceptance.
