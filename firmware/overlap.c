#include "overlap.h"

#ifdef RECONSTRUCT
static int z[WINDOW_LIMIT],s[WINDOW_LIMIT];
const int *window_samples(int optical){return optical?s:z;}
#else
// Single producer and single FIFO consumer. Producer owns put and writing.
// Consumer owns take and the two read pointers. Publish ready before
// enqueueing the Pulse and return the slot only after the last sample read.
typedef struct { int z[WINDOW_LIMIT],s[WINDOW_LIMIT]; unsigned stamp,ready; } Slot;
static Slot slots[WAVE_SLOTS];
static unsigned put,take,skipped;
static Slot *writing;
static const int *z,*s;

int overlap_seal(unsigned start){
    if(!writing){
        __atomic_fetch_add(&skipped,1,__ATOMIC_RELAXED);
        return 0;
    }
    writing->stamp=start;
    __atomic_store_n(&writing->ready,1,__ATOMIC_RELEASE);
    if(++put==WAVE_SLOTS)put=0;
    writing=NULL;
    return 1;
}
void overlap_cancel(void){writing=NULL;}
unsigned overlap_skipped(void){return __atomic_load_n(&skipped,__ATOMIC_RELAXED);}
#endif

void overlap_sample(int index,int impedance,int scatter){
    if(index<0 || index>=WINDOW_LIMIT)return;
#ifndef RECONSTRUCT
    if(!index)writing=__atomic_load_n(&slots[put].ready,__ATOMIC_ACQUIRE)?NULL:&slots[put];
    if(!writing)return;
    writing->z[index]=impedance>0?impedance:0;
    writing->s[index]=scatter>0?scatter:0;
#else
    z[index]=impedance>0?impedance:0;
    s[index]=scatter>0?scatter:0;
#endif
}

static int envelope(const int *v,int i,int n){
    int a=i?v[i-1]:v[i], b=i+1<n?v[i+1]:v[i];
    return (a+2*v[i]+b)>>2;
}

static int valley(int a,int b,int n,int require_signature){
    if(b-a<7)return -1;
    int k=a+1;
    for(int i=a+2;i<b;i++)
        if(envelope(z,i,n)<envelope(z,k,n))k=i;
    if(k-a<2 || b-k<2)return -1;
    int za=envelope(z,a,n),zb=envelope(z,b,n);
    int sa=envelope(s,a,n),sb=envelope(s,b,n);
    int hz=za<zb?za:zb, hs=sa<sb?sa:sb;
    int vz=envelope(z,k,n), vs=envelope(s,k,n);
    // Require two peaks on both channels and a depression above the noise floor.
    if(hz<16*Q || hs<12*Q || hz-vz<9*Q || hs-vs<7*Q)return -1;
    int64_t x=(int64_t)za*sb,y=(int64_t)zb*sa;
    // Equal optical signatures can indicate one off-axis event, including
    // unequal lobes. Widen the ambiguity band for low-amplitude peaks.
    int precision=hz>240*Q ? 40 : 16;
    if(require_signature && precision*(x>y?x-y:y-x)<=(x>y?x:y))return -1;
    int distinct=4*(x>y?x-y:y-x)>(x>y?x:y);
    // Similar optical ratios also occur in off-axis M shapes. Demand a
    // deeper valley in this case. Identical waveforms remain ambiguous.
#ifdef SUBMISSION
    // Two different optical signatures allow a shallower saddle.
    // For three peaks, independent valleys provide additional evidence.
    int percent=distinct?88:(require_signature?35:58);
#else
    int percent=distinct?75:35;
#endif
    if(100LL*vz>percent*(int64_t)hz || 100LL*vs>percent*(int64_t)hs)return -1;
    return k;
}

static Pulse segment(uint32_t t,int begin,int end){
    Pulse q={.start=t+begin,.n=end-begin};
    int high=0;
    for(int i=begin;i<end;i++){
        q.sum+=z[i];
        if(z[i]>q.h)q.h=z[i];
        if(s[i]>q.s)q.s=s[i];
        int v=i==begin?z[i]:envelope(z,i,end);
        if(i==begin || v>=high)high=q.valley=v;
        else{
            if(v<q.valley)q.valley=v;
            if(v-q.valley>q.rise)q.rise=v-q.valley;
        }
    }
    return q;
}

static int find_parts(const Pulse *source,Pulse parts[3],int require_signature){
    int n=source->n;
    if(n<11 || n>=WINDOW_LIMIT)return 0;
    int count=0,begin=0,peak=-1;
    for(int i=0;i<n-1;i++){
        int h=envelope(z,i,n);
        if(h<16*Q || (i && h<envelope(z,i-1,n)) || h<=envelope(z,i+1,n))continue;
        if(peak<0){peak=i;continue;}
        int cut=valley(peak,i,n,require_signature);
        if(cut<0){
            if(h>envelope(z,peak,n))peak=i;
            continue;
        }
        // No partial publication on over-capacity or too-short segments.
        if(count==2 || cut+1-begin<4 || n-cut-1<4)return 0;
        parts[count++]=segment(source->start,begin,cut+1);
        begin=cut+1;
        peak=i;
    }
    if(!count)return 0;
    parts[count++]=segment(source->start,begin,n);
    return count;
}

int overlap_split(const Pulse *source,Pulse parts[3]){
#ifndef RECONSTRUCT
    Slot *slot=&slots[take];
    if(!__atomic_load_n(&slot->ready,__ATOMIC_ACQUIRE) || slot->stamp!=source->start)return 0;
    z=slot->z;
    s=slot->s;
#endif
    // Two distinct valleys provide extra evidence unavailable in a doublet.
    // For a single valley, keep the optical ambiguity check.
    int count=find_parts(source,parts,0);
    if(count==2)count=find_parts(source,parts,1);
#ifndef RECONSTRUCT
    __atomic_store_n(&slot->ready,0,__ATOMIC_RELEASE);
    if(++take==WAVE_SLOTS)take=0;
#endif
    return count;
}
