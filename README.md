# HemoPulse
INNOVOLT PS01 academic simulation of impedance and optical pulse classification. Synthetic input only. No clinical use.

## What the detector sees

![Impedance and optical scatter traces showing a 2.17 fL pulse surrounded by larger single-channel spikes](documentation/dsp-signal.png)

The tall spikes occur on one channel at a time. The small pulse near the middle crosses both orange thresholds together. Green shading marks the interval when the experimental C detector confirms the pulse. The trace comes from the combined synthetic case, seed 41, event 51. Time zero marks the generator's onset. Filtering and confirmation introduce a short delay.

## Quick start
Use a multicore Windows machine with Python 3.10+ including Tk, MinGW gcc, g++ and size on PATH. Tested with 32-bit MinGW 6.3. No PyPI dependencies. Run commands from the project root with Python assertions enabled.

    python build.py integrated
    python dashboard/dashboard.py --pipeline integrated

Select **compound** to see clog and dilution together or **fault** to check count suppression. The dashboard and benchmark share build/input.bin and build/truth.csv. Run one at a time.

| Command | Purpose |
|---|---|
| python build.py | Original host, Win32 FreeRTOS, model, stall and profile builds. The dashboard defaults to rtos. |
| python build.py integrated | Adaptive host pipeline with automatic alignment, shared noise guard and three waveform slots. |
| python build.py fast | Same host pipeline with DSP_FAST. Select --pipeline integrated_fast in the dashboard. |
| python build.py dsp | Diagnostic controls, immediate replay and ownership tests. Also available through tests/build_dsp.py. |
| python build.py research | Host-only reconstruction experiment. |
| python build.py verify | Build reference and DSP targets and run DSP integration and reconstruction regressions. |
| python build.py --adaptive-replay | Build adaptive host and acknowledged Win32 FreeRTOS replay. |
| python build.py --adaptive-replay --fast | Build separate DSP_FAST adaptive replay executables. |
| python build.py --adaptive-independent | Build experimental independent adaptive DMA simulation with explicit overrun detection. |

## Integration status

The integrated executable reads raw ADC pairs. Run `build/integrated.exe build/input.bin` after generating a stream. The host services synchronization every 32 pairs and drains the pulse FIFO every 256 pairs and at EOF. A single consumer calls `classify_next(events)` in firmware/pipeline.h with space for three events. It splits eligible windows, classifies and updates statistics. Send only the returned events to telemetry. Keep the existing public structures and use a clean rebuild.

This replay models batch boundaries. Separate DMA and FreeRTOS experiments verify buffer ownership, task coordination, overload handling and replay equivalence on a Windows host. Physical acquisition deadlines and target stack safety remain unverified. The research fitter stays outside capture. Check the UART trailer even on exit 0. An F trailer withholds totals, even if earlier event frames exist.

The [24 checks](results/integration.csv) compare immediate and batched replay on 20 streams, allowing queue depth to differ, then exercise missing edges and exhausted slots on both batch builds. Repeat with `python build.py verify` and inspect build/integration.csv.

- Both integrated modes matched each other. The steady and burst fixtures matched all 10,000 and 2,000 expected labels respectively. The compound fixture gave the same counts as the original detector but different sizing statistics.
- A fourth outstanding waveform exhausted three slots and withheld counts with zero FIFO losses. A +200 mid-pulse step still stalled this fixture and withheld totals.
- Agreement with immediate processing can preserve missed detections. Severe interference produced 118 events for 120 inputs. Mixed and triple overlaps produced 110/120 and 156/180. These cases need further detector validation.

## DMA and FreeRTOS verification

The reference acquisition pipeline remains the default build. Adaptive replay and independent acquisition are opt-in experimental configurations.

### Execution modes

- Reference replay uses acquisition.c with separate capture, classification and telemetry tasks in the Win32 FreeRTOS build.
- Adaptive replay uses automatic channel alignment, shared baseline protection and three FIFO waveform slots. Per-half acknowledgements make file replay deterministic.
- Independent adaptive acquisition uses a separate mock producer without downstream batch acknowledgements. Busy DMA halves cause an explicit overrun refusal.
- The DMA model uses two halves of 256 sample pairs. At 5 million pairs per second, each full half represents 51.2 microseconds of input.

### Functional verification

| Test | Coverage |
|---|---|
| tests/dma_ownership.py | Buffer state transitions and ordered handoff |
| tests/dma_boundaries.py | 70 boundary cases per tested executable |
| tests/input_integrity.py | 174 input integrity checks per tested executable |
| tests/stall_matrix.py | 18 queue saturation and recovery cases |
| tests/dma_cadence.py | Eight host and FreeRTOS cadence replays |
| tests/dma3c_integration.py | Producer coordination and 240 randomized completion checks |
| tests/dma3j.py | Adaptive replay, malformed ADC input and baseline recovery |
| tests/dma3s.py | 35 deterministic deadline and overload cases |
| tests/dma3x.py | Independent acquisition and forced DMA reuse refusals |
| tests/dma3y.py | Emulated Cortex-M instruction profiling |
| tests/dma3z.py | ARM linked-memory and compiler stack-frame audit |

The acknowledged adaptive replay passed 204 checks for each of the standard and DSP_FAST configurations using --long --trials 3. Steady and burst fixtures retained 10,000 and 2,000 events respectively. These checks establish functional replay behaviour.

Independent native scheduling experiments observed collisions at a 51.2 microsecond publication interval. Windows scheduling does not establish physical DMA deadline compliance.

### Input integrity

An unfinished pulse at EOF invalidates the measurement. INPUT_ERROR is 16384 and CAPTURE_STALLED is 32768. An F trailer suppresses final counts. Diagnostic replay may retain an incomplete event marked unreliable. Production-style replay discards the unfinished pulse.

A directed comparison across 15 executable configurations and two unfinished pulse widths passed all 30 cases. Every tested configuration returned exit code 1 and withheld summary and histogram frames.

### ARM resource estimates

The following linked-memory estimates use an ARM32 layout shim with newlib-nano, static FreeRTOS allocations, a 2 KiB interrupt-stack reserve and a 4 KiB heap reserve.

| Configuration | Modeled SRAM (bytes) | Margin below 32 KiB (bytes) |
|---|---:|---:|
| Reference | 25304 | 7464 |
| Adaptive standard | 28272 | 4496 |
| Adaptive DSP_FAST | 28280 | 4488 |

All six audited Cortex-M4 and Cortex-M7 configurations contained zero detected floating-point helpers. Actual board startup, drivers and target-port allocations remain outside this estimate. Stack frames are compiler estimates and exclude callees. Target stack high-water measurements are pending.

