"""From a disposable site tree. Local loopback only. Playwright Python."""
import threading, os, json, hashlib, tempfile
from pathlib import Path
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from playwright.sync_api import expect, sync_playwright
here=Path(__file__).resolve().parent
for c in json.loads(Path('preview/licenses/SBOM.cdx.json').read_text())['components']:
    if c['type']=='file':
        assert hashlib.sha256(Path(c['name']).read_bytes()).hexdigest()==c['hashes'][0]['content']
print('PASS candidate SBOM file hashes')
from headers import Headers
class Local(Headers,SimpleHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        if self.path=='/preview/offline.js' and self.server.retire:
            self.send_response(200)
            self.send_header('Content-Type','text/javascript')
            self.send_header('Cache-Control','no-store')
            self.end_headers()
            self.wfile.write((here/'retire-offline.js').read_bytes())
        else: super().do_GET()

with sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1',0),Local) as http:
    http.retire=False
    threading.Thread(target=http.serve_forever,daemon=True).start()
    origin=f'http://127.0.0.1:{http.server_port}'
    from urllib.request import urlopen
    for name in ['kernel-worker.js','offline.js','commands.html','']:
        with urlopen(origin+'/preview/'+name) as response:
            policy=response.headers['Content-Security-Policy']
            assert response.headers['X-Content-Type-Options']=='nosniff'
            if name.endswith('.js'):
                assert "worker-src 'none'" in policy and "connect-src 'self'" in policy and "'unsafe-eval'" not in policy
            else: assert "frame-ancestors 'none'" in policy
    print("PASS simulated worker and page response headers")
    b=pw.chromium.launch(executable_path=os.getenv('BROWSER'),args=['--enable-unsafe-swiftshader'])
    print('Chromium',b.version)
    ctx=b.new_context()
    p=ctx.new_page()
    p.set_default_timeout(12000)
    errors=[]
    p.on('console',lambda m:errors.append(m.text) if 'content security policy' in m.text.lower() else None)
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.goto(origin,wait_until='networkidle')
    assert p.locator('a[href="preview/commands.html"]').count()==1
    allowed={origin+'/preview/'+n for n in ['','commands.html','preview.css','preview.js','viewport.js','archive.js','offline.js','kernel-worker.js','runtime/bracket.bzc','runtime/breezecad-web.mjs','runtime/breezecad-web.wasm.gz','breeze-cad/SKILL.md','licenses/NOTICE.txt','licenses/SBOM.cdx.json']}
    allowed.update(origin+n for n in ['/assets/mark.svg','/assets/fonts/IBMPlexSans-Regular.woff','/favicon.svg','/favicon.ico'])
    requests=[]
    ctx.on('request',lambda r:requests.append((r.method,r.url,r.post_data_buffer)))
    ctx.on('page',lambda q:q.on('websocket',lambda w:errors.append(w.url)))
    p.on('websocket',lambda w:errors.append(w.url))
    p.locator('a[href="preview/commands.html"]').click()
    expect(p.locator('h1')).to_have_text('BreezeSkill')
    assert p.locator('main').evaluate('el=>getComputedStyle(el).maxWidth')=='1080px' or p.locator('main').bounding_box()['width']<=1080
    for name in ['NOTICE.txt','SBOM.cdx.json']:
        assert p.evaluate("async n=>(await fetch('licenses/'+n)).ok",name)
    p.locator('main a[href="./"]').first.click()
    expect(p.locator('#status')).to_contain_text('доступен без сети')
    assert p.evaluate("Object.keys(window.BreezeCAD)")==['skill']
    p.evaluate("caches.open('unrelated-site-cache').then(()=>true)")
    def load(data):
        with p.expect_file_chooser() as ev:p.locator('#open').click()
        ev.value.set_files(dict(name='local-only.bzc',mimeType='application/octet-stream',buffer=data))
    src=Path('preview/runtime/bracket.bzc').read_bytes()
    load(src)
    expect(p.locator('#document-name')).to_have_text('local-only')
    expect(p.locator('#command')).to_be_enabled()
    p.locator('#tree button').first.click()
    p.locator('#extrude-form [name=distance]').fill('12 mm')
    p.locator('#extrude-form .primary').click()
    expect(p.locator('#extrude-dialog')).to_be_hidden()
    with p.expect_download() as dl:p.locator('#save').click()
    copy=dl.value.path().read_bytes()
    assert copy!=src
    def inspect():return p.evaluate("BreezeCAD.skill.run({version:1,command:'inspect'})")
    state=inspect()
    assert abs(state['properties']['volume']-155470.31321255886)<1e-5
    load(src[:-12])
    expect(p.locator('#status')).to_have_class('error')
    assert inspect()==state
    assert not errors,errors
    print('PASS guide, notices, CSP, WebGL/WASM worker, edit and save online, truncated input retained prior model')
    ctx.set_offline(True)
    p.reload()
    assert p.evaluate("!!navigator.serviceWorker.controller")
    expect(p.locator("#command")).to_be_enabled()
    load(copy)
    expect(p.locator('#document-name')).to_have_text('local-only')
    expect(p.locator('#command')).to_be_enabled()
    assert inspect()['properties']==state['properties']
    p.goto(origin+'/preview/commands.html')
    with p.expect_download() as dl:p.locator('a[download]').click()
    assert dl.value.path().read_bytes()==Path('preview/breeze-cad/SKILL.md').read_bytes()
    assert not errors,errors
    assert all(m=='GET' and url in allowed and data is None for m,url,data in requests),[(m,url) for m,url,data in requests if url not in allowed]
    print('PASS offline editor, model reopen, guide and skill, only allowlisted GET without body, no WebSocket, requests',len(requests))
    ctx.set_offline(False)
    http.retire=True
    p.evaluate("async()=>{const r=await navigator.serviceWorker.getRegistration();await r.update()}")
    p.evaluate("""async()=>{const r=await navigator.serviceWorker.getRegistration();for(let i=0;i<100;i++){if(r.waiting)return;await new Promise(done=>setTimeout(done,50))}throw Error("rollback not waiting")}""")
    q=ctx.new_page()
    q.goto(origin)
    print('Before retirement',q.evaluate('caches.keys()'),q.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).map(r=>r.scope)"))
    p.close()
    q.evaluate('''async()=>{
      for(let n=0;n<120;n++) {
        if(!(await navigator.serviceWorker.getRegistrations()).length &&
           !(await caches.keys()).some(k=>k.startsWith("breezecad-editor:"))) return;
        await new Promise(done=>setTimeout(done,50));
      }
      throw Error(JSON.stringify(await caches.keys()));
    }''')
    print('After retirement',q.evaluate('caches.keys()'))
    assert q.evaluate('caches.keys()')==['unrelated-site-cache']
    print('PASS scoped retirement after closing preview. Unrelated cache retained.')
    b.close()
    http.shutdown()
