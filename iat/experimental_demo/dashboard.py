"""Dedicated loopback control UI. Never registered by the read-only dashboard."""
from flask import Flask, request, jsonify, abort
import hmac

HTML = '''<!doctype html><meta charset="utf-8"><title>IAT personal DEMO experiment</title>
<h1>Exness DEMO — unqualified personal experiment</h1>
<p>Historical performance unqualified. Dedicated terminal only; never switch accounts.
START enables new entries only if every gate passes. PAUSE retains monitoring.
EMERGENCY latches entry stop and attempts to close only the ledger-owned position.
A disconnected terminal cannot guarantee closing. Broker stops remain essential.</p>
<button data-c="START">START DEMO</button><button data-c="PAUSE">PAUSE NEW ENTRIES</button>
<button data-c="CLOSE">CLOSE IAT POSITION</button><button data-c="EMERGENCY">EMERGENCY STOP</button>
<pre id="view">Waiting for owner thread</pre><script nonce="TOKEN">
const token="TOKEN";
for(const b of document.querySelectorAll('button'))b.onclick=async()=>{
 if(!confirm('Confirm '+b.dataset.c+' for the pinned DEMO account?'))return;
 const r=await fetch('/control',{method:'POST',headers:{'Content-Type':'application/json','X-IAT-Control':token},body:JSON.stringify({command:b.dataset.c})});
 if(!r.ok)alert('Control refused');};
async function refresh(){try{document.getElementById('view').textContent=JSON.stringify(await(await fetch('/snapshot')).json(),null,2);}catch(e){}setTimeout(refresh,1000);}refresh();
</script>'''


def create_app(runtime, token):
    app = Flask(__name__, static_folder=None)

    @app.before_request
    def local_only():
        if request.remote_addr not in ('127.0.0.1','::1') or request.host.split(':')[0] not in ('127.0.0.1','localhost'):
            abort(403)
        if request.args: abort(400)

    @app.after_request
    def headers(r):
        r.headers['Cache-Control']='no-store'
        r.headers['Content-Security-Policy']="default-src 'none'; script-src 'nonce-"+token+"'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        r.headers['X-Content-Type-Options']='nosniff'
        return r

    @app.get('/')
    def home(): return HTML.replace('TOKEN',token)

    @app.get('/snapshot')
    def snapshot(): return jsonify(runtime.latest())

    @app.post('/control')
    def control():
        if not hmac.compare_digest(request.headers.get('X-IAT-Control',''),token): abort(403)
        if request.headers.get('Origin') != request.host_url.rstrip('/'): abort(403)
        data = request.get_json(silent=True)
        if type(data) is not dict or set(data) != {'command'} or data['command'] not in ('START','PAUSE','CLOSE','EMERGENCY'): abort(400)
        if not runtime.enqueue(data['command']): abort(429)
        return jsonify(status='QUEUED_NOT_EXECUTED'),202

    return app
