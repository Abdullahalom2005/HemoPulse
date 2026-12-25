#include "dsp.h"
// ADC codes per fL at the nominal gain.
int volume(int peak){return peak/GAIN;}

