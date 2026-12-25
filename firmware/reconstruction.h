#pragma once
#include "dsp.h"
enum { SINGLE, VALLEY_SPLIT, TEMPLATE_FIT, SCATTER_RESIDUAL };
enum { LOW_SIGNAL=1, IMBALANCE=2, TRUNCATED=4, BAD_ADC=8, AMBIGUOUS=16,
       BASELINE_SHIFT=32, BAD_WIDTH=64, CLIPPED=128 };
typedef struct {int score, reasons;} Quality;
int reconstruct(Pulse source,Pulse out[3],int *method);
Quality quality(Pulse p,int noise,unsigned flags,int incomplete,int method);
