#pragma once
#include "dsp.h"
#define HP_CAPACITY 128
#define READ(x) __atomic_load_n(&(x),__ATOMIC_ACQUIRE)
#define WRITE(x,y) __atomic_store_n(&(x),(y),__ATOMIC_RELEASE)

extern unsigned in,out,peak,lost,fault;
extern Pulse ring[HP_CAPACITY],p;
extern int active;
void publish(void);
void capture(Sample);
void Classify_Task(void *);

