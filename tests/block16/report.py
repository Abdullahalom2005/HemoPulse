import csv,sys
from collections import Counter
def read(path):
    with open(path) as f:return list(csv.DictReader(f))
a,b=map(read,sys.argv[1:3])
if len(a)!=600 or len(b)!=600:raise RuntimeError('Incomplete matrix')
counts=Counter()
for x,y in zip(a,b):
    if any(x[k]!=y[k] for k in ['seed','noise','level','truth','gain']):raise RuntimeError('Pair mismatch')
    level=int(x['level'])
    want=('S' if level<=16 else 'F' if level==20 else '-') if x['noise']=='uniform' else {6:'S',10:'F'}.get(level,'-')
    if want!='-':
        for key,flags in [('trailer','flags'),('blankTrailer','blankFlags')]:
            if x[key]!=want or bool(int(x[flags])&65536)!=(want=='F'):raise RuntimeError(x)
        counts[x['noise'],want]+=1
print(counts)
print('PLT noise level variant matched extra mean_width_us mean_area_fL_us width_MAE_pct area_MAE_pct')
for dist,levels in [('uniform',range(1,21)),('gauss',[2,4,6,8,10])]:
    for level in levels:
        for label,table in [('v5',a),('reference',b)]:
            rows=[r for r in table if r['truth']=='PLT' and r['noise']==dist and int(r['level'])==level]
            def total(k):return sum(float(x[k]) for x in rows)
            n=total('matched')
            print(dist,level,label,int(n),int(total('extra')),*[round(4*(1+total(k)/n),3) for k in ('sumW','sumA')],
                  *[round(100*total(k)/n,2) for k in ('absW','absA')])
