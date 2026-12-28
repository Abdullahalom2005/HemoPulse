# HemoPulse | INNOVOLT PS01

Dual-channel, fixed-point pulse detection and cell classification. Academic simulation using synthetic data only. No clinical claims.

[Technical report](documentation/Technical_Report.pdf) · [Architecture](documentation/Architecture.pdf) · [Failure modes](documentation/FMEA.pdf) · [Acceptance results](results/acceptance.csv)

## Start here

On Windows use Python 3.10+ with Tk, MinGW GCC and G++, and GNU size on PATH. Run from this folder on a multicore machine. The Win32 FreeRTOS port and kernel sources are included. No Python packages are needed. Avoid running multiple commands concurrently since they share build files.

```powershell
python build.py check
python build.py demo
```

The first command builds the release and compares all three pipelines. In the dashboard select **compound** for simultaneous clog and dilution warnings, **mixed** for ambiguous events and **fault** for withheld counts. See the lowest-confidence event and its measured features. Close the window before rebuilding.

| Command | Purpose |
|---|---|
| `python build.py` | Build the release, including the DMA ownership test |
| `python build.py verify` | Full regression suite, including historical controls and host-only reconstruction tests |
| `python build.py judge` | Run acceptance, training, timing, ARM link and budget checks. Also requires GNU Arm Embedded toolchain with newlib |
| `python tests/budget.py results` | Check the recorded timing, throughput and memory evidence without rebuilding |
| `python build.py package` | Produce build/HemoPulse-PS01.zip with source, tests, vendor licenses, reports and reviewed results |
| `python build.py reference` | Build the original lightweight reference |

After building, pass the same binary file to `build/hemopulse.exe input.bin`, `build/replay.exe input.bin` and `build/behavior.exe input.bin`. The C replay also accepts a calibration file with reference volume and five peak codes, for example `80 1278 1279 1280 1281 1282`. Its optional final parameter fixes scatter lag at 0–10 samples. Equivalence tests use nominal gain and automatic alignment.

## Recorded evidence

The submission uses the **adaptive detector on the permitted Windows host simulation**. A mock ADC fills two ordered DMA halves. The highest-priority capture task owns detection and queues pulse descriptors. Only the classifier task consumes waveforms. A separate UART task emits events and summaries. The C++ scheduler independently drives the same arithmetic kernels. It models a hypothetical 316 cycles per pair plus 1,200 per event, excluding telemetry and context switches. This conservative scenario exceeds 96 cycles per pair at 480 MHz. It is separate from the host timings.

| Check | Observed result |
|---|---|
| [Equivalence](results/acceptance.csv) | 92 matching C, C++ and FreeRTOS replays including malformed input, faults and end-of-file handling |
| [Accuracy](results/accuracy.csv) | 6,480/6,480 labels across nine synthetic cases at three noise levels. Mixed case 720/720 against 207/720 with the two-class threshold |
| Throughput | 10,000/10,000 in one simulated second and 2,000/2,000 in a 100 ms burst. Zero queue loss, peak depths 1 and 2 |
| [Processing](results/cost.csv) | Peak classification 10.7 us per window. Peak acquisition 43.6 us per 256 pairs. Compute load 12.57–13.87% |
| [Linked images](results/linked.csv) | 25,360 bytes SRAM including stacks and buffers. M4 flash 14,176 bytes and M7 flash 14,160 bytes |
| [Quantisation](results/thresholds.json) | Zero percentage points lost across 1,545 validation examples for the overlap-zone scatter thresholds |
| [Coincidence](results/separation.csv) | Exact mixed groups improved from 144 to 171 of 180. Triples improved from 141 to 172. Platelet pairs reached 50/180 and fully hidden pairs 0/180 |

Windows QueryPerformanceCounter timed the release kernels using GCC 6.3.0 -O2 on an AMD Ryzen 7 7435HS (reported 3,094 MHz). Classification includes separation, decisions and statistics. Compute load divides summed kernel time by simulated stream duration. These measurements exclude file access, RTOS scheduling, UART and dashboard work. Host preemption can change peaks. A new overrun fails the judge command. Generated evidence goes to build/ and leaves the reviewed results intact.

The simulated clock advances at idle priority. Only tested streams have zero-loss evidence. Three occupied waveform slots can cause an earlier failure than the 128-entry ring. The system withholds totals on waveform loss. The ARM linker checks include static FreeRTOS objects, task stacks and a 2 KiB exception stack. They do not demonstrate target timing or actual stack high-water marks. The gated detector and offline reconstruction experiments are excluded from the release. No physical 5 MSPS guarantee is made.

