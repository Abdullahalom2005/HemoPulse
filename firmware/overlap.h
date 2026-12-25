#pragma once
#include "dsp.h"
// Each new candidate overwrites the previous window from index zero.
void overlap_sample(int index,int impedance,int scatter);
int overlap_split(const Pulse *source,Pulse parts[3]);
