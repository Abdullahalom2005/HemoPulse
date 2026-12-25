#pragma once
#include <stdint.h>
#include <limits.h>
#define Q 65536
static inline int sat(int64_t x){return x>INT_MAX?INT_MAX:(int)x;}