### ARM timing limitations

Dynamic instruction counts were obtained using Unicorn 2.1.4 and Arm GNU Toolchain 16.2.Rel1. The following Cortex-M7 results use the 20,000 events/s fixture.

| Configuration | Capture instructions/pair | Mean Layer 2 instructions/event | Maximum decide instructions in fixture |
|---|---:|---:|---:|
| Reference | 112.79 | 331.5 | 142 |
| Adaptive standard | 355.82 | 1931.2 | 405 |
| Adaptive DSP_FAST | 315.72 | 1716.2 | 190 |

Layer 2 includes applicable overlap processing, classification, statistics and TX enqueue operations.

At 5 million sample pairs/s, acquisition has 16 cycles per pair at 80 MHz and 96 cycles per pair at 480 MHz. Under a one-cycle-per-instruction estimate, all three acquisition configurations exceed both budgets. At 80 MHz the 15 microsecond classification budget provides 1200 cycles. The adaptive Layer 2 averages exceed this estimate, although the isolated decision function fits the estimate.

Instruction counts are emulated observations. Cycle estimates depend on processor throughput, memory behaviour and scheduling overhead. Hardware throughput, worst-case execution time and sustained zero-loss operation remain unverified.

The C++ model currently represents the reference acquisition pipeline. Adaptive model equivalence remains pending.

## Block16 v5 experimental acquisition

Block16 v5 is an isolated acquisition experiment for reducing
per-sample processing cost at five million dual-channel sample
pairs per second. The existing reference and adaptive firmware
builds remain unchanged.

The implementation processes 16-pair blocks, performs packed
ARM DSP operations, adapts trigger thresholds to background
noise, detects persistent baseline excursions and suppresses
measurement summaries on recognized acquisition faults.

### Verification evidence

| Check | Result |
|---|---|
| Skip optimization equivalence | 509 identical UART, exit and half-trace comparisons |
| Windows and Linux CSV comparison | 1,500 matching data rows including aggregates |
| Uniform noise through +/-16 | 384/384 successful signal runs |
| Uniform noise +/-20 | 24/24 rejected signal runs |
| Gaussian noise sigma 6 | 24/24 successful signal runs |
| Gaussian noise sigma 10 | 24/24 rejected signal runs |

### Estimated Cortex-M7 processing demand

ARM GCC 16.2.1, Unicorn 2.1.4, assumed 480 MHz and 1.5 cycles
per instruction. The provisional limits are 70% average CPU
demand and 51.2 microseconds per 256-pair DMA half.

| Workload | Estimated CPU | Worst observed half estimate |
|---|---:|---:|
| 20k events/s, clean | 56.62% | 31.56 us |
| 20k events/s, noise +/-16 | 57.39% | 33.37 us |
| 20k events/s, baseline step and noise +/-16 | 59.39% | 45.28 us |
| Continuous triggering | 156.74% | 80.38 us |

These estimates include acquisition and classification.
Physical DMA timing, RTOS scheduling, interrupts, telemetry,
memory contention and target stack safety remain unverified.
At 80 MHz, the estimated clean processing demand exceeds
available CPU capacity.

Remaining limitations include sustained overload, platelet
feature bias, ambiguous long plateaus and event loss during
withheld baseline-recovery runs. The experimental HIGH_NOISE
flag requires production integration and team agreement.
C++ model equivalence for Block16 remains pending.

- [Implementation and reproduction guide](tests/block16/README.md)
- [ARM GCC profiling results](tests/block16/profile_gcc.txt)
- [Clang profiling results](tests/block16/profile.txt)
- [Noise and classification comparison](tests/block16/comparison.txt)
- [Skip equivalence evidence](tests/block16/parity.txt)

## Additional verification

- python tests/bench.py mixed 2 44 16 runs a single scenario with noise, seed and gain. The full suite writes results/results.csv.
- python tests/stress_test.py runs 27 cases and writes results/stress.csv.
- python tests/equivalence_test.py compares the latest binary across C, C++ and FreeRTOS, excluding queue high-water differences.
- Run `python simulation/train_classifier.py` to reproduce the threshold report and verify the checked-in header. Use `--write-header` only for an intentional refit. Rebuild after changes.
- build.py runs tests/stall.c and tests/profile.c. The Windows host has simulated sampling time. Cortex-M deadlines and memory require separate hardware validation.

## DSP and classifier contract on this branch

The original acquisition path remains the default. The classifier, statistics and anomaly code are shared across the default build and the experimental host replays. The C++ model uses the same classifier and statistics, so model agreement tests the interface and capture implementation. The Python reference provides a separate label check.

**Feature units and decisions.** At 5 MSPS width is the number of captured samples divided by five in µs. For reconstructed components the fitted support replaces the gate. Height, scatter, area, width and rebound are Q16.16. Height is in simulated fL, scatter uses the same gain, area is fL·µs and rebound is in fL. Gate lengths below 4 or at least 96 samples, absent channels and clipped features give unknown with zero confidence. For valid events apply the first matching rule.

| Condition | Decision | Statistics |
|---|---|---|
| At least 22 samples and rebound above 25% of peak | Off-axis | No size or count |
| At least 32 samples and area above 4.6 µs × height | Coincidence | Correction pool only |
| Height at least 46 fL | RBC | RBC count and size |
| 22 to below 46 fL | Scatter/height below 46460/65536 gives fragment, above 70953/65536 gives giant platelet, otherwise unknown | Only giant contributes to platelet statistics |
| 1 to below 22 fL | Platelet | Platelet count and size |
| Smaller | Unknown | No size or count |

**Measurement validity.** Total detections include rejected events. The reconstruction host applies SQI ≥60 and caps the heuristic confidence at SQI. Off-axis labels survive rejection for diagnostics. Confidence is not a probability. Event and Pulse remain 32 bytes each on the tested build. Rebuild all modules together because their field layouts changed. The E frame stays unchanged. The following bits are run-level flags in S or F, not extra E fields.

| Bit | Meaning | Action |
|---:|---|---|
| 1024 | Baseline recovery affected a pulse | Exclude its size and timing |
| 2048 | Count only | Confidence 50 identifies a retained RBC. Exclude its measurements from the histogram, MCV and RDW |
| 4096 | Waveform unavailable | Unknown event, suppress final counts with F even if queue losses are zero |
| 8192 | Unreliable measurement | Reject the individual measurement. Check for additional fatal flags |
| 16384 | INPUT_ERROR | Suppress counts with F |
| 32768 | CAPTURE_STALLED | Suppress counts with F. Use unsigned masks throughout |

