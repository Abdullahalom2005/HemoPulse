"""Render measured overlap replays. Requires Pillow and Arial."""
import subprocess
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tempfile import TemporaryDirectory
from PIL import Image,ImageDraw,ImageFont
from overlap_challenge import ROOT,generate,decode,PAIR,GAP

img=Image.new('RGB',(1500,930),'white')
draw=ImageDraw.Draw(img)
navy,green,amber='#142F48','#00796B','#B45019'

def text(x,y,msg,size=22,bold=False,color=navy,anchor='la'):
    font=ImageFont.truetype('arialbd.ttf' if bold else 'arial.ttf',size)
    draw.text((x,y),msg,font=font,fill=color,anchor=anchor)

text(60,38,'Which overlapping pulses can HemoPulse separate?',43,True)
text(60,113,'Synthetic input, seed 2517. Vertical marks show the C detector’s reported event starts.',23)
for x,col,label in [(60,green,'Impedance'),(300,amber,'Optical scatter')]:
    draw.line((x,183,x+45,183),col,5)
    text(x+57,168,label)
text(650,168,'Vertical scale in ADC codes above baseline',21)
cases=[('mixed','Red cell and platelet'),('triple','Three red cells'),
       ('deep_m','Single off-axis pulse'),('hidden','Platelet buried under a red cell')]
with TemporaryDirectory(dir=ROOT/'build') as tmp:
    for idx,(case,title) in enumerate(cases):
        data,truth=generate(case,2517,4)
        path=Path(tmp)/'demo.bin'
        path.write_bytes(data)
        rows=decode(subprocess.check_output([ROOT/'build/overlap.exe',path]))
        events=[e for e in rows if e[0]=='E' and e[1]<GAP]
        names={1:'RBC',2:'PLT',4:'off-axis'}
        x=100+idx%2*715
        y=278+idx//2*345
        text(x-40,y-49,title,26,True)
        def X(t):return x+(t-50)*6.6
        def Y(v):return y+174-v/1600*174
        for v in (0,800,1600):
            draw.line((x,Y(v),X(140),Y(v)),'#D6E2E7',2)
            text(x-10,Y(v),str(v),16,anchor='rm')
        for t in range(50,141,15):
            text(X(t),y+185,str(t),17,anchor='ma')
        for e in events:
            for a in range(y,y+170,9):
                draw.line((X(e[1]),a,X(e[1]),a+4),navy,2)
        samples=list(PAIR.iter_unpack(data))
        for k,col in [(0,green),(1,amber)]:
            draw.line([(X(t),Y(samples[t][k]-512)) for t in range(50,141)],col,4)
        output=' + '.join(names[e[2]] for e in events)
        if case=='hidden':output+=' only (platelet missed)'
        text(x,y+220,'Detector output: '+output,21,True,amber if case=='hidden' else green)
text(750,887,'Sample index at 5 million pairs per second',20,anchor='ma')
img.save(ROOT/'documentation/overlap.png')
