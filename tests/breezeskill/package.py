"""Produce notices, file inventory and linker evidence for this exact PR head."""
from pathlib import Path
import hashlib, json, os, re, shutil, tarfile
root=Path(__file__).resolve().parent
out=Path(os.environ['OUT'])
stage=out/'site'
lib=stage/'preview/licenses'
lib.mkdir(parents=True)
head=os.environ['HEAD_SHA']
assert re.fullmatch('[0-9a-f]{40}',head)
def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
sources={
'core':{'LICENSE':'MPL-2.0','third_party/miniz/LICENSE':'miniz','third_party/nlohmann/LICENSE.MIT':'nlohmann','third_party/stb/stb_image.h':'stb','third_party/monocypher/monocypher.h':'monocypher','third_party/monocypher/monocypher.c':'monocypher','third_party/qrcodegen/qrcodegen.cpp':'qrcodegen'},
'occt':{'LICENSE_LGPL_21.txt':'LGPL-2.1','OCCT_LGPL_EXCEPTION.txt':'OCCT-LGPL-EXCEPTION'},
'freetype':{'docs/FTL.TXT':'FTL'},
'emscripten':{'LICENSE':'emscripten','system/lib/libc/musl/COPYRIGHT':'musl',**{'system/lib/'+n+'/LICENSE.TXT':n for n in ['libcxx','libcxxabi','compiler-rt']}}}
for name,files in sources.items():
    with tarfile.open(root/(name+'.tar.gz')) as t:
        for member in t:
            key=member.name.partition('/')[2]
            if key not in files: continue
            title=files.pop(key)
            data=t.extractfile(member).read().replace(b'\r\n',b'\n')
            if title=='monocypher':data=b'\n'.join(data.splitlines()[:52])+b'\n'
            if title=='qrcodegen':data=data[:data.index(b'*/')+2]
            if title=='stb':data=data[data.rindex(b'This software is available under 2 licenses'):].split(b'*/')[0]
            with (lib/(title+'.txt')).open('ab') as f:f.write(data)
        assert not files,files
shutil.copy('assets/fonts/OFL.txt',lib)
notice=f"""BreezeSkill 1.3.0-rc2-preflight2, CI candidate at {head}
BreezeCAD Web (MPL-2.0), modified maximum linear memory 256 MiB.
Uses Open CASCADE Technology 8.0.1 (OPEN CASCADE SAS and contributors)
under LGPL 2.1 with the OCCT exception. See included notices and sources.
Portions of this software are copyright © 2024 The FreeType Project (www.freetype.org).
All rights reserved. IBM Plex under OFL 1.1.
Sources, application objects and scripts for relinking accompany this CI artifact.
See kit/README.md. Public distribution pending review.
""" + (root/'inputs.lock').read_text()
(lib/'NOTICE.txt').write_text(notice+''.join('\n==== '+p.name+' ====\n'+p.read_text() for p in sorted(lib.glob('*.txt'))))
bom=json.loads((root/'libraries.json').read_text())
app=bom['metadata']['component']
app['bom-ref']='preview'
app['properties']=[dict(name='site:head',value=head)]
app['description']='CI preview. Includes inputs even if dead stripped. See link maps. No assertion of final post-optimization symbol retention.'
components=bom['components']
for c in components:c['bom-ref']='lib:'+c['name']
def inventory(p):
    rel=str(p.relative_to(out))
    name=rel.removeprefix('site/')
    return {'type':'file','name':name,'bom-ref':rel,'hashes':[{'alg':'SHA-256','content':digest(p)}]}
components.extend(inventory(p) for p in sorted(stage.rglob('*')) if p.is_file())
def write(path):
    bom['dependencies']=[{'ref':'preview','dependsOn':[c['bom-ref'] for c in components]}]
    path.write_text(json.dumps(bom,indent=2)+'\n')
write(lib/'SBOM.cdx.json')
components.extend(inventory(p) for p in sorted(out.rglob('*')) if p.is_file() and (stage not in p.parents or p.name=='SBOM.cdx.json'))
write(out/'SBOM.cdx.json')
print('SBOM',head,len(components),'components')