A recovered pulse can count only as an uncomplicated RBC under 32 samples with rebound at most one quarter of peak. The height must still exceed or equal 46 fL after subtracting 64 ADC codes. Scatter must remain present and the conservative scatter/height bounds must stay within 0.25–2. Otherwise the label is unknown. Raw features remain diagnostic. Histogram sums equal **sized** counts. Zero sized cells give zero index fields, which the UI should treat as unavailable. The clog warning combines over twice the reference interval and over 1.5 times its width using 63 valid baseline intervals. Rate and width alone cannot distinguish a bubble from a clog.

**Verification.** Run `python build.py`, `python tests/build_dsp.py`, then `python tests/check_classifier.py`. The [cross-build report](results/classifier_checks.csv) covers 50 valid runs plus five separate channel-fault checks. Host C, Windows FreeRTOS and C++ agree apart from queue depth. Adaptive and overlap builds are separate synchronous replays. The [training report](results/thresholds.json) covers 1,236 training and 1,545 held-out overlap-zone pulses. Both rules scored 100% on this synthetic subset. The threshold quantization loss was zero percentage points. This does not establish accuracy on new generators. The one-slot control reproduces 46 unavailable windows out of 49 with no queue loss. It verifies suppression. Scheduling remains open. The [updated million-event replay](results/classifier_million.csv) took 30.513 seconds on the Windows host with 47 misses and four wrong labels.

## Project structure and ownership

M1 owns scheduling and acquisition. M2 owns signal processing and calibration. M2 is covering M3 classification, anomaly detection and statistics on this branch. M4 owns independent verification and the team generator. M5 owns telemetry, the dashboard and integration.

```text
HemoPulse/
├── firmware/
│   ├── main.c                M1  Task scheduling and DMA replay
│   ├── acquisition.c         M1  Default detector
│   ├── acquisition.h         M1  Capture interface
│   ├── FreeRTOSConfig.h      M1  Kernel configuration
│   ├── ring_buffer.c         M1  Capture queue
│   ├── timeapi.h             M1  Windows compatibility
│   ├── adaptive_dsp.c        M2  Experimental detector
│   ├── channel_sync.c        M2  Optical delay estimator
│   ├── channel_sync.h        M2  Streaming alignment API
│   ├── overlap.c             M2  Two-channel pulse separation
│   ├── overlap.h             M2  Window and segment interface
│   ├── reconstruction.c      M2  Template and scatter reconstruction, quality scoring
│   ├── reconstruction.h      M2  Methods, quality flags and result types
│   ├── dsp.c                 M2  Pulse features
│   ├── pipeline.h            M2/M3  Single-consumer event processing
│   ├── dsp.h                 M2  Shared data types and API
│   ├── fixed_point.h         M2  Q16.16 limits
│   ├── calibration.c         M2  Gain and unit conversion
│   ├── classifier_thresholds.h M3 Quantized scatter boundaries
│   ├── classifier.c          M3  Event labels and confidence
│   ├── anomaly.c             M3  Channel quality checks
│   ├── statistics.c          M3  Counts, histograms and indices
│   └── uart.c                M5  Telemetry frames and CRC
├── model/
│   └── model.cpp             M4  C++ detector with shared C decisions
├── simulation/
│   ├── generate.py           M4  Team scenarios and labels
│   ├── reference.py          M2  Default floating-point reference
│   ├── advanced_reference.py M2  Independent floating-point DSP and fitting
│   └── train_classifier.py   M3  Threshold training
├── tests/
│   ├── bench.py              M4  Regression suite
│   ├── stress_test.py        M4  Variation across gain and seeds
│   ├── equivalence_test.py   M4  Compare replay outputs
│   ├── stall.c               M1  Queue capacity and overflow
│   ├── profile.c             M2  Host timing
│   ├── build_dsp.py          M2  Compatibility wrapper for build.py dsp
│   ├── check_integration.py  M2/M3  Batch and fault regressions
│   ├── build_reconstruction.py M2 Generate weights and compile replay
│   ├── build_million.py      M2  Build benchmarks and report firmware object sizes
│   ├── million_dsp.c         M2  Stream one million synthetic events through capture
│   ├── profile_latency.py    M2  Paired benchmarks and search work limits
│   ├── profile_latency.c     M2  Capture and single-call latency measurements
│   ├── profile_reconstruction.c M2 Time the post-capture processing path
│   ├── reconstruct_host.c    M2  SQI rejection and diagnostics
│   ├── compare_reconstruction.py M2 Byte comparison against a saved host executable
│   ├── classifier_contract.c M3  Boundary, recovery and delayed-reader tests
│   ├── check_classifier.py   M3  Cross-build classifications and indices
│   ├── verify_reconstruction.py M2 Synthetic controls and float checks
│   ├── dsp_replay.c          M2  Immediate and batched host replay
│   ├── sync_challenge.py     M2  Pulse shapes, lag and shared noise
│   ├── plot_sync.py          M2  Delay tracking figure
│   ├── overlap_challenge.py  M2  Pair, triple and off-axis controls
│   ├── plot_overlap.py       M2  Overlap replay examples
│   ├── dsp_challenge.py      M2  DSP development signals and scoring
│   ├── recovery_noise.py     M2  Noisy channel step and recovery delay sweep
│   ├── benchmark_fast.py     M2  Isolated host timings and ARM object audit
│   ├── fast_math.c           M2  Reciprocal arithmetic checks
│   ├── fast_parity.py        M2  ADC replay equivalence
│   ├── gate_limit.py         M2  Wide-pulse, clog and stall boundaries
│   ├── common_steps.py       M2  Large common offsets and stall rejection
│   ├── review_asymmetric.py  M2  Single-channel steps and width comparison
│   ├── overlap_owner.c       M2  Delayed-reader buffer checks
│   ├── review_dsp.py         M2  Missing scatter and common baseline step regressions
│   ├── check_dsp.py          M2  Additional seeds and fault checks
│   └── plot_dsp.py           M2  Trace plot generator
├── dashboard/
│   ├── dashboard.py          M5  Replay controls
│   ├── uart_decoder.py       M5  Frame validation
│   └── visualization.py      M5  Waveforms and histograms
├── documentation/
│   ├── Architecture.pdf      M5  System design
│   ├── FMEA.pdf              M5  Failure analysis
│   ├── Technical_Report.pdf  M5  Default build measurements
│   ├── Presentation.pptx     M5  Team demonstration
│   ├── sync-tracking.png     M2  Estimated versus generated delay
│   ├── overlap.png           M2  Split and unresolved events
│   └── dsp-signal.png        M2  Experimental signal trace
├── results/
│   ├── results.csv           M4  Default regression results
│   ├── stress.csv            M4  Gain and noise sweep
│   ├── thresholds.json       M3  Candidate classifier thresholds
│   ├── sync_challenge.csv    M2  Synchronization development runs
│   ├── sync_validation.csv   M2  Separate seed comparison
│   ├── overlap.csv           M2  Development overlap runs
│   ├── overlap_validation.csv M2 Separate overlap seeds
│   ├── reconstruction.csv    M2  Exact recovery and volume checks
│   ├── quality_checks.csv    M2  Rejection controls
│   ├── float_check.csv       M2  Per-scenario numerical differences
│   └── dsp_challenge.csv     M2  Experimental comparison
├── vendor/                   M1  FreeRTOS sources and license
├── build.py                  M1  Default C, C++ and FreeRTOS builds
├── requirements.txt          M5  Runtime requirements
└── README.md                 M5  Team setup and integration notes
```

