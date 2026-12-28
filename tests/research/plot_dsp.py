"""Generate a PNG from a real trace of the synthetic challenge. Optional Pillow dependency."""
import subprocess
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tempfile import TemporaryDirectory
from PIL import Image, ImageDraw, ImageFont
from dsp_challenge import ROOT, PAIR, synth, decode

data,truth=synth('combined',41)
start,kind,volume=truth[50]
with TemporaryDirectory(dir=ROOT/'build') as tmp:
    path=Path(tmp)/'input.bin'
    path.write_bytes(data)
    result=subprocess.run([ROOT/'build/trace.exe',path],capture_output=True,check=True)
events=decode(result.stdout)
assert any(r[0]=='E' and r[2]==kind and abs(r[1]-start)<16 for r in events)
trace=[list(map(int,line.split(b','))) for line in result.stderr.splitlines()]
raw=list(PAIR.iter_unpack(data))
assert len(trace)==len(raw)
img=Image.new('RGB',(1440,940),'white')
draw=ImageDraw.Draw(img)
ink='#122E46'
teal='#007764'
orange='#B54A16'
grey='#7791AC'
def text(x,y,s,size=22,color=ink,bold=False,anchor='la'):
    font=ImageFont.truetype('arialbd.ttf' if bold else 'arial.ttf',size)
    draw.text((x,y),s,font=font,fill=color,anchor=anchor)

text(80,40,'HemoPulse    /    DSP experiment',22,teal,True)
text(80,84,'A small platelet pulse beside a larger noise spike',44,ink,True)
text(80,151,f'Combined test, seed 41     /     {volume:.2f} fL simulated platelet     /     5 million sample pairs per second',24)
for x,color,label in [(80,grey,'Raw minus baseline'),(425,teal,'Filtered signal'),(705,orange,'Start threshold'),(1020,'#BEEADC','Confirmed pulse')]:
    draw.line((x,227,x+48,227),color,8)
    text(x+60,214,label,21)
left,right=135,1360
indices=range(start-55,start+56)
def X(i):return left+(i-start+55)*(right-left)/110
for ch,(label,top) in enumerate([('Impedance',300),('Optical scatter',600)]):
    def Y(v):return top+(90-v)*2
    text(80,top-41,label+'  (ADC codes)',23,ink,True)
    for i in indices:
        if trace[i][7]:
            draw.rectangle((X(i),top,X(i+1),top+220),'#D8F5ED')
    for v in (-20,0,20,40,60,80):
        draw.line((left,Y(v),right,Y(v)),'#BCD1DC' if v==0 else '#E3EBF1',2)
        text(left-16,Y(v),str(v),18,anchor='rm')
    for offset in range(-50,51,10):
        x=X(start+offset)
        draw.line((x,top,x,top+220),'#E4EBEF',1)
        if ch:text(x,top+235,str(offset//5),19,anchor='ma')
    for n,color in enumerate([grey,orange,teal]):
        def value(i):
            return (raw[i][ch]-trace[i][1+ch]/65536,trace[i][5+ch]/65536,trace[i][3+ch]/65536)[n]
        points=[(X(i),Y(value(i))) for i in indices]
        assert all(top<=y<=top+220 for x,y in points)
        draw.line(points,color,3 if not n else 4)
text(740,885,'Time from generated pulse onset (microseconds)',22,anchor='ma')
img.save(ROOT/'documentation/dsp-signal.png')
