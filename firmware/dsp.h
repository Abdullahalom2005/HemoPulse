#pragma once

#include <stdint.h>
#include <limits.h>
#include <stdio.h>
#include "fixed_point.h"
#include <stdlib.h>

#define GAIN 16
#define LOSS_PERCENT 5
typedef struct {uint16_t z,s;} Sample;
typedef struct {uint32_t start; int16_t n; uint16_t qc; int h,s,valley,rise; int64_t sum;} Pulse;
typedef struct {uint32_t t; int h,s,a,w,r,kind; int16_t confidence; uint16_t qc;} Event;
enum {UNKNOWN,RBC,PLT,PAIR,AXIS,GIANT,FRAGMENT};
enum {ZFAIL=1,SFAIL=2,ZDRIFT=4,SDRIFT=8,CLOG=16,DILUTE=32,MICRO=64,MACRO=128,WIDE=256,LOSS=512};
enum {RECOVERED=1024,COUNT_ONLY=2048,NO_WAVE=4096,UNRELIABLE=8192,INPUT_ERROR=16384,CAPTURE_STALLED=32768};
enum {FATAL_FLAGS=ZFAIL|SFAIL|LOSS|NO_WAVE|INPUT_ERROR|CAPTURE_STALLED};
enum {MIN_WIDTH=4,AXIS_WIDTH=22,PAIR_WIDTH=32,MIN_SQI=60
#ifdef HP_RELEASE
 ,WINDOW_LIMIT=112
#else
 ,WINDOW_LIMIT=96
#endif
};
typedef struct {
 unsigned hist[2][256],count[2],pairs[2],total,flags,last,gap,width;
 unsigned sized[2],timed,interrupted;
 int64_t sum[2],sq;
} Stats;

#ifdef __cplusplus
extern "C" {
#endif
extern Stats stats;
void frame(const char *,...);
void monitor(Sample,int,int,unsigned *);
void emit(Event);
void summary(int,unsigned,unsigned);
void record_event(Event);
Event features(Pulse);
Event decide(Pulse);
Event qualify(Event,int);
void track_timing(Stats *,Event);
int volume(int);
#ifdef DSP_EXPERIMENT
int align_optical(unsigned samples);
int calibrate(const int peaks[5], int reference_fl);
int area_q16(int64_t sum);
#endif
#ifdef __cplusplus
}
#endif