<details>
<summary>DSP experiments, historical results and performance measurements</summary>

## Member 2 DSP experiment

The default build and dashboard still use acquisition.c. The commands below build separate Windows host executables. Link only one detector per executable.

    python tests/build_dsp.py
    python tests/dsp_challenge.py
    python tests/check_dsp.py
    python tests/review_dsp.py

To regenerate the illustration, install Pillow and run `python tests/plot_dsp.py` on Windows with Arial available. Only the plot needs Pillow. The challenge writes build/dsp_challenge.csv. The [saved comparison](results/dsp_challenge.csv) includes all 75 runs across five scenarios, five methods and three seeds.

**Algorithm.** The experimental path checks raw samples for faults, filters single-sample impulses with a three-point median and smooths the trigger with a four-sample average. During quiet intervals it tracks each baseline and mean absolute deviation separately. Trigger thresholds are the larger of 8 codes and 1.5 times the deviation plus 2 codes. Both channels must cross for two consecutive samples. Both must fall to half threshold to release. Shape uses the smoothed envelope while a bounded centre sample preserves peak height. The shared classifier consumes Q16.16 features.

**Calibration.** Run `build/adaptive.exe build/input.bin` for nominal gain or append a reference text file containing the known volume in whole fL followed by five baseline-subtracted peak readings in ADC codes. For example, `80 959 961 960 956 964` gives 12 codes/fL. The experiment estimates a common gain from the median and accepts 8 to 24 codes/fL. Histogram inputs saturate just below 256 fL. The automated test simulates a separate reference standard using the generator gain. Calibration requires reference measurements and cannot infer the true gain from an arbitrary unknown stream.

**Combined challenge.** Seeds 41, 88 and 917 use 6-code Gaussian noise, gain 12, sinusoidal baseline drift and random positive spikes. Each stream has 40 synthetic red cells and 80 small platelets. A match requires a unique onset within -2 to +16 samples. Extra triggers include rejected events. Invalid runs have no accuracy score.

| Method | Valid runs | Reported losses | Correct platelet labels | Extra triggers on valid runs |
|---|---:|---:|---:|---:|
| Default detector | 0/3 | 39 | Unavailable | Unavailable |
| Five-point median before default detector | 3/3 | 0 | 234/240 | 116 |
| Adaptive C, nominal gain | 3/3 | 0 | 238/240 | 0 |
| Adaptive C, simulated calibration | 3/3 | 0 | 240/240 | 0 |

**Channel timing.** If optical scatter consistently trails impedance, pass the measured lag in samples after the reference file, e.g. `build/adaptive.exe build/input.bin build/standard.ref 5`. The range is 0 to 10 samples. Leave a quiet tail longer than the delay and filter window. On combined seed 2300, optical delays of 0, 2, 5 and 10 samples gave 80, 80, 75 and 49 correct platelet labels out of 80. Supplying the exact delay restored 80/80 in each case. This test uses a known constant delay.

## Automatic optical alignment and shared noise

After running `python tests/build_dsp.py`, use these commands from the project root.

    python tests/sync_challenge.py
    python tests/sync_challenge.py --validation
    python tests/plot_sync.py

Only the final command requires Pillow and Arial. The CSV files under build/ correspond to the [development](results/sync_challenge.csv) and [validation](results/sync_validation.csv) snapshots. Each sweep has 125 replays over five seeds, with a known-delay control for the fixed case. Run `build/auto.exe build/input.bin` for automatic alignment or `build/guard.exe build/input.bin` to also raise thresholds during shared interference. Passing an explicit delay after a reference file overrides tracking.

![The C delay estimate follows abrupt and gradual changes after a strong pulse](documentation/sync-tracking.png)

**How it works.** The estimator starts at zero. A strong impedance excursion opens a 64-pair window including eight earlier samples. It median-filters both channels and compares peak-normalized shapes at integer optical delays from 0 to 10 samples (0 to 2 microseconds). It discards weak, incomplete or poorly matched windows and applies an accepted lag between pulses. The plot shows the latest estimate available at each event onset. The tracker cannot anticipate an abrupt change. The optional guard measures simultaneous quiet deviations before alignment. Shared excursions raise both thresholds to reduce false counts.

**Signal model.** Each nonblank stream has 30 large pulses and 90 small platelets. The generator mixes Gaussian, asymmetric split Gaussian and raised-cosine pulses over 14 to 30 samples. It adds independent Gaussian noise, sinusoidal drift and, for shared cases, a common autoregressive noise source, periodic interference and coincident spikes. Blank cases remove the pulses. Each validation row below combines five streams. Scores count correct platelet labels out of 450, including missed pulses in the denominator.

| Validation scenario | No alignment | Automatic | Automatic with guard |
|---|---:|---:|---:|
| Aligned | 450 | 450 | 450 |
| Fixed 10-sample lag | 255 | 450 | 450 |
| Abrupt changes | 378 | 443 | 443 |
| Gradual drift | 382 | 450 | 450 |
| Abrupt changes with shared interference | 376 | 444 | 444 |
| Abrupt changes with severe interference | 363 | 431 | 438 |

Under severe interference the guard reduced extra accepted counts from 303 to 3 on streams with pulses and from 807 to 5 on blanks. The latter are false counts. On the severe pulse streams the guard missed nine events across both classes. A zero queue-loss count does not guarantee perfect detection.

**Limits.** The extra seeds use the same synthetic generator. Strong reference pulses occur every fourth event. Without them the tracker can retain a stale delay. Optical leads, fractional delays, dense overlaps and dissimilar channel shapes need separate tests. The experimental host processes the 11-lag search after each 32-pair block. Worst-case processing time and stack use on Cortex-M remain unmeasured. The floating-point reference and C++ model still cover the default detector. The experimental path has no FreeRTOS integration yet.

## Experimental separation of overlapping pulses

