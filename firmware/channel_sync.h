#pragma once
#include "dsp.h"
// Return the latest estimated scatter lag in sample pairs, 0 before lock.
unsigned sync_block(const Sample *block,unsigned count,int bz,int bs);
void service_sync(const Sample *block,unsigned count);
