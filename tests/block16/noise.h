#pragma once
#include "acquisition.h"
#define HIGH_NOISE (1u<<16)
_Static_assert(sizeof(fault)==4 && sizeof(p.qc)==2 && sizeof(((Event*)0)->qc)==2,
               "Run flags must remain separate from event QC");
