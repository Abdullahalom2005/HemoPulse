"""DMA-3N: ARM object audit of the current integration checkout.
Run from repository root with Python, pyelftools and arm-none-eabi-gcc.
No final link or timing measurement. The ARM entry is the file replay path.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib, re, subprocess as sp
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

UNITS='main adaptive_dsp channel_sync overlap dsp calibration classifier statistics anomaly uart ring_buffer'.split()
BASE=['-O2','-std=c11','-fno-common','-fstack-usage','-mthumb','-mfloat-abi=soft',
      '-Ifirmware','-DHP_ADAPTIVE_REPLAY','-DDSP_EXPERIMENT','-DAUTO_SYNC',
      '-DSHARED_GUARD','-DOVERLAP','-DWAVE_SLOTS=3']
STACKS=(3*384+256)*4
LIMIT=32768
CC='arm-none-eabi-gcc'

def require(ok,reason):
    if not ok:
        raise RuntimeError(reason)

def readobj(path,unit):
    rw=ro=0
    objects={}
    helpers=[]
    with path.open('rb') as stream:
        elf=ELFFile(stream)
        require(elf['e_machine']=='EM_ARM' and elf.elfclass==32,'Expected ARM32')
        for sec in elf.iter_sections():
            if sec['sh_flags']&2:
                if sec['sh_flags']&1:
                    rw+=sec['sh_size']
                else:
                    ro+=sec['sh_size']
        syms=elf.get_section_by_name('.symtab')
        funcs=[]
        for sym in syms.iter_symbols():
            if sym['st_shndx']=='SHN_UNDEF':
                if re.search(r'__aeabi_(?:[fd]|[uil]+2[fd])|__(?:add|sub|mul|div)(?:sf|df)3',sym.name):
                    raise RuntimeError('Check soft floating point helper '+sym.name)
                continue
            if sym['st_info']['type']=='STT_OBJECT':
                objects[sym.name.split('.')[0]]=sym['st_size']
            if sym['st_info']['type']=='STT_FUNC':
                funcs.append((sym['st_shndx'],sym['st_value']&~1,sym['st_size'],sym.name))
        for sec in elf.iter_sections():
            if not isinstance(sec,RelocationSection):
                continue
            linked=elf.get_section(sec['sh_link'])
            for rel in sec.iter_relocations():
                name=linked.get_symbol(rel['r_info_sym']).name
                if not re.fullmatch(r'__aeabi_u?ldivmod',name):
                    continue
                owners=[n for i,start,size,n in funcs if i==sec['sh_info'] and
                        start<=rel['r_offset']<start+size]
                helpers.append((unit,owners[0] if owners else '?',name))
    return rw,ro,objects,helpers,funcs

def audit(folder,cpu,fast):
    flags=BASE+['-mcpu='+cpu]+(['-DDSP_FAST'] if fast else [])
    rw=ro=0
    sizes={}
    calls=[]
    frames=[]
    code={}
    print('\n',cpu,'FAST' if fast else 'STANDARD',flush=True)
    for unit in UNITS:
        obj=folder/(unit+'.o')
        sp.run([CC,*flags,'-c','firmware/'+unit+'.c','-o',str(obj)],check=True)
        w,r,syms,helpers,funcs=readobj(obj,unit)
        rw+=w
        ro+=r
        calls+=helpers
        for name,n in syms.items():
            sizes[unit+'.'+name]=n
        for _,_,size,name in funcs:
            code[name]=size
        su=obj.with_suffix('.su')
        for row in su.read_text().splitlines():
            if not row.strip():
                continue
            label,n,kind=row.rsplit('\t',2)
            frames.append((int(n),unit+'.'+label.rsplit(':',1)[-1],kind))
    for key,n in [('main.dma',2048),('main.tx',4096),('ring_buffer.ring',4096),('overlap.slots',2328)]:
        require(sizes.get(key)==n,(key,sizes.get(key),n))
    print('Largest objects already included:',sorted(sizes.items(),key=lambda x:-x[1])[:6])
    print('Allocated object sections: RW',rw,'read-only incl code',ro)
    total=rw+STACKS
    print('Modeled stacks',STACKS,'subtotal',total,'32 KiB less subtotal',LIMIT-total)
    require(total<=LIMIT,'Partial SRAM subtotal exceeds budget')
    print('Individual compiler frames excluding callees:')
    require(frames,'Missing compiler stack report')
    for n,name,kind in sorted(frames,reverse=True):
        if n>=64 or kind!='static':
            print(' ',name,n,kind)
    print('Function sizes in bytes, no cycle inference:',
          {k:code.get(k,'inlined/absent') for k in ['capture','service_sync','sync_block',
           'overlap_split','decide','Classify_Task','volume','area_q16']})
    print('64-bit division relocation sites:',calls)
    owners={fn for unit,fn,_ in calls if unit=='calibration'}
    require(owners==({'calibrate'} if fast else {'volume','area_q16'}),('Review calibration',owners))
    return rw,ro

def main():
    print(sp.check_output([CC,'--version'],text=True).splitlines()[0])
    print('HEAD',sp.check_output(['git','rev-parse','HEAD'],text=True).strip())
    paths=[Path('firmware',n+'.c') for n in UNITS]+sorted(Path('firmware').glob('*.h'))
    h=hashlib.sha256()
    for path in paths:
        h.update(path.as_posix().encode()+b'\0'+path.read_bytes().replace(b'\r\n',b'\n')+b'\0')
    print('Source SHA256',h.hexdigest())
    print('Host replay entry cross-compiled for ARM. Three 384-word tasks + 256-word idle assumed.')
    print('Excludes kernel, TCBs, RTOS-only code/state, ISR stack, startup, libraries and link padding.')
    with TemporaryDirectory(prefix='hp3n_') as tmp:
        for cpu in ('cortex-m4','cortex-m7'):
            results=[]
            for fast in (False,True):
                folder=Path(tmp)/(cpu+str(int(fast)))
                folder.mkdir()
                results.append(audit(folder,cpu,fast))
            print(cpu,'fast minus standard RW / read-only bytes:',[b-a for a,b in zip(*results)])
    print('DMA-3N object checks passed. No target SRAM fit, stack safety or timing certification.')

if __name__=='__main__':
    main()
