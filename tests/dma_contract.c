#include "dma.h"
#include <assert.h>
int main(void){
    Dma d={0};
    assert(!dma_take(&d) && !dma_begin(&d,1));
    for(unsigned round=0;round<2;round++){
        unsigned i=round?UINT_MAX:0;
        d.produced=d.consumed=i;
        DmaHalf *a=dma_begin(&d,i);
        assert(a && !dma_begin(&d,i) && !dma_take(&d));
        assert(!dma_complete(&d,i,257,0) && dma_complete(&d,i,256,0));
        DmaHalf *b=dma_begin(&d,i+1);
        assert(b && dma_complete(&d,i+1,0,INPUT_ERROR));
        assert(d.irq==3 && !dma_begin(&d,i+2));
        assert(dma_take(&d)==a && !dma_take(&d) && !dma_begin(&d,i+2));
        dma_release(&d);
        assert(dma_take(&d)==b && b->flags==INPUT_ERROR && !b->count);
        dma_release(&d);
        assert(!d.irq && !dma_take(&d));
    }
}
