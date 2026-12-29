"""Desktop replay of the reference or integrated host pipeline."""
from pathlib import Path
from tkinter import Tk, Canvas, StringVar, ttk
import argparse,sys,subprocess
from uart_decoder import run_replay,flags
from visualization import draw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'simulation'))
from generate import generate

def replay(case,pipeline='rtos'):
    generate(case,2,44)
    rows,_=run_replay(pipeline)
    s=next(r for r in rows if r[0] in ('S','F'))
    msg=flags(s[1])
    if s[0]=='F':
        msg+=' | Counts withheld'
    else:
        corrected=next(r[1] for r in rows if r[0]=='P')
        msg+=f' | Raw RBC {s[6]}   PLT {s[7]}   Corrected RBC {s[8]}   PLT {corrected}\n   MCV {s[9]/65536:.1f}   RDW {s[10]/65536:.1f}%   MPV {s[11]/65536:.1f}'
    return rows,msg

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pipeline',choices=['hemopulse','replay','rtos','integrated','integrated_fast'],default='rtos')
    pipeline=parser.parse_args().pipeline
    root=Tk()
    root.title(f'HemoPulse | Synthetic replay | {pipeline}')
    bar=ttk.Frame(root,padding=14)
    bar.pack(fill='x')
    ttk.Label(bar,text='HemoPulse',font=('Segoe UI',18,'bold')).pack(side='left')
    case=StringVar(value='compound')
    ttk.Combobox(bar,textvariable=case,state='readonly',values='normal mixed micro macro wide low clog compound drift fault burst'.split()).pack(side='left',padx=25)
    status=StringVar()
    notice=ttk.Label(root,textvariable=status,justify='center',wraplength=880,font=('Segoe UI',11))
    notice.pack(pady=5)
    detail=StringVar()
    ttk.Label(root,textvariable=detail,justify='center',wraplength=880).pack()
    canvas=Canvas(root,width=900,height=495,bg='white')
    canvas.pack()
    def refresh():
        canvas.delete('all')
        try:
            rows,msg=replay(case.get(),pipeline)
            draw(canvas,Path('build/input.bin').read_bytes(),rows)
            failure=any(r[0]=='F' for r in rows)
            notice.configure(foreground='#a51c30' if failure else '#075e57')
            status.set(msg)
            detail.set('')
            events=[r for r in rows if r[0]=='E']
            if events and not failure:
                e=min(events,key=lambda r:r[3])
                label=['Unknown','RBC','Platelet','Pair','Off-axis','Giant platelet','Fragment'][e[2]]
                detail.set(f'Lowest score   {label}   {e[3]}/100   Sample {e[1]}   '
                           f'Height {e[4]/65536:.2f} fL   Scatter {e[5]/65536:.2f}   '
                           f'Area {e[6]/65536:.2f} fL us   Width {e[7]/65536:.2f} us'
                           + (f'   QC {flags(e[9])}' if len(e)>9 else ''))
        except (ValueError,OSError,subprocess.SubprocessError) as error:
            detail.set('')
            status.set(str(error))
    ttk.Button(bar,text='Run simulation',command=refresh).pack(side='left')
    root.after(100,refresh)
    root.mainloop()
