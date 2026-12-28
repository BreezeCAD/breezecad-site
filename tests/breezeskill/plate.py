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
            const module = await kernel;
            """)
            self.send_response(200)
            self.send_header('Content-Type','text/javascript')
            self.end_headers()
            self.wfile.write(code.encode())
        else: super().do_GET()
raw=Path('preview/runtime/bracket.bzc').read_bytes()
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
    p.context.set_offline(True)
    def state():
        expect(p.locator('#command')).to_be_enabled(timeout=26000)
        s=p.evaluate("BreezeCAD.skill.run({command:'inspect',version:1})")
        assert s['ok']
        return s
    def load(name,data):
        with p.expect_file_chooser() as e: p.locator('#open').click()
        e.value.set_files(dict(name=name,mimeType='application/octet-stream',buffer=data))
    p.on('dialog',lambda dialog:dialog.accept())
    p.locator('#command').click()
    p.locator('#plate-example').click()
    p.locator('#command-form .primary').click()
    expect(p.locator('#command-result')).to_contain_text('"ok": true')
    p.locator('#command-form [data-cancel]').click()
    before=state()
    import math
    assert abs(before['properties']['volume']-(80*50-100*math.pi)*8)<1e-5
    print('PASS plate volume',before['properties']['volume'])
    load('wait.bzc',raw)
    p.locator('#stop-work').click()
    expect(p.locator('#status')).to_contain_text('Прервано',timeout=5000)
    after=state()
    assert before['revision']!=after['revision']
    assert before['ids']==after['ids'] and before['properties']==after['properties']
    print('PASS through-all recovery with original ids and properties')
    browser.close()
    http.shutdown()
