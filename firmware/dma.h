#pragma once
#include "acquisition.h"

// Adapted from Member 1 fd46c60. The producer owns produced and the
// capture task owns consumed. A zero-length EOF has its own descriptor.
enum { HALF=256, DMA_FREE=0, DMA_FILLING, DMA_READY, DMA_READING };
typedef struct {
    unsigned state, seq, count, flags;
    Sample pairs[HALF];
} DmaHalf;
typedef struct {
    DmaHalf half[2];
    unsigned produced, consumed;
    volatile unsigned irq;
} Dma;

static inline DmaHalf *dma_begin(Dma *d,unsigned seq){
    DmaHalf *h=&d->half[seq&1];
    if(seq!=d->produced || READ(h->state)!=DMA_FREE)return NULL;
    WRITE(h->state,DMA_FILLING);
    return h;
}
static inline int dma_complete(Dma *d,unsigned seq,unsigned count,unsigned flags){
    DmaHalf *h=&d->half[seq&1];
    if(seq!=d->produced || READ(h->state)!=DMA_FILLING || count>HALF)return 0;
    h->count=count;
    h->flags=flags;
    h->seq=seq;
    d->produced++;
    WRITE(h->state,DMA_READY);
    __atomic_fetch_or(&d->irq,1u<<(seq&1),__ATOMIC_RELEASE);
    return 1;
}
static inline DmaHalf *dma_take(Dma *d){
    DmaHalf *h=&d->half[d->consumed&1];
    if(!(READ(d->irq)&(1u<<(d->consumed&1))) ||
       READ(h->state)!=DMA_READY || h->seq!=d->consumed)return NULL;
    WRITE(h->state,DMA_READING);
    return h;
}
static inline void dma_release(Dma *d){
    unsigned index=d->consumed++&1;
    __atomic_fetch_and(&d->irq,~(1u<<index),__ATOMIC_RELEASE);
    WRITE(d->half[index].state,DMA_FREE);
}
