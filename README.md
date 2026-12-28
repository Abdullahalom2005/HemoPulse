# HemoPulse
INNOVOLT PS01 academic simulation of impedance and optical pulse classification. Synthetic input only. No clinical use.

[One-page report](documentation/Technical_Report.pdf) · [Architecture](documentation/Architecture.pdf) · [Failure analysis](documentation/FMEA.pdf) · [Five-minute pitch](documentation/Presentation.pptx)

## Run the submission

Use Windows, Python 3.10+ with Tk, and MinGW GCC, G++ and GNU size on PATH. Use a multicore machine for the Win32 FreeRTOS port. No pip packages are needed for the demo or verification. Run from the project root with Python assertions enabled.

```powershell
python build.py demo
```

The demo builds the adaptive FreeRTOS application, C replay and C++ model. It opens the dashboard using **hemopulse**. Select **compound** and run to see the clog and dilution warnings together. Select **fault** to see counts and histograms withheld. Try **mixed** for the lowest-scoring event and its input features. All cases use seed 44 and noise of ±2 codes. Close the dashboard before using other tools that share build/input.bin.

| Command | What it does |
|---|---|
| `python build.py submission` | Builds without opening the GUI |
| `python build.py check` | Builds and checks the submission against synthetic truth, the C++ model and the previous FAST detector |
| `python build.py verify` | Also runs the legacy, DSP, fault, ownership and reconstruction regression suites |
| `python build.py cost` | Profiles Windows kernels and audits ARM objects. Requires the arm-none-eabi GNU toolchain |
| `python build.py` | Retains the original reference build for comparison |
| `python simulation/train_classifier.py` | Repeats the offline threshold fit and checks the header. Use --write-header only to deliberately retrain |

After building, pass a binary stream to `build/hemopulse.exe input.bin`, `build/replay.exe input.bin` or `build/behavior.exe input.bin`. The C replay also accepts a calibration text file with reference volume and five peak codes, for example `80 1278 1279 1280 1281 1282`. Its optional final parameter fixes scatter lag at 0–10 samples. Default equivalence tests use nominal gain and automatic alignment.

## What works and where it fails

The C host, Win32 FreeRTOS and C++ model produced identical decoded UART rows and exit codes on [89 replays](results/acceptance.csv). The C++ scheduler shares the numerical C kernels. Python independently checks truth and [floating-point error](results/fixed_error.csv). Generated measurements go to build/. The results directory holds the reviewed snapshots.

| Measured case | Result |
|---|---|
| [Nine scenarios at three noise levels](results/accuracy.csv) | 6,480 of 6,480 nominal labels correct. On mixed data the seven-class detector scored 720/720 and a two-class 30 fL threshold scored 207/720 |
| Stream and burst | 10,000 events in one simulated second and 2,000 in 100 ms, no queue losses. Peak queue depth 1 and 2 |
| [Overlaps](results/separation.csv) | Exact mixed groups rose from 144 to 171 of 180. Triples rose from 141 to 172 of 180. Only 50/180 platelet pairs and 0/180 buried pairs resolved exactly |
| Noisy channels | Shared and severe interference emitted 119 and 118 events for 120 inputs. No accepted cells in the tested blanks. Rejected triggers remain visible |
| [Gain variation](results/gain.csv) | Calibration restored 240/240 labels at gains 12 and 20. A sustained +200 common shift recovered. The mid-pulse fixture excluded one damaged event |
| [Host timing](results/cost.csv) | Steady mean 0.511 µs per classification window, maximum 26.7 µs. This exceeds the 15 µs limit. Capture plus sync also exceeded its 6.4 µs budget for 32 pairs |
| [ARM module audit](results/arm.csv) | M7 text 7,507 bytes, data plus BSS 9,248 bytes. Largest individual frame 568 bytes. Excludes the RTOS, driver, stacks and final link |

**Limits.** The host clock schedules another DMA half when the tasks are idle. It cannot establish continuous acquisition during downstream stalls. Three waveform slots can fill before the 128-entry FIFO. A fourth candidate without evidence invalidates totals. The 5 MSPS deadline, zero loss on arbitrary inputs and total ARM SRAM below 32 KB remain unproved. No physical hardware results are claimed.

Windows QueryPerformanceCounter measures capture and sync per 32 pairs and splitting, classification and statistics per window. The compute percentage divides accumulated time by simulated duration, excluding file I/O, telemetry and scheduling. The C++ budget scenario assumes 316 cycles per pair and 1,200 per emitted event. The first assumes one cycle per earlier emulated FAST instruction, the second uses the allowance at 80 MHz. Neither is a cycle measurement. At 480 MHz only 96 cycles are available per pair. The [offline 16-pair scan](results/blocks.csv) retained every tested start but selected nearly all severe-noise blocks and rebased twice without a step. It stays outside the detector.

