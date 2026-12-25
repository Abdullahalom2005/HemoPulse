# HemoPulse
INNOVOLT PS01 academic simulation of impedance and optical pulse classification. Synthetic input only. No clinical use.

## What the detector sees

![Impedance and optical scatter traces showing a 2.17 fL pulse surrounded by larger single-channel spikes](documentation/dsp-signal.png)

The tall spikes occur on one channel at a time. The small pulse near the middle crosses both orange thresholds together. Green shading marks the interval when the experimental C detector confirms the pulse. The trace comes from the combined synthetic case, seed 41, event 51. Time zero marks the generator's onset. Filtering and confirmation introduce a short delay.

## Quick start
Use a multicore Windows machine with Python 3.10+ including Tk, MinGW gcc, g++ and size on PATH. Tested with 32-bit MinGW 6.3. No PyPI dependencies. Run commands from the project root with Python assertions enabled.

    python build.py
    python tests/bench.py
    python dashboard/dashboard.py

Select compound to see clog and dilution together, or fault to check count suppression. The dashboard replays a complete generated stream per click. Close it before using the other scripts because all runs share build/input.bin and build/truth.csv.

## Verification
- python tests/bench.py mixed 2 44 16 runs a single scenario with noise, seed and gain. The full suite writes results/results.csv.
- python tests/stress_test.py runs 27 cases and writes results/stress.csv.
- python tests/equivalence_test.py compares the latest binary across C, C++ and FreeRTOS, excluding queue high-water differences.
- python simulation/train_classifier.py fits two experimental overlap thresholds on seed 805 and evaluates seed 901. Review results/thresholds.json before changing the firmware. The training script leaves shipping thresholds unchanged.
- build.py runs tests/stall.c and tests/profile.c. The Windows host has simulated sampling time. Cortex-M deadlines and memory require separate hardware validation.

## Project structure and ownership

M1 owns scheduling and acquisition. M2 owns signal processing and calibration. M3 owns classification and quality checks. M4 owns independent verification and the team generator. M5 owns telemetry, the dashboard and integration.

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
│   ├── dsp.c                 M2  Pulse features
│   ├── dsp.h                 M2  Shared data types and API
│   ├── fixed_point.h         M2  Q16.16 limits
│   ├── calibration.c         M2  Gain and unit conversion
│   ├── classifier.c          M3  Event labels and confidence
│   ├── anomaly.c             M3  Channel quality checks
│   ├── statistics.c          M3  Counts, histograms and indices
│   └── uart.c                M5  Telemetry frames and CRC
├── model/
│   └── model.cpp             M4  C++ detector with shared C decisions
├── simulation/
│   ├── generate.py           M4  Team scenarios and labels
│   ├── reference.py          M2  Default floating-point reference
│   └── train_classifier.py   M3  Threshold training
├── tests/
│   ├── bench.py              M4  Regression suite
│   ├── stress_test.py        M4  Variation across gain and seeds
│   ├── equivalence_test.py   M4  Compare replay outputs
│   ├── stall.c               M1  Queue capacity and overflow
│   ├── profile.c             M2  Host timing
│   ├── build_dsp.py          M2  Isolated host builds
│   ├── dsp_replay.c          M2  Optional calibration input
│   ├── sync_challenge.py     M2  Pulse shapes, lag and shared noise
│   ├── plot_sync.py          M2  Delay tracking figure
│   ├── dsp_challenge.py      M2  DSP development signals and scoring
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
│   └── dsp-signal.png        M2  Experimental signal trace
├── results/
│   ├── results.csv           M4  Default regression results
│   ├── stress.csv            M4  Gain and noise sweep
│   ├── thresholds.json       M3  Candidate classifier thresholds
│   ├── sync_challenge.csv    M2  Synchronization development runs
│   ├── sync_validation.csv   M2  Separate seed comparison
│   └── dsp_challenge.csv     M2  Experimental comparison
├── vendor/                   M1  FreeRTOS sources and license
├── build.py                  M1  Default C, C++ and FreeRTOS builds
├── requirements.txt          M5  Runtime requirements
└── README.md                 M5  Team setup and integration notes
```

## Member 2 DSP experiment

The default build and dashboard still use acquisition.c. The commands below build separate Windows host executables. Link only one detector per executable.

    python tests/build_dsp.py
    python tests/dsp_challenge.py
    python tests/check_dsp.py

To regenerate the illustration, install Pillow and run `python tests/plot_dsp.py` on Windows with Arial available. Only the plot needs Pillow. The challenge writes build/dsp_challenge.csv. The [saved comparison](results/dsp_challenge.csv) includes all 75 runs across five scenarios, five methods and three seeds.

**Algorithm.** The experimental path checks raw samples for faults, filters single-sample impulses with a three-point median and smooths the trigger with a four-sample average. During quiet intervals it tracks each baseline and mean absolute deviation separately. Trigger thresholds are the larger of 8 codes and 1.5 times the deviation plus 2 codes. Both channels must cross for two consecutive samples. Both must fall to half threshold to release. Shape uses the smoothed envelope while a bounded centre sample preserves peak height. The original classifier consumes Q16.16 features.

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

**Limits.** The extra seeds use the same synthetic generator. Strong reference pulses occur every fourth event. Without them the tracker can retain a stale delay. Optical leads, fractional delays, dense overlaps and dissimilar channel shapes need separate tests. The 11-lag search adds work in the capture path. Worst-case processing time and stack use on Cortex-M remain unmeasured. The floating-point reference and C++ model still cover the default detector. The experimental path has no FreeRTOS integration yet.

## Data format
Each sample pair contains two little-endian 16-bit words with 12-bit impedance and scatter. Nominal baseline is 512. Volume gain is 16 codes/fL. ADC rate is 5 MSPS per channel.
UART lines carry sequence, type and fields followed by a star and CRC-16/CCITT-FALSE. E carries sample, class, heuristic confidence, height, scatter, area, width and rebound. Divide the last five by 65536. Classes 0 through 6 represent unknown, RBC, platelet, coincidence, off-axis, giant platelet and fragment.
S carries flags, peak depth, losses, events, pairs, accepted RBC and platelet counts, corrected RBC count, MCV, RDW and MPV. P gives corrected platelet count. H gives channel, bin and count. F invalidates the run.

## Documentation
See [Architecture](documentation/Architecture.pdf), [failure analysis](documentation/FMEA.pdf), [technical report](documentation/Technical_Report.pdf) and [presentation](documentation/Presentation.pptx).

## Third-party sources
FreeRTOS Kernel V11.1.0 subset from https://github.com/FreeRTOS/FreeRTOS-Kernel at dbf70559b27d39c1fdb68dfb9a32140b6a6777a0 under vendor/LICENSE.md. Windows process priority uses NORMAL_PRIORITY_CLASS. firmware/timeapi.h supports older MinGW multimedia headers.
