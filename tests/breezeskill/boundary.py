"""Synthetic validation and controlled worker interruption. Loopback only."""
from pathlib import Path
import json, threading, io, os, time, zipfile
from playwright.sync_api import sync_playwright, expect
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from headers import Headers
class Fixture(Headers,SimpleHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.path=='/preview/kernel-worker.js':
            # Test-only failure injection on a synthetic filename. No production hooks.
            code=Path('preview/kernel-worker.js').read_text().replace('const module = await kernel;',"""
            if (request.name==='wait.bzc') return;
            if (request.name==='fault.bzc') { self.postMessage({id,fatal:'FAULT'}); return; }
            const module = await kernel;
            """)
            # A positive initial size plus 4096 extra pages must exceed the actual maximum.
            code=code.replace('const module = await kernel;', '''const module = await kernel;
                if (request.name==='memory.bzc') {
                  memory.grow(4096);
                  throw new Error('Unexpected memory growth');
                }
                if (request.command==='sketch.create' && request.profile.type==='circle') return;''')
            self.send_response(200)
            self.send_header('Content-Type','text/javascript')
            self.end_headers()
            self.wfile.write(code.encode())
        else: super().do_GET()
raw=Path('preview/runtime/bracket.bzc').read_bytes()
with zipfile.ZipFile(io.BytesIO(raw)) as z:
    manifest=z.read('manifest.json')
    document=z.read('document.json')
def make(doc=document,extra=None,meta=manifest):
    out=io.BytesIO()
    with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json',meta)
        z.writestr('document.json',doc)
        if extra:z.writestr(*extra)
    return out.getvalue()
with sync_playwright() as pw, ThreadingHTTPServer(('127.0.0.1',0),Fixture) as http:
    threading.Thread(target=http.serve_forever,daemon=True).start()
    origin=f'http://127.0.0.1:{http.server_port}'
    browser=pw.chromium.launch(executable_path=os.getenv("BROWSER"),args=['--enable-unsafe-swiftshader'])
    print(browser.version)
    p=browser.new_page()
    p.set_default_timeout(12000)
    p.on('pageerror',lambda e:print('ERROR',e))
    p.goto(origin+'/preview/')
    expect(p.locator('#status')).to_contain_text('доступен без сети')
    assert p.locator('#file').get_attribute('accept')=='.bzc'
    # No reload here. First-visit recovery must work as soon as the UI promises it.
    assert p.evaluate('!!navigator.serviceWorker.controller')
    print('PASS first tab controlled without reload')
    p.context.set_offline(True)
    def state():
        expect(p.locator('#command')).to_be_enabled(timeout=26000)
        s=p.evaluate("BreezeCAD.skill.run({command:'inspect',version:1})")
        assert s['ok']
        return s
    def load(name,data):
        with p.expect_file_chooser() as e: p.locator('#open').click()
        e.value.set_files(dict(name=name,mimeType='application/octet-stream',buffer=data))
    old=state()
    for name,body,msg in [
        ('assembly.bza',raw,'BZC'),('project.bzp',raw,'BZC'),
        ('nested.bzc',make(extra=('parts/inner.bzc',raw)),'запись'),
        ('badpart.bzc',make(meta=manifest.replace(b'"part"',b'"assembly"')),'детал'),
        ('depth.bzc',make(b'{"features":'+b'['*66+b']'*66+b'}'),'вложен'),
        ('total.bzc',make(document+b' '*(6*1024**2),('preview.png',bytes(3*1024**2))),'распаковки'),
        ('large.bzc',bytes(8*1024**2+1),'8 МиБ')]:
        load(name,body)
        expect(p.locator('#status')).to_contain_text(msg)
        assert state()==old
        print('PASS rejected, pristine state',name)
    p.locator('#tree button').first.click()
    p.locator('#extrude-form [name=distance]').fill('12 mm')
    p.locator('#extrude-form .primary').click()
    expect(p.locator('#extrude-dialog')).to_be_hidden()
    before=state()
    assert abs(before['properties']['volume']-155470.31321255886)<1e-5
    p.on('dialog',lambda dialog:dialog.accept())
    for name,msg in [('cancel','Прервано'),('fault','FAULT'),('memory','Лимит памяти'),('timeout','Время')]:
        t=time.monotonic()
        load(name+'.bzc' if name in ('fault','memory') else 'wait.bzc',raw)
        if name=='cancel':p.locator('#stop-work').click()
        expect(p.locator('#status')).to_contain_text(msg,timeout=41000)
        after=state()
        assert before['revision']!=after['revision']
        assert before['ids']==after['ids'] and before['properties']==after['properties']
        assert '*' in p.locator('#document-name').inner_text()
        if name=='timeout': assert time.monotonic()-t>=14.9
        before=after
        print('PASS recovery, unsaved model intact',name,round(time.monotonic()-t,1))
    p.locator('#undo').click()
    assert state()['properties']==old['properties']
    print('PASS history after recovery')
    p.locator('#command').click()
    p.locator('#plate-example').click()
    p.locator('#command-form .primary').click()
    expect(p.locator('#tree li')).to_have_count(2)
    p.locator('#command-form .actions button',has_text='Стоп').click()
    expect(p.locator('#command-result')).to_contain_text('CANCELLED')
    p.locator('#command-form [data-cancel]').click()
    recovered=state()
    assert recovered['ids']==old['ids'] and recovered['properties']==old['properties']
    print('PASS interrupted plate creation restored preceding document')
    # Save a real edit, then interrupt another operation with a newer dirty edit.
    def edit(distance):
        p.locator('#tree button').first.click()
        p.locator('#extrude-form [name=distance]').fill(distance)
        p.locator('#extrude-form .primary').click()
        expect(p.locator('#extrude-dialog')).to_be_hidden()
        return state()
    edit('12 mm')
    with p.expect_download() as dl:
        p.locator('#save').click()
    saved_bytes=dl.value.path().read_bytes()
    saved=state()
    assert '*' not in p.locator('#document-name').inner_text()
    dirty=edit('13 mm')
    assert dirty['properties']!=saved['properties']
    load('wait.bzc',raw)
    p.locator('#stop-work').click()
    expect(p.locator('#status')).to_contain_text('Прервано',timeout=41000)
    restored=state()
    assert dirty['ids']==restored['ids'] and dirty['properties']==restored['properties']
    assert dirty['revision']!=restored['revision']
    assert '*' in p.locator('#document-name').inner_text()
    p.locator('#undo').click()
    clean=state()
    assert '*' not in p.locator('#document-name').inner_text()
    assert saved['ids']==clean['ids'] and saved['properties']==clean['properties']
    load('checkpoint.bzc',saved_bytes)
    expect(p.locator('#document-name')).to_have_text('checkpoint')
    reopened=state()
    assert saved['ids']==reopened['ids'] and saved['properties']==reopened['properties']
    print('PASS dirty replay, undo to save point, reopen actual BZC',saved['properties']['volume'])
    browser.close()
    http.shutdown()
