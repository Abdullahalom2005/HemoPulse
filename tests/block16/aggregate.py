import csv,itertools,sys
with open(sys.argv[1]) as f,open(sys.argv[2],'w',newline='') as o:
    w=csv.writer(o)
    labels='matched correct extra blank high unknown RBC PLT pair axis giant fragment'.split()
    w.writerow(['noise','level','gain','truth','withheld',*labels,'recall_pct','class_pct','biasH','biasA','biasW','maeH','maeA','maeW'])
    key=lambda r:(r['noise'],int(r['level']),int(r['gain']),r['truth'])
    for k,g in itertools.groupby(sorted(csv.DictReader(f),key=key),key=key):
        rows=list(g)
        def total(l):return sum(float(r[l]) for r in rows)
        w.writerow([*k,sum(r['trailer']=='F' for r in rows),*[int(total(l)) for l in labels],
                    *[round(total(l)/len(rows)/2,3) for l in ('matched','correct')],
                    *[round(100*total(l)/total('matched'),3) if total('matched') else '' for l in 'sumH sumA sumW absH absA absW'.split()]])
