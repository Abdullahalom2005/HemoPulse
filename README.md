# HemoPulse
INNOVOLT PS01 academic simulation of impedance and optical pulse classification. Synthetic input only. No clinical use.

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

## Five-person ownership
1. Acquisition and scheduling in firmware/main.c, acquisition.c, acquisition.h, FreeRTOSConfig.h and ring_buffer.c. Maintain build.py and tests/stall.c.
2. Fixed-point features in firmware/dsp.c, dsp.h, fixed_point.h and calibration.c. Maintain simulation/reference.py and tests/profile.c.
3. Decisions and quality checks in firmware/classifier.c, anomaly.c and statistics.c. Maintain simulation/train_classifier.py.
4. Replay and verification in model/model.cpp, simulation/generate.py and the three Python scripts in tests/. C++ shares the decision and reporting functions with C.
5. Telemetry in firmware/uart.c and desktop tools in dashboard/. Maintain documentation and release integration.

HemoPulse/
│
├── firmware/
│   ├── main.c                  [Member 1]
│   ├── acquisition.c           [Member 1]
│   ├── acquisition.h           [Member 1]
│   ├── FreeRTOSConfig.h        [Member 1]
│   ├── ring_buffer.c           [Member 1]
│   ├── dsp.c                   [Member 2]
│   ├── dsp.h                   [Member 2]
│   ├── fixed_point.h           [Member 2]
│   ├── calibration.c           [Member 2]
│   ├── classifier.c            [Member 3]
│   ├── anomaly.c               [Member 3]
│   ├── statistics.c            [Member 3]
│   └── uart.c                  [Member 5]
│
├── model/
│   └── model.cpp               [Member 4]
│
├── simulation/
│   ├── generate.py             [Member 4]
│   ├── reference.py            [Member 2]
│   └── train_classifier.py     [Member 3]
│
├── tests/
│   ├── bench.py                [Member 4]
│   ├── stress_test.py          [Member 4]
│   ├── equivalence_test.py     [Member 4]
│   ├── stall.c                 [Member 1]
│   └── profile.c               [Member 2]
│
├── dashboard/
│   ├── dashboard.py            [Member 5]
│   ├── uart_decoder.py         [Member 5]
│   └── visualization.py        [Member 5]
│
├── documentation/
│   ├── Architecture.pdf
│   ├── FMEA.pdf
│   ├── Technical_Report.pdf
│   └── Presentation.pptx
│
├── results/
├── vendor/
├── build.py
├── requirements.txt
└── README.md

## Data format
Each sample pair contains two little-endian 16-bit words with 12-bit impedance and scatter. Nominal baseline is 512. Volume gain is 16 codes/fL. ADC rate is 5 MSPS per channel.
UART lines carry sequence, type and fields followed by a star and CRC-16/CCITT-FALSE. E carries sample, class, heuristic confidence, height, scatter, area, width and rebound. Divide the last five by 65536. Classes 0 through 6 represent unknown, RBC, platelet, coincidence, off-axis, giant platelet and fragment.
S carries flags, peak depth, losses, events, pairs, accepted RBC and platelet counts, corrected RBC count, MCV, RDW and MPV. P gives corrected platelet count. H gives channel, bin and count. F invalidates the run.

## Documentation
See [Architecture](documentation/Architecture.pdf), [failure analysis](documentation/FMEA.pdf), [technical report](documentation/Technical_Report.pdf) and [presentation](documentation/Presentation.pptx).

## Third-party sources
FreeRTOS Kernel V11.1.0 subset from https://github.com/FreeRTOS/FreeRTOS-Kernel at dbf70559b27d39c1fdb68dfb9a32140b6a6777a0 under vendor/LICENSE.md. Windows process priority uses NORMAL_PRIORITY_CLASS. firmware/timeapi.h supports older MinGW multimedia headers.