![Two successful overlap examples, an off-axis control and a missed buried platelet](documentation/overlap.png)

    python tests/build_dsp.py
    python tests/overlap_challenge.py
    python tests/overlap_challenge.py --validation
    python tests/plot_overlap.py

The optional plot requires Pillow and Arial. Use `build/overlap.exe build/input.bin` to run the guarded detector with separation. The default application is unchanged.

The fixed-point separator stores up to 96 aligned sample pairs. It searches for impedance peaks at least seven samples apart and requires a dip in both channels. For a doublet, similar optical-to-impedance ratios favor keeping an ambiguous waveform intact for the off-axis classifier. Two clear valleys allow a triple. Accepted splits partition the samples and recompute height, scatter, area, width and rebound for each segment. They do not reconstruct obscured volume. Unresolved windows go to the existing classifier and can still count as one cell. The UART currently has no explicit marker linking split events to a common parent.

The [validation sweep](results/overlap_validation.csv) uses five seeds separate from [development](results/overlap.csv). Each row below covers 300 groups. Success requires exactly the expected ordered labels within the group window. For the M controls it requires one off-axis label. The stricter volume column also requires every height to be within 15% of its generated value. The CSV separately records triggers outside the scoring windows.

| Group type | Guard only | Guard with separation | Also within 15% |
|---|---:|---:|---:|
| Two red cells | 0 | 190 | 190 |
| Two platelets | 0 | 84 | 84 |
| Red cell and platelet | 0 | 252 | 252 |
| Three red cells | 0 | 235 | 235 |
| Mixed pair with correlated interference | 1 | 248 | 243 |
| Close red cells, 32% of pulse width apart | 0 | 0 | 0 |
| Buried platelet, 20% of pulse width apart | 0 | 0 | 0 |
| Off-axis, standard valley | 300 | 300 | N/A |
| Off-axis, deep valley | 300 | 300 | N/A |
| Off-axis, unequal lobes | 300 | 300 | N/A |
| Isolated single | 300 | 300 | 300 |

The other pair and triple tests use separations of 62–86% of pulse width. The synthetic channels share the same timing here. Severe mixed streams had four additional triggers outside the scoring windows. Blanks had one trigger inside a window and four outside. Neither count increased with separation. On 40 non-overlap synchronization validation streams the guard and overlap executables produced identical frames.

**Remaining work.** Validate confidence on independent shapes. See the independent comparison and million-event host results below. The extra host BSS is 768 bytes and text grew by 2,572 bytes. Measure stack and worst-case capture cost before FreeRTOS integration with Member 1. Benchmark the final Cortex-M build if available.

## Advanced reconstruction and signal quality (Member 2)

This separate Windows host experiment runs after each captured window. It uses nominal gain 16 and bypasses the task queues. It does not establish real-time performance. The default FreeRTOS build and dashboard remain unchanged.

    python tests/build_reconstruction.py
    python tests/verify_reconstruction.py

To inspect your own paired binary, run the following from Command Prompt. Use a quiet tail after the last pulse. The experiment writes ordinary CRC-framed UART data on stdout and diagnostic CSV rows on stderr.

    build\reconstruct.exe build\input.bin > build\reconstruction.uart 2> build\quality.csv

Each diagnostic row contains parent onset, component timestamp, method (0 original, 1 valley split, 2 fitted, 3 scatter residual), SQI, reason mask, pass flag, original class and Q16.16 noise level. Component timestamps use the parent timestamp plus relative fitted spacing or measured peak separation. The diagnostic file has no header. A final F frame invalidates all provisional counts.

### How the fit works

The original valley separator runs first. For unresolved windows the experimental fitter compares single and paired shapes on both channels. It searches Gaussian, split Gaussian and raised-cosine templates with even widths from 16 to 32 samples. The two components share width and shape. Integer least squares estimates separate channel amplitudes. A pair needs a large reduction in squared residual, sufficient amplitude and consistent optical evidence. For a small component beside a large one the rule assumes stronger relative scatter from the small component. These assumptions can fail on unfamiliar signals. Templates are generated offline. The C search uses integer operations with 64-bit intermediates.

### What the tests found

The [reconstruction results](results/reconstruction.csv) use seeds 71221, 75709, 83177, 93139 and 99877. Each row below covers 300 groups. Exact recovery requires the correct ordered labels in the scoring window. The stricter column also requires all heights to be within 15% of generator truth. Out-of-window triggers appear separately in the CSV.

| Signal group | Exact | Also within 15% |
|---|---:|---:|
| Close red cells | 248 | 248 |
| Buried platelet, matching shape family | 294 | 294 |
| Buried platelet, variable shape and width | 292 | 233 |
| Red cell and platelet under severe noise | 293 | 281 |
| Three red cells | 229 | 229 |
| Variable-shape single | 300 | 300 |

All 900 off-axis controls retained the off-axis label. The variable-shape test deliberately varies widths continuously and changes tail curvature and relative component width. The previous template-only search recovered 24 of 300 variable-shape pairs, with 5 meeting the height tolerance.

When fitting fails, method 3 estimates the dominant scatter-to-impedance ratio from the leading flank between 20% and 60% of peak. It subtracts this contribution from scatter and looks for a delayed, sustained positive residual. The smaller amplitude assumes a nominal difference of 0.5 between component ratios. Estimated area is partitioned between components. The larger component retains the parent width. This approximation targets a smaller, higher-scatter pulse following a larger one. Reversed order, imperfect synchronization and similar optical signatures remain risks.

A separate holdout varied both ratios, delay, tail curvature and relative width using seeds 117191 through 125591 in steps of 2100. Ordered labels matched for 293/300 pairs, but only 170/300 also met the height tolerance. One of 300 isolated controls split incorrectly via method 2. The prior valley-only results above use different seeds.

### SQI and verification

SQI is a 0–100 engineering heuristic. Scores below 60 cannot contribute to cell counts or histograms. The host keeps an off-axis label for diagnostics and converts other rejected labels to unknown. It sets rejected confidence to zero. Reason bits are 1 weak signal, 2 channel imbalance, 4 truncated window, 8 ADC fault, 16 unresolved rebound, 32 drift, 64 short pulse and 128 saturation. SQI measures signal quality and cannot guarantee correct decomposition. See the [six targeted controls](results/quality_checks.csv).

The [independent Python reference](simulation/advanced_reference.py) consumes raw pairs, tracks drift and lag, detects pulses, splits valleys, fits analytic shapes by orthogonal projection and calculates quality and class. It does not import C decisions or generated weights. The [comparison](results/float_check.csv) matched 173 output events by exact timestamp across 18 test cases. Class, method and SQI agreed on that subset. Feature values differ, including a maximum width difference of about 0.8 microseconds. Both implementations share model assumptions, so agreement cannot establish accuracy on unfamiliar shapes.

