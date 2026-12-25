"""Vary seeds, gain and noise without changing the firmware thresholds."""
from bench import test
import csv

if __name__ == '__main__':
    with open('results/stress.csv','w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['case','seed','gain','noise','accuracy_pct','peak'])
        for seed in (301,703,998):
            for gain in (14,16,18):
                for case in ('mixed','normal','burst'):
                    noise=1+seed%3
                    row=test(case,noise,seed,gain)
                    writer.writerow([case,seed,gain,noise,row[3],row[7]])