## Signal and scoring

![Impedance and optical scatter traces showing a 2.17 fL pulse surrounded by larger single-channel spikes](documentation/dsp-signal.png)

The tall spikes occur on one channel at a time. The small pulse near the middle crosses both orange thresholds together. Green shading marks the interval when the experimental C detector confirms the pulse. The trace comes from the combined synthetic case, seed 41, event 51. Time zero marks the generator's onset. Filtering and confirmation introduce a short delay.

The generator packs impedance then optical scatter, baseline 512 and nominal gain 16 codes/fL. Normal RBC sizes use a clipped Gaussian around 90 fL, platelets span 2–19 fL and ambiguous events span 26–40 fL. Intervals are 500 pairs normally, 1,000 at low rate and 250 in bursts. A clog triples the interval and widens the pulse. The temporary obstruction test is a proxy and cannot distinguish bubbles from clogs. See [generator](simulation/generate.py) and [test seeds](tests/submission.py).

The adaptive detector uses median filtering, four-sample smoothing, dual confirmation and a moving baseline. At 5 MSPS five samples equal one microsecond. Heights saturate below 256 fL. Inputs, features and thresholds use integer arithmetic, with Q16.16 for scaled quantities and wider intermediate products. Ratios resolve giant platelets and fragments from 22 to below 46 fL. Ambiguous cases stay unknown. [Scores](results/confidence.csv) are heuristic ranks, not probabilities. [Offline quantization](results/thresholds.json) lost zero percentage points on 1,545 synthetic validation examples. Neither result predicts unseen accuracy.

## Repository map

| Location | Owner and purpose |
|---|---|
| firmware/main.c, acquisition.h, ring_buffer.c, FreeRTOSConfig.h | M1 scheduling, DMA simulation and FIFO. acquisition.c is the original control |
| firmware/adaptive_dsp.c, channel_sync.c, overlap.c, dsp.c, calibration.c, fixed_point.h | M2 capture, alignment, waveform splitting and feature scaling |
| firmware/pipeline.h, classifier.c, classifier_thresholds.h, statistics.c, anomaly.c | M2/M3 consumer, decisions, coincidence correction, histograms and warnings |
| simulation/ | M4 generator, M2 floating references and M3 offline training |
| model/adaptive.cpp, model/model.cpp | M4 submission scheduler and original model |
| tests/submission.py, cost.py, cost.c | M2–4 regression matrix, timing and ARM audit |
| firmware/uart.c, dashboard/ | M5 CRC frames, validation and display |
| documentation/, results/ | M5 presentation and technical evidence |
| tests/research/, results/history/, firmware/reconstruction.c | Optional experiments and older measurements. See [research history](documentation/Research.md). Plot scripts need Pillow and Arial |
| vendor/ | FreeRTOS kernel subset and Win32 port |

## Data format
Each sample pair contains two little-endian 16-bit words with 12-bit impedance and scatter. Nominal baseline is 512. Volume gain is 16 codes/fL. ADC rate is 5 MSPS per channel.
UART lines carry sequence, type and fields followed by a star and CRC-16/CCITT-FALSE. E carries sample, class, heuristic confidence, height, scatter, area, width and rebound. Divide the last five by 65536. Classes 0 through 6 represent unknown, RBC, platelet, coincidence, off-axis, giant platelet and fragment.
S carries flags, peak depth, losses, events, pairs, accepted RBC and platelet counts, corrected RBC count, MCV, RDW and MPV. P gives corrected platelet count. H gives channel, bin and count. F invalidates the run.


An F frame invalidates all totals even when the process exits successfully. Input errors, capture stalls, waveform loss and queue loss return 1. Invalid arguments or inaccessible files return 2. Corrupted or incomplete pulses never contribute sizing. A recovered count-only RBC scores 50. A run with a rejected individual pulse can still have a valid S summary for the accepted events.

## Third-party sources
FreeRTOS Kernel V11.1.0 subset from https://github.com/FreeRTOS/FreeRTOS-Kernel at dbf70559b27d39c1fdb68dfb9a32140b6a6777a0 under vendor/LICENSE.md. Windows process priority uses NORMAL_PRIORITY_CLASS. firmware/timeapi.h supports older MinGW multimedia headers.
