"""Plot generated lag versus causal C estimates, using Pillow and Windows Arial."""
from tempfile import TemporaryDirectory
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import subprocess
from PIL import Image,ImageDraw,ImageFont
from sync_challenge import ROOT,stream,delay

img=Image.new('RGB',(1440,895),'white')
draw=ImageDraw.Draw(img)
ink,blue,orange='#102D46','#006F69','#C14E1B'

def text(x,y,s,size=22,bold=False,anchor='la'):
    font=ImageFont.truetype('arialbd.ttf' if bold else 'arial.ttf',size)
    draw.text((x,y),s,font=font,fill=ink,anchor=anchor)

text(70,42,'How fast does the optical delay tracker respond?',44,True)
text(70,115,'Synthetic replay, seed 105. Each sample represents 0.2 microseconds.',25)
for x,color,name in [(70,orange,'Generated delay'),(450,blue,'Latest C estimate')]:
    draw.line((x,187,x+60,187),color,6)
    text(x+80,173,name,23,True)
for case,top,title in [('stepped',290,'Abrupt changes'),('drifting',610,'Gradual drift')]:
    data,truth,anchors=stream(case,105)
    with TemporaryDirectory(dir=ROOT/'build') as tmp:
        path=Path(tmp)/'pairs.bin'
        path.write_bytes(data)
        proc=subprocess.run([ROOT/'build/sync_log.exe',path],capture_output=True,check=True)
    updates=[tuple(map(int,line.split(b','))) for line in proc.stderr.splitlines()]
    text(70,top-54,title+'   /   samples',23,True)
    def X(i):return 122+10*i
    def Y(n):return top+180-18*n
    for n in range(0,11,2):
        draw.line((X(0),Y(n),X(120),Y(n)),'#D5E3E9',2)
        text(97,Y(n),str(n),19,anchor='rm')
    for i in range(0,121,15):
        text(X(i),top+199,str(i),18,anchor='ma')
    for generated,color,width in [(True,orange,8),(False,blue,4)]:
        last=0
        for i,(start,_,_) in enumerate(truth):
            n=delay(case,i) if generated else max(((t,v) for t,v in updates if t<=start),default=(0,0))[1]
            draw.line((X(i),Y(last),X(i),Y(n),X(i+1),Y(n)),color,width)
            last=n
text(722,853,'Event index at pulse onset',21,anchor='ma')
img.save(ROOT/'documentation/sync-tracking.png')
