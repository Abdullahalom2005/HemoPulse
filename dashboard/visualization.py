import struct

def draw(canvas,data,rows):
    canvas.delete('all')
    pairs=list(struct.iter_unpack('<HH',data[:4000]))
    for ch,color in enumerate(('#00796f','#d46129')):
        y=150+ch*145
        canvas.create_text(25,y-120,text=['Impedance','Scatter'][ch]+'   /   first 200 us',anchor='w')
        pts=[(25+i*.84,y-v/4096*105) for i,v in enumerate(x[ch] for x in pairs)]
        if len(pts)>1:canvas.create_line(*pts,fill=color,width=2)
        if any(r[0]=='F' for r in rows):
            if ch==0:canvas.create_text(450,385,text='Run rejected. Histograms withheld.',fill='#a51c30')
            continue
        bins={r[2]:r[3] for r in rows if r[0]=='H' and r[1]==ch}
        x=25+ch*435
        canvas.create_text(x,320,text=['RBC','Platelet'][ch]+' histogram (fL)',anchor='w')
        span=max([160,50][ch],max(bins,default=0)+1)
        for b,n in bins.items():
            left=x+b*390/span
            canvas.create_rectangle(left,455-110*n/max(bins.values()),left+360/span,455,fill=color,outline='')
        for i in range(6):
            canvas.create_text(x+i*78,468,text=str(i*span//5))