### Member 1 review follow-up

Run `python tests/build_dsp.py` and `python tests/review_dsp.py`. These Windows fixtures reproduce the reported symptoms on 17f4cb1. They use 201 triangular pulses, 320 samples apart, with independent uniform noise of ±3 ADC codes. Member 1 should rerun the original Linux fixtures before integration.

| Input | Prior matched / emitted | Updated matched / emitted | Updated interpretation |
|---|---|---|---|
| Ch2 noise only | 0 / 0 | 201 / 201 | Unknown Ch1 events, final F with SFAIL (2) |
| Shared step +12, +20 or +40 | 100 / 101 | 201 / 201 | Correct labels at all three offsets with 60 samples before the next pulse |
| Shared +20 near pulse | Untested | 201 / 201 | Affected event unknown, timestamp near peak |

The four builds are adaptive, auto, guard and overlap. Ch1-only evidence requires at least four above-threshold samples, peak ≥16 codes and ≥5 times estimated noise. The detector waits ten additional samples for Ch2. Three consecutive qualifying Ch1-only windows latch SFAIL. Provisional events retain measured Ch1 and zero scatter. The F trailer invalidates the run. Weak, closely spaced or end-of-file pulses without sufficient quiet time can be missed.

Shared steps require 40 stable samples on both channels, offsets of 5–64 codes and channel difference ≤10 codes. A prominent excursion within the step uses the truncated-window sentinel (96) and approximate peak time. Its area and width are unreliable. Very long flat pulses can resemble steps. Arbitrary offsets and unequal steps are outside these checks.

In auto, guard and overlap, the single-threaded replay calls the sync worker after each block. The overlap consumer drains a published window before its waveform can be overwritten. Capture contains neither the lag search nor valley splitting. This changes queue depth and timing relative to the earlier replay. The consumer still blocks the host. RTOS scheduling and contention remain unverified. The expensive integer template reconstruction with 64-bit divisions stays **host-only**. The default acquisition and task code are unchanged.

### Single-channel recovery and integration decisions

Keep acquisition.c as the reference. Run `python tests/build_dsp.py` then `python tests/review_asymmetric.py`. On Windows, 72 cases covered four experimental builds, either channel, offsets +12/+20/+40 and three positions within a rectangular pulse. All accepted 201/201 RBCs with 200 sized, flags 3072 and zero queue losses. The detector saves the pulse before the 40-sample plateau confirmation, then updates only the shifted baseline. The peak and area of the affected event may still include part of the offset. Other shapes, negative steps and unequal simultaneous steps need further tests.

**Width decision for Members 1 and 3.** A 20-sample rectangle at 5 MSPS lasts 4.0 µs. The reference gate spans 21 samples (4.2 µs), the adaptive gate 23 (4.6 µs). Both report gate duration. The four-sample smoothing path extends the trailing edge. Use the measured gate for indexing and classification. The classifier contract checks 21/22 and 31/32 samples. No fixed two-sample correction applies.

**Overlap ownership.** The integration candidate uses three FIFO slots (2,304 sample bytes plus metadata). One producer reserves on the first sample, cancels a failed candidate and seals by timestamp before publishing. One consumer must call overlap_split in FIFO order exactly once per eligible pulse (positive scatter and zero qc), including pulses later rejected. Release occurs inside overlap_split after the last read. No waveform pointer may escape. Pass the copied Pulse parts to decide. A busy slot causes NO_WAVE, a skipped-waveform increment and a fatal F trailer. Preserve the sole reader and writer. The RECONSTRUCT host experiment retains independent synchronous storage.

**Member 1 handoff.** Run `python tests/build_dsp.py` and `python tests/common_steps.py`. The ownership fixture is tests/classifier_contract.c with 3 batches of 4,096 pairs, 16/16/17 rectangular pulses at offsets 40 + 240i, width 20, base 512, heights 1440/960. Reproduce the original result with `build/classifier_contract.exe delayed` (WAVE_SLOTS=1). Run `build/waves.exe 256`, `512` or `4096` for the three-slot build. This deterministic test drains after the selected interval. Zero skips at 256 and 512, 40/49 skipped at 4096, compared with 46/49 originally. Three outstanding candidates is a capacity, not a guarantee under arbitrary stalls. Notify every 256 pairs and verify concurrent deadlines independently.

For the opt-in integration build use -DDSP_EXPERIMENT -DAUTO_SYNC -DSHARED_GUARD -DOVERLAP -DWAVE_SLOTS=3 with adaptive_dsp.c, channel_sync.c, overlap.c, dsp.c, calibration.c, classifier.c, statistics.c, anomaly.c, uart.c and ring_buffer.c plus Member 1's RTOS task entry and port. Omit acquisition.c and RECONSTRUCT. The controlled slot test isolates ownership using DSP_EXPERIMENT and OVERLAP only. The host service_sync routine assumes serialized access after each 32-pair slice. Snapshot the baseline and protect delay handoff and DMA lifetime before asynchronous use.

**Large shared offsets.** The 200-pulse fixture uses width 20, period 500, increments 1440/936 and uniform ±1 noise. Above 64 codes the detector requires 112 stable samples and matching channel offsets within 10 codes, capped at 128 smoothed codes. The +70 and +100 cases retain 200 RBCs between pulses and reject one contaminated event during a pulse. At +200 the run fails closed. See the separate gate-duration rules below. A recovered truncated event remains locally unreliable. The 80-sample flat controls at 70, 100 and 1440 codes remain detectable. A sufficiently long equal-height plateau can mimic a step. This heuristic does not disambiguate arbitrary waveforms. The shared firmware header is the flag authority. Keep INPUT_ERROR separate from COUNT_ONLY and use the F trailer for count validity regardless of process status.

### Wide pulses and capture stalls

Compile **all** adaptive units including statistics.c with DSP_EXPERIMENT. Public headers, slot ownership and scheduling are unchanged. The legacy acquisition build retains its conservative width rule because it lacks a separate gate watchdog.

At 5 MSPS the 96-sample buffer spans 19.2 µs. After it fills, the adaptive detector continues observing the gate for up to 64 more samples without writing past the buffer. A clean release before 160 measured samples rejects that event as unknown with confidence zero and UNRELIABLE. The reported 96-sample width is a lower bound. The event contributes neither size nor count nor coincidence correction. A learned baseline of 63 intervals can still raise CLOG if the interval more than doubles and that width lower bound exceeds 1.5 times the baseline mean. The wide event cannot train the baseline. This warns of possible clogging without determining the cause.

