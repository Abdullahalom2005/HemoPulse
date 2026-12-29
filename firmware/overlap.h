#pragma once
#include "dsp.h"
// Single producer, single consumer. The release uses six
// slots. Reconstruction remains synchronous and reads the arrays directly.
#ifndef RECONSTRUCT
#ifndef WAVE_SLOTS
#ifdef HP_RELEASE
#define WAVE_SLOTS 6
#else
#define WAVE_SLOTS 3
#endif
#endif
int overlap_seal(unsigned start);
void overlap_cancel(void);
unsigned overlap_skipped(void);
#endif
void overlap_sample(int index,int impedance,int scatter);
int overlap_split(const Pulse *source,Pulse parts[3]);
#ifdef RECONSTRUCT
const int *window_samples(int optical);
int window_noise(void);
#endif
