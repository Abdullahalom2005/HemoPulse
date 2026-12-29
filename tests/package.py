"""Create a source-only judge archive from a reviewed snapshot."""
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
from budget import check

root=Path(__file__).resolve().parents[1]
check(root/'results')
files=[root/name for name in ('README.md','build.py','requirements.txt')]
for name in ('firmware','vendor','simulation','model','dashboard'):
    files.extend(p for p in (root/name).rglob('*')
                 if p.suffix in ('.py','.c','.h','.cpp','.md','.ld'))
files.extend(p for p in (root/'tests').glob('*') if p.suffix in ('.c','.py'))
files.extend((root/'documentation').glob('*.pdf'))
files.append(root/'documentation/dsp-signal.png')
files.extend(root/'results'/name for name in (
    'acceptance.csv accuracy.csv arm.csv blocks.csv confidence.csv cost.csv fixed_error.csv '
    'gain.csv cost_streamed.csv pacing_streamed.csv cost_unbound.csv pacing_unbound.csv linked.csv pacing.csv review.csv separation.csv thresholds.json').split())
dest=root/'build/HemoPulse-PS01.zip'
with ZipFile(dest,'w',ZIP_DEFLATED) as z:
    for p in sorted(files):
        z.write(p,'HemoPulse/'+p.relative_to(root).as_posix())
with ZipFile(dest) as z:
    if z.testzip() is not None:raise RuntimeError('Archive verification failed')
print(dest, len(files),'files')
