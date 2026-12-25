#pragma once
#include "dsp.h"
// Return the latest estimated scatter lag in sample pairs, 0 before lock.
unsigned sync_step(Sample x,int bz,int bs);
