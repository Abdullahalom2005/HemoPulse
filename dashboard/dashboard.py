"""Desktop replay of the Windows FreeRTOS build."""
from pathlib import Path
from tkinter import Tk, Canvas, StringVar, ttk
import sys,subprocess
from uart_decoder import decode,flags
from visualization import draw
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'simulation'))
from generate import generate

def replay(case):
    generate(case,2,44)
    data=subprocess.check_output(['build/rtos.exe','build/input.bin'],timeout=30)
    rows=decode(data)
    Path('build/rtos.uart').write_bytes(data)
    s=next(r for r in rows if r[0] in ('S','F'))
    msg=flags(s[1])
    if s[0]=='F':
        msg+=' | Counts withheld'
    else:
        msg+=f' | RBC {s[6]}   PLT {s[7]}   MCV {s[9]/65536:.1f}   RDW {s[10]/65536:.1f}%   MPV {s[11]/65536:.1f}'
    return rows,msg

if __name__=='__main__':
    root=Tk()
    root.title('HemoPulse | Synthetic replay')
    bar=ttk.Frame(root,padding=14)
    bar.pack(fill='x')
    ttk.Label(bar,text='HemoPulse',font=('Segoe UI',18,'bold')).pack(side='left')
    case=StringVar(value='compound')
    ttk.Combobox(bar,textvariable=case,state='readonly',values='normal mixed micro macro wide low clog compound drift fault burst'.split()).pack(side='left',padx=25)
    status=StringVar()
    ttk.Label(root,textvariable=status).pack()
    canvas=Canvas(root,width=900,height=495,bg='white')
    canvas.pack()
    def refresh():
        canvas.delete('all')
        try:
            rows,msg=replay(case.get())
            draw(canvas,Path('build/input.bin').read_bytes(),rows)
            status.set(msg)
        except (ValueError,OSError,subprocess.SubprocessError) as error:
            status.set(str(error))
    ttk.Button(bar,text='Run simulation',command=refresh).pack(side='left')
    root.after(100,refresh)
    root.mainloop()
