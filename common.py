"""Storage, HTTP contracts and two interchangeable message transports."""
import os, json, sqlite3, time, uuid
from pathlib import Path
import requests
from fastapi import FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

ROOT=Path(os.getenv('DATA_DIR','./data')); ROOT.mkdir(parents=True,exist_ok=True)
ROLE=os.getenv('ROLE','task')
DB=ROOT/(ROLE+'.db')
DATASET=os.getenv('DATASET_URL','http://127.0.0.1:8101')
TASK=os.getenv('TASK_URL','http://127.0.0.1:8102')
def uid(): return uuid.uuid4().hex
def dump(x): return json.dumps(x,ensure_ascii=False,allow_nan=False)
def conn(path=DB):
    c=sqlite3.connect(path,timeout=10); c.execute('PRAGMA journal_mode=WAL'); return c
def init():
    with conn() as c:
        c.execute('CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, route TEXT, body TEXT)')
def get(c,k):
    r=c.execute('SELECT value FROM kv WHERE key=?',(k,)).fetchone(); return json.loads(r[0]) if r else None
def put(c,k,v): c.execute('INSERT OR REPLACE INTO kv VALUES (?,?)',(k,dump(v)))
def emit(c,route,body): c.execute('INSERT OR IGNORE INTO outbox VALUES (?,?,?)',(route+':'+body['jobId'],route,dump(body)))
def fail(n,msg): raise HTTPException(n,detail=msg)
def read(url):
    try: r=requests.get(url,timeout=5)
    except requests.RequestException: fail(503,'Dependency unavailable')
    if not r.ok: fail(r.status_code if r.status_code in (404,409,422) else 503,'Dependency rejected request')
    return r.json()
def app_for(role):
    a=FastAPI(title='DataLabel '+role)
    @a.exception_handler(HTTPException)
    async def err(req,e): return JSONResponse({'code':e.status_code,'message':str(e.detail)},status_code=e.status_code)
    @a.exception_handler(RequestValidationError)
    async def invalid(req,e): return JSONResponse({'code':422,'message':'Invalid request'},status_code=422)
    @a.get('/health')
    def health():
        with conn() as c: c.execute('SELECT 1')
        return {'status':'ok','service':role}
    return a

class LocalQueue:
    """SQLite-backed test transport, shared only by local broker clients.
    Single consumer per queue in the lab; ack deletes only after handler commits.
    """
    def __init__(self):
        self.path=Path(os.environ['QUEUE_DB']); self.path.parent.mkdir(parents=True,exist_ok=True)
        with conn(self.path) as c: c.execute('CREATE TABLE IF NOT EXISTS messages (id INTEGER PRIMARY KEY, queue TEXT, body TEXT)')
    def publish(self,route,body):
        with conn(self.path) as c: c.execute('INSERT INTO messages(queue,body) VALUES (?,?)',('jobs' if route=='jobs.requested' else 'results',dump(body)))
    def take(self,q):
        with conn(self.path) as c: r=c.execute('SELECT id,body FROM messages WHERE queue=? ORDER BY id LIMIT 1',(q,)).fetchone()
        return (r[0],json.loads(r[1])) if r else None
    def ack(self,tag):
        with conn(self.path) as c: c.execute('DELETE FROM messages WHERE id=?',(tag,))
    def reject(self,tag):
        with conn(self.path) as c: c.execute("UPDATE messages SET queue='dead' WHERE id=?",(tag,))
    def close(self): pass

class RabbitQueue:
    def __init__(self):
        import pika
        self.pika=pika
        self.connection=pika.BlockingConnection(pika.URLParameters(os.environ['AMQP_URL']))
        self.ch=self.connection.channel(); self.ch.exchange_declare('datalabel',exchange_type='direct',durable=True)
        self.ch.queue_declare('dead',durable=True)
        self.ch.queue_bind('dead','datalabel','dead')
        for q,routes in [('jobs',['jobs.requested']),('results',['jobs.finished','jobs.failed'])]:
            self.ch.queue_declare(q,durable=True,arguments={'x-dead-letter-exchange':'datalabel','x-dead-letter-routing-key':'dead'})
            for route in routes: self.ch.queue_bind(q,'datalabel',route)
        self.ch.confirm_delivery()
    def publish(self,route,body):
        self.ch.basic_publish('datalabel',route,dump(body).encode(),properties=self.pika.BasicProperties(delivery_mode=2,content_type='application/json'),mandatory=True)
    def take(self,q):
        self.connection.process_data_events(time_limit=0)
        m,p,b=self.ch.basic_get(q,auto_ack=False)
        if not m: return None
        try: return m.delivery_tag,json.loads(b)
        except (ValueError,UnicodeError): self.reject(m.delivery_tag); return None
    def ack(self,tag): self.ch.basic_ack(tag)
    def reject(self,tag): self.ch.basic_nack(tag,requeue=False)
    def close(self):
        if self.connection.is_open: self.connection.close()

def queue(): return RabbitQueue() if os.getenv('AMQP_URL') else LocalQueue()
def flush(q):
    with conn() as c: rows=c.execute('SELECT id,route,body FROM outbox').fetchall()
    for i,r,b in rows:
        q.publish(r,json.loads(b))
        with conn() as c: c.execute('DELETE FROM outbox WHERE id=?',(i,))
