"""Optional alternative to ARM GCC. Pass absolute path to Zig as argument."""
import sys, subprocess as sp
import support as r
import profile5
zig=sys.argv[1]
original=sp.run
def launch(cmd,**kw):
    if cmd[0]==r.ARM:
        cmd=[zig,'cc','-fno-lto','-target','thumb-freestanding-eabi','-mcpu=cortex_m7',
             '-I'+str(r.HERE/'headers')]+[x for x in cmd[1:] if x not in ('-lc','-lgcc','-nostdlib','-mthumb','-mcpu=cortex-m7')]
    return original(cmd,**kw)
if __name__=='__main__':
    sp.run=launch
    profile5.main()