A gate accumulating 160 samples (32 µs) latches CAPTURE_STALLED even after a later release. Flushing a still-open full window at EOF also suppresses counts. A confirmed baseline step follows its existing recovery path. The 160-sample cutoff is an engineering policy, not a physical limit on legitimate widths.

Run `python tests/build_dsp.py`, `python tests/build_reconstruction.py`, then `python tests/gate_limit.py`. The five host modes replay 70 ordinary rectangles, a test event and three trailing controls except in the EOF case. A 93-sample rectangle gives a 96-sample gate and S with 8192 at normal spacing or 8208 after a long gap. A 157-sample rectangle gives a 160-sample gate and F with 40960. This is separate from concurrent FreeRTOS verification.

### Noisy recovery

After building the host replays, run `python tests/recovery_noise.py`. The sweep adds +40 codes midway through the second of five rectangular RBCs. The gap starts at that pulse’s falling edge. Each row covers two channels, four builds and eight seeds with uniform independent noise. Success requires five correctly timed RBCs, no extra events, one count-only recovery (flags 3072), four histogram entries and zero losses. This checks detection and counting only. It does not certify the recovered measurements.

| Noise (codes) | Gap (samples) | 55cc3fd | Revised |
|---|---:|---:|---:|
| ±6 | 63 | 56/64 | 64/64 |
| ±6 | 128 | 64/64 | 64/64 |
| ±7 | 63 | 52/64 | 64/64 |
| ±7 | 128 | 64/64 | 64/64 |
| ±8 | 63 | 16/64 | 64/64 |
| ±8 | 128 | 48/64 | 64/64 |

The detector now selects the shifted channel from 40-sample means. Each smoothed channel must remain within an 18-code span for that interval. This avoids repeated restarts from isolated threshold crossings. Results are from a separate Windows fixture. Repeat the original Linux sweep, including smaller gaps, before integration.


### Million-event host replay and profiling

The saved million-event and profiling measurements below are from 17f4cb1, before the review changes. They do not measure the revised capture path.

Run the following in PowerShell with MinGW GCC, size and nm available. The benchmark generates samples in memory and writes one summary row per phase.

    python tests/build_million.py
    .\build\million_dsp.exe | Set-Content build/million.csv -Encoding ascii

The [replay](results/million.csv) uses 978,000 isolated events at 500 sample pairs per event, then 2,000 at 250 pairs per event (100 ms of simulated burst input), then 10,000 overlapping red-cell/platelet pairs. It uses the template family, fixed scatter ratios and independent noise of ±2 codes. Each group is scored separately. Missing and extra detections compare counts within a group. Wrong labels use ordinal position and can include extra detections. The program checks accounting and ADC faults. Inspect the CSV for accuracy. This single-threaded offline loop includes generation, capture and event processing. It excludes queues, UART and FreeRTOS scheduling.

The full replay detected 999,953 of 1,000,000 events in 274.51 seconds. All 47 misses and four incorrect labels occurred in the overlap phase. There were no extra detections. The burst took 499 ms to process, about five times the simulated duration. The run therefore fails the real-time throughput target.

The [CPU profile](results/dsp_cpu.csv) times reconstruction through statistics for six preloaded Gaussian windows using QueryPerformanceCounter. Each row averages 20 batches of 100 calls. The slowest batch mean is not a bound on an individual event. These combined times exceed the 50 µs burst interval even on the fastest case. Measure the classifier-only 15 µs requirement separately using tests/profile.c. Reduce search cost before deployment.

The [MinGW object report](results/dsp_memory.csv) covers ten modules. Writable storage totals 3,560 bytes (220 data + 1,188 BSS + 2,152 common). Text and read-only data total 19,568 bytes. GCC reports 560 bytes for the reconstruction frame and 556 for the synchronization estimator. Individual frames exclude nested callees. These figures omit the host harness, runtime, final linker padding, task stacks and queues. Confirm the full SRAM budget from the target link map and stack high-water marks.

### CPU optimization of the host-only reconstruction search

The search first evaluates single templates. If one costs less than 400, even a perfect pair cannot meet the existing 400-unit improvement rule. The remaining search reuses shifted dot products, checks minimum amplitude before division and stops scoring once a candidate cannot win. The residual fallback still runs. No capture, classifier, width or SQI thresholds changed in this pass.

The [Windows comparison](results/optimization.csv) uses MinGW -O2 and 2,000 iterations per preloaded window before and after the change from 86633a5. Isolated windows averaged 5.5–32.9 µs and pairs averaged 135.9–545.7 µs. These are means for reconstruction through statistics. Pair searches still exceed the 50 µs burst interval. The shift cache costs 468 bytes of local storage. GCC reports an 880-byte fit frame called from a 416-byte reconstruction frame, compared with the previous 560-byte inlined frame. See the [object report](results/optimized_memory.csv). Do not deploy this search on the capture task.

The [updated offline replay](results/optimized_million.csv) took 66.252 seconds, including 83 ms for the 2,000-event burst. It detected 999,953 of one million events with four wrong labels. All misses were in overlapping pairs. Host timings vary with load. This run does not establish worst-case latency or concurrent scheduling.

To reproduce the comparison, preserve reconstruct.exe from 86633a5 as build/before_opt.exe before rebuilding. The byte comparison covered 86 streams and 7,850 events including UART frames and SQI diagnostics.

    python tests/build_million.py
    python tests/compare_reconstruction.py build/before_opt.exe
    python tests/verify_reconstruction.py
    .\build\million_dsp.exe

### Phase 2 CPU and stack results (Windows host)

**Search.** Both fitted components are nonnegative. A viable fit costs at most 56 × 160 = 8,960, so any one integer residual has magnitude at most 94 codes. Allowing 96 codes for rounding, each component is bounded at the quarter, half and three-quarter template positions. If their combined upper bound at the measured peak is too low, skip the fit. A zero-cost fit ends the search because the first equal-cost fit wins. Weak pulses benefit less from these bounds.

The [paired comparison](results/phase2_cpu.csv) recompiles the Phase 1 search from dc5f2be with the current harness and flags. Results are medians of three runs per build, 2,000 calls per case.

| Window samples and spacing | Phase 1 mean µs | Phase 2 mean µs | Speedup |
|---|---:|---:|---:|
| 16 wide, gap 4 | 73.264 | 17.008 | 4.31× |
| 24 wide, gap 6 | 227.888 | 71.601 | 3.18× |
| 32 wide, gap 8 | 268.366 | 67.612 | 3.97× |

