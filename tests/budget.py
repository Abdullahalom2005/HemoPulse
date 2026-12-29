"""Reject deadline misses instead of replacing peaks with averages."""
import csv
from pathlib import Path
import sys

def check(folder):
    def read(name,key="case"):
        with (folder/(name+'.csv')).open() as file:
            return {row[key]:row for row in csv.DictReader(file)}
    errors=[]
    timing=read('cost')
    acceptance=read('acceptance')
    accuracy={(r['case'],r['noise']):r for r in csv.DictReader((folder/'accuracy.csv').read_text().splitlines())}
    for case,expected in [('steady',10000),('burst',2000)]:
        row=acceptance[case+'_2']
        labels=accuracy[case,'2']
        if (row['status']!='S' or int(row['events'])!=expected or int(row['lost']) or
            int(row['exit']) or int(labels['dual_correct'])!=expected or
            int(timing[case]['events'])!=expected or int(row['depth'])>6):
            errors.append(case+' throughput or event loss')
    for case in ('steady','burst','triple'):
        row=timing[case]
        if row['stage']!='dma_half' or int(row['peak_ns'])>51200:
            errors.append(case+' capture over 51.2 us')
        if int(row['peak2_ns'])>15000:errors.append(case+' classification over 15 us')
        if float(row['compute_pct'])>=100:errors.append(case+' compute overload')
        print(case,'DMA peak ns',row['peak_ns'],'classification peak ns',row['peak2_ns'],
              'compute %',row['compute_pct'])
    paced=read('pacing')
    for name in ('steady','burst','triple','short'):
        row=paced[name]
        if (int(row['dma_misses']) or int(row['slots_required'])>6 or
            int(row['tx_required'])>128 or int(row['outstanding'])):
            errors.append(name+' periodic replay overload')
    if int(paced['blocked']['slots_required'])<=6 or int(paced['tx']['tx_required'])<=128:
        errors.append('stall controls failed to expose overload')
    linked=read('linked','core')
    for cpu in ('cortex-m4','cortex-m7'):
        row=linked[cpu]
        if int(row['ram'])>=32768:errors.append(cpu+' exceeds SRAM')
        print(cpu,'RAM bytes',row['ram'],'flash bytes',row['flash'])
    if errors:raise SystemExit('Failed checks - '+', '.join(errors))
    print('Measured host workloads and ARM link budgets passed. No physical WCET claim.')

if __name__=='__main__':
    check(Path(sys.argv[1] if len(sys.argv)>1 else 'build'))