## Signal and scoring

![Impedance and optical scatter traces showing a 2.17 fL pulse surrounded by larger single-channel spikes](documentation/dsp-signal.png)

The tall spikes occur on one channel at a time. The small pulse near the middle crosses both orange thresholds together. Green shading marks the interval when the experimental C detector confirms the pulse. The trace comes from the combined synthetic case, seed 41, event 51. Time zero marks the generator's onset. Filtering and confirmation introduce a short delay.

The generator packs impedance then optical scatter, baseline 512 and nominal gain 16 codes/fL. Normal RBC sizes use a clipped Gaussian around 90 fL, platelets span 2–19 fL and ambiguous events span 26–40 fL. Intervals are 500 pairs normally, 1,000 at low rate and 250 in bursts. A clog triples the interval and widens the pulse. The temporary obstruction test is a proxy and cannot distinguish bubbles from clogs. See [generator](simulation/generate.py) and [test seeds](tests/submission.py).

The adaptive detector uses median filtering, four-sample smoothing, dual confirmation and a moving baseline. At 5 MSPS five samples equal one microsecond. Heights saturate below 256 fL. Inputs, features and thresholds use integer arithmetic, with Q16.16 for scaled quantities and wider intermediate products. Ratios resolve giant platelets and fragments from 22 to below 46 fL. Ambiguous cases stay unknown. [Scores](results/confidence.csv) are heuristic ranks, not probabilities. [Offline quantization](results/thresholds.json) lost zero percentage points on 1,545 synthetic validation examples. Neither result predicts unseen accuracy.

## Source map

| Team | Files and responsibilities |
|---|---|
| Member 1 | firmware/submission.c, dma.h, ring_buffer.c, FreeRTOSConfig.h and target/ implement scheduling, ownership and the simulated ARM image |
| Member 2 | firmware/adaptive_dsp.c, channel_sync.c, overlap.c, calibration.c and dsp.c implement filtering, alignment, segmentation and calibrated features |
| Member 3 | firmware/classifier.c, classifier_thresholds.h, statistics.c, anomaly.c and simulation/train_classifier.py implement decisions, quality and indicators |
| Member 4 | model/adaptive.cpp, simulation/generate.py, advanced_reference.py and tests/ generate inputs, compare outputs and measure cost |
| Member 5 | firmware/uart.c, dashboard/ and documentation/ provide CRC framing, inspection and reporting |

The original firmware/main.c and model/model.cpp are controls. The release uses firmware/submission.c and model/adaptive.cpp. The build includes a FreeRTOS V11.1.0 subset under [the MIT license](vendor/LICENSE.md) with Win32 and integer-only ARM ports.

## Data format
Each sample pair contains two little-endian 16-bit words with 12-bit impedance and scatter. Nominal baseline is 512. Volume gain is 16 codes/fL. ADC rate is 5 MSPS per channel.
UART lines carry sequence, type and fields followed by a star and CRC-16/CCITT-FALSE. E carries sample, class, heuristic confidence, height, scatter, area, width and rebound. Divide the last five by 65536. Classes 0 through 6 represent unknown, RBC, platelet, coincidence, off-axis, giant platelet and fragment.
S carries flags, peak depth, losses, events, pairs, accepted RBC and platelet counts, corrected RBC count, MCV, RDW and MPV. P gives corrected platelet count. H gives channel, bin and count. F invalidates the run.


Release success ends with T containing the two sized histogram totals. The dashboard requires a completion frame and verifies event and bin totals. F terminates a failed run without counts. Frame confidence is a heuristic rank. Each E includes the contributing measurements. A count-only recovered RBC scores 50 and never enters size histograms.

Release programs return 0 on a completed run, 1 on invalid input, failed channels, capture stalls or data loss, and 2 for invalid arguments or inaccessible input. A rejected individual pulse can carry UNRELIABLE while other events remain valid. Treat the entire run as invalid on F or a missing terminal frame.

## Third-party sources

FreeRTOS Kernel V11.1.0 subset from https://github.com/FreeRTOS/FreeRTOS-Kernel at dbf70559b27d39c1fdb68dfb9a32140b6a6777a0. The ARM image uses the ARM_CM3 GCC port on the common integer instruction set of Cortex-M4/M7 with soft ABI and no floating-point context. Windows uses normal process priority. firmware/timeapi.h supports older MinGW multimedia headers.
