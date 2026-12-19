"""Run four independent Python processes with Nginx or an explicit test-only gateway."""
import os,sys,subprocess,tempfile,time,shutil,socket
from pathlib import Path
import requests
from smoke import run
BASE=Path(__file__).resolve().parents[1]
def port():
    with socket.socket() as s: s.bind(('127.0.0.1',0)); return s.getsockname()[1]
with tempfile.TemporaryDirectory(prefix='datalabel-') as temp:
    root=Path(temp); out=BASE/os.getenv("EVIDENCE_DIR","evidence");out.mkdir(exist_ok=True);procs=[];logs=[]
    ports={k:port() for k in ('dataset','task','review','gateway')}
    env={**os.environ,'QUEUE_DB':str(root/'queue.db'),'DATASET_URL':f'http://127.0.0.1:{ports["dataset"]}','TASK_URL':f'http://127.0.0.1:{ports["task"]}','OPENBLAS_NUM_THREADS':'1','OMP_NUM_THREADS':'1','PYTHONUNBUFFERED':'1'};env.pop('AMQP_URL',None)
    def launch(role,cmd,extra={}):
        f=(out/(role+'.log')).open('w');logs.append(f);p=subprocess.Popen(cmd,cwd=BASE,env={**env,'ROLE':role,'DATA_DIR':str(root/role),**extra},stdout=f,stderr=subprocess.STDOUT);procs.append(p);return p
    try:
        for role in ('dataset','task','review'):
            launch(role,[sys.executable,'-m','uvicorn','services:app','--host','127.0.0.1','--port',str(ports[role])])
        worker=launch('categorization',[sys.executable,'worker.py'])
        for role in ('dataset','task','review'):
            for _ in range(100):
                try:
                    if requests.get(f'http://127.0.0.1:{ports[role]}/health',timeout=.3).ok: break
                except requests.RequestException: pass
                time.sleep(.1)
            else: raise RuntimeError(role+' not ready')
        if os.getenv("FALLBACK_GATEWAY")=="1":
            launch("gateway",[sys.executable,"-m","uvicorn","fallback_gateway:app","--app-dir",str(BASE/"tests"),"--host","127.0.0.1","--port",str(ports["gateway"])],{"REVIEW_URL":f'http://127.0.0.1:{ports["review"]}'})
        else:
            # Use the actual routing rules; only replace Docker-specific DNS with loopback endpoints.
            conf=(BASE/'nginx.conf').read_text().replace('listen 8080;',f'listen 127.0.0.1:{ports["gateway"]};').replace('    resolver 127.0.0.11 valid=5s ipv6=off;','').replace('/usr/share/nginx/html',str(BASE))
            for role in ('dataset','task','review'): conf=conf.replace(f'http://{role}:8000',f'http://127.0.0.1:{ports[role]}')
            # Nginx running unprivileged must use writable temp directories.
            for p in ('client','proxy','fastcgi','uwsgi','scgi'): (root/p).mkdir()
            full=f'{"user root;" if os.geteuid()==0 else ""} pid {root}/nginx.pid; error_log stderr; events {{ worker_connections 128; }} http {{ access_log /dev/stdout; client_body_temp_path {root}/client; proxy_temp_path {root}/proxy; fastcgi_temp_path {root}/fastcgi; uwsgi_temp_path {root}/uwsgi; scgi_temp_path {root}/scgi; default_type text/html; {conf} }}'
            (root/'nginx.conf').write_text(full);launch('gateway',[shutil.which('nginx') or 'nginx','-c',str(root/'nginx.conf'),'-p',str(root),'-g','daemon off;'])
        base=f'http://127.0.0.1:{ports["gateway"]}'
        for _ in range(100):
            try:
                if requests.get(base+'/',timeout=.3).ok: break
            except requests.RequestException: pass
            time.sleep(.1)
        else: raise RuntimeError('gateway not ready')
        if worker.poll() is not None: raise RuntimeError("Categorization process exited; see categorization.log")
        run(base,out)
        if os.getenv("BROWSER_TEST")=="1":
            from browser_demo import demo
            demo(base,out)
    finally:
        for p in procs: p.terminate()
        for p in procs:
            try: p.wait(5)
            except subprocess.TimeoutExpired:p.kill();p.wait()
        for f in logs:f.close()