**Memory.** Eight first offsets and at most fourteen additional positive shifts fit in 22 entries. Projection and residual passes share one 352-byte static workspace. Reconstruction is single-consumer and non-reentrant. GCC previously reported 416 bytes for reconstruct plus 880 for its nested fit. The inlined Phase 2 reconstruction frame is 480 bytes. This reduces the sum on that call path by 816 bytes. The ten [profiled firmware objects](results/phase2_memory.csv) use 4,072 bytes of writable storage. These object and frame measurements exclude final task stacks and runtime overhead.

**Capture.** The [latency report](results/latency.csv) times capture separately from sync, splitting, classification and reporting. Across 8,192 blocks of 32 pairs per build, means were 167 ns reference, 444 ns adaptive and 529 ns with overlap capture. Adaptive averaged 2.66 times the reference cost. A second pass timed 262,144 individual calls per build. Timer overhead and Windows scheduling affect these observations. Use block means for throughput. The classifier plus statistics measurement uses unsplit pulses.

**Worst observed latency.** Across 5,640 preloaded windows of lengths 10–56, the slowest reconstruction-through-statistics call took 576.3 µs on weak input. Weak-window p99 was 361.8 µs. The [exhaustive loop bounds](results/search_bounds.csv) give at most 2,151 candidate fits per window and 80,028 residual-loop iterations, attained as upper bounds at different lengths. These do not bound wall-clock time. At 5 MSPS a 32-pair block has 6.4 µs available. Some host capture blocks exceeded that time. Keep reconstruction host-only. ARM worst-case timing, interrupts, FreeRTOS scheduling and stack high-water marks remain unverified.

**Regression.** UART and diagnostics matched Phase 1 byte-for-byte across 86 streams and 7,850 events. The [offline million-event replay](results/phase2_million.csv) took 30.332 seconds and retained the previous 47 misses and four wrong labels. The 41 ms burst excludes concurrent queues and telemetry. Compare speed using the paired benchmark because separate runs experience different host loads.

For reproduction use a Windows checkout with MinGW, Python and local Git history including dc5f2be. The profiling script rebuilds build/phase1.exe from that search without switching branches.

    python tests/build_million.py
    python tests/profile_latency.py
    python tests/compare_reconstruction.py build/phase1.exe
    python tests/verify_reconstruction.py
    .\build\million_dsp.exe

### Opt-in adaptive capture optimization

Member 1 can continue testing commit 6adc5fd. The default build, public structures, three-slot waveform protocol, classifier thresholds and scheduling are unchanged. To test the candidate add `-DDSP_FAST` alongside `-DDSP_EXPERIMENT` for both adaptive_dsp.c and calibration.c. Leave it off to select the reference. No new firmware translation unit is needed.

The candidate inlines the median and smoothing filter. It defers impulse peak limiting to accumulated samples, including the Ch1-only path. Fixed zero-delay builds skip delay-line writes. Auto-sync retains history for later lag changes. Baseline and noise tracking still run at sample cadence. Calibration prepares truncated reciprocals at setup. Volume uses the high product and a remainder check. Area uses a scaled product and a bounded correction for nonnegative ADC sums. No classifier work runs inside capture.

Run from the repository root with MinGW, Python, arm-none-eabi-gcc and arm-none-eabi-objdump available. The harness uses separate opt_ binaries. If needed it first runs the existing reconstruction build to generate templates.h.

    python tests/benchmark_fast.py
    python tests/fast_parity.py

**Verification.** The arithmetic test exercised 435,965 valid calibration input combinations and 7,847,371 pairs of volume and area comparisons including saturation, threshold neighbors and random values. The [wire comparison](results/fast_parity.csv) covered 105 streams for each adaptive configuration. All 20,613 event records and the complete UART streams, diagnostics and exit codes matched their respective controls. These tests compare implementations, not ground-truth accuracy.

**Host timings.** [Windows results](results/fast_host.csv) use the median of seven run means across 8,192 blocks of 32 sample pairs per run. The same synthetic waveform sequence is used for each variant. Capture excludes sync, valley splitting, classification and UART. These observations include Windows timer and scheduling noise.

| Build | Capture per 32 pairs (ns) | Decide and record per event (ns) |
|---|---:|---:|
| Lightweight acquisition.c | 533 | 145 |
| Adaptive reference | 1,425 | 184 |
| Adaptive candidate | 1,181 | 169 |
| Auto-sync, guard and overlap reference | 1,754 | 178 |
| Auto-sync, guard and overlap candidate | 1,046 | 128 |

The lightweight detector has different behavior. Do not substitute it on speed alone. Peaks exceeded the 6.4 µs budget for 32 pairs, including large timer-only outliers. Validate on the target before promotion. The [Cortex-M4/M7 object audit](results/fast_arm.csv) uses -O2, Thumb and soft-float ABI. It found no division helper relocations in candidate volume, area_q16, features or decide. Two unsigned division helper calls remain in calibration setup. Function instruction counts include all paths and are not cycle counts. Inlining increases the size of capture itself. The 16-cycle budget at 80 MHz remains unverified.

### Before merging

1. Member 4 should replay independent shapes, variable channel ratios and noisy blanks. Investigate missed and extra events, including those outside scoring windows.
2. Member 5 should confirm the new run flag names and the count-only display. Review confidence calibration on unseen inputs.
3. Member 1 should measure worst-case cycles and stack usage. Repeat the million-event suite with FreeRTOS queues and telemetry enabled before treating this search as firmware-ready. Keep the host experiment opt-in until then.

</details>

## Data format
Each sample pair contains two little-endian 16-bit words with 12-bit impedance and scatter. Nominal baseline is 512. Volume gain is 16 codes/fL. ADC rate is 5 MSPS per channel.
UART lines carry sequence, type and fields followed by a star and CRC-16/CCITT-FALSE. E carries sample, class, heuristic confidence, height, scatter, area, width and rebound. Divide the last five by 65536. Classes 0 through 6 represent unknown, RBC, platelet, coincidence, off-axis, giant platelet and fragment.
S carries flags, peak depth, losses, events, pairs, accepted RBC and platelet counts, corrected RBC count, MCV, RDW and MPV. P gives corrected platelet count. H gives channel, bin and count. F invalidates the run.

## Documentation
See [Architecture](documentation/Architecture.pdf), [failure analysis](documentation/FMEA.pdf), [technical report](documentation/Technical_Report.pdf) and [presentation](documentation/Presentation.pptx).

## Third-party sources
FreeRTOS Kernel V11.1.0 subset from https://github.com/FreeRTOS/FreeRTOS-Kernel at dbf70559b27d39c1fdb68dfb9a32140b6a6777a0 under vendor/LICENSE.md. Windows process priority uses NORMAL_PRIORITY_CLASS. firmware/timeapi.h supports older MinGW multimedia headers.
