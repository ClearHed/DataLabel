"""Three HTTP services; task background worker handles orchestration."""
import csv, io, math, threading, time
from contextlib import asynccontextmanager
from fastapi import UploadFile, File
from fastapi.responses import Response
from pydantic import BaseModel
from common import *

init(); app=app_for(ROLE)
class Config(BaseModel):
    versionId:str; features:list[str]; labelColumn:str; categories:list[str]
class Decision(BaseModel):
    label:str; status:str

def lookup(key):
    with conn() as c: obj=get(c,key)
    if obj is None: fail(404,'Unknown identifier')
    return obj

def validate(s,cfg):
    fields=s['schema']; features=cfg['features']; label=cfg['labelColumn']; cats=cfg['categories']
    if not features or len(set(features))!=len(features) or label in features or label not in fields or not set(features)<=set(fields) or len(cats)<2 or len(cats)!=len(set(cats)) or any(not x.strip() for x in cats): fail(422,'Invalid features, label column or categories')
    labels={r['values'][label] for r in s['records'] if r['values'][label]!=''}
    if labels!=set(cats): fail(422,'Each category needs an initial label; unknown labels forbidden')
    try:
        if not all(math.isfinite(float(r['values'][f])) for r in s['records'] for f in features): raise ValueError()
    except (ValueError,TypeError): fail(422,'Features must be finite numbers')

if ROLE=='dataset':
    @app.post('/api/v1/datasets',status_code=201)
    async def upload(file:UploadFile=File(...)):
        try:
            raw=await file.read(2_000_001)
            if len(raw)>2_000_000: raise ValueError()
            rd=csv.DictReader(io.StringIO(raw.decode('utf-8-sig')),strict=True); fields=rd.fieldnames
            if not fields or len(set(fields))!=len(fields) or any(not f.strip() or f in ('recordId','labelStatus','label') for f in fields): raise ValueError()
            rows=[]
            for r in rd:
                if None in r or None in r.values(): raise ValueError()
                rows.append({'recordId':str(len(rows)+1),'values':r,'initialLabel':None})
            if not rows or len(rows)>5000: raise ValueError()
        except (UnicodeError,ValueError,csv.Error): fail(400,'Invalid CSV (max 2 MB / 5000 rows; reserved fields forbidden)')
        d,v=uid(),uid(); (ROOT/(v+".csv")).write_bytes(raw); obj={'datasetId':d,'versionId':v,'schema':fields,'records':rows}
        with conn() as c: put(c,v,obj)
        return {k:obj[k] for k in ('datasetId','versionId','schema')}
    @app.get('/internal/versions/{v}/schema')
    def schema(v:str):
        s=lookup(v); return {'schema':s['schema'],'categories':{f:sorted({r['values'][f] for r in s['records'] if r['values'][f]}) for f in s['schema']}}
    @app.get('/internal/versions/{v}/snapshot')
    def snapshot(v:str,labelColumn:str|None=None):
        s=lookup(v)
        if labelColumn:
            if labelColumn not in s['schema']: fail(422,'Unknown label column')
            for r in s['records']: r['initialLabel']=r['values'][labelColumn] or None
        return s

if ROLE=='task':
    @app.post('/api/v1/tasks',status_code=202)
    def create(config:Config):
        cfg=config.model_dump(); v=cfg['versionId']; read(DATASET+'/internal/versions/'+v+'/schema'); s=read(DATASET+'/internal/versions/'+v+'/snapshot'); validate(s,cfg)
        t,j=uid(),uid(); obj={'taskId':t,'jobId':j,'versionId':v,'status':'QUEUED','config':cfg,'categories':cfg['categories'],'createdAt':time.time(),'predictions':[]}
        with conn() as c:
            put(c,t,obj); emit(c,'jobs.requested',{'jobId':j,'taskId':t,'versionId':v,'config':cfg})
        return {'taskId':t,'status':'QUEUED'}
    @app.get('/api/v1/tasks/{t}')
    def status(t:str):
        o=lookup(t); return {k:o[k] for k in ('taskId','status','error') if k in o}
    @app.get('/internal/tasks/{t}/result')
    def result(t:str): return lookup(t)
    def receive(m):
        with conn() as c:
            c.execute('BEGIN IMMEDIATE'); o=get(c,m['taskId'])
            if not o or o['jobId']!=m['jobId'] or o['status']!='QUEUED': return
            if 'error' in m: o.update(status='FAILED',error=m['error'])
            else: o.update(status='READY',predictions=m['predictions'])
            put(c,m['taskId'],o)
    def expire():
        with conn() as c:
            c.execute('BEGIN IMMEDIATE')
            for k,v in c.execute('SELECT key,value FROM kv').fetchall():
                o=json.loads(v)
                if o['status']=='QUEUED' and time.time()-o['createdAt']>120:
                    o.update(status='FAILED',error='Job timeout'); put(c,k,o)
    def loop(stop):
        while not stop.is_set():
            q=None
            try:
                q=queue()
                while not stop.is_set():
                    expire(); flush(q); msg=q.take('results')
                    if msg:
                        tag,m=msg
                        try: receive(m)
                        except (KeyError,TypeError): q.reject(tag)
                        else: q.ack(tag)
                    stop.wait(.2)
            except Exception as e: print('Task queue retry:',e,flush=True); stop.wait(1)
            finally:
                if q:
                    try: q.close()
                    except Exception: pass
    @asynccontextmanager
    async def lifespan(a):
        stop=threading.Event(); th=threading.Thread(target=loop,args=(stop,),daemon=True); th.start()
        yield
        stop.set(); th.join(3)
    app.router.lifespan_context=lifespan

if ROLE=='review':
    def view(t):
        o=read(TASK+'/internal/tasks/'+t+'/result')
        if o['status']!='READY': fail(409,'Task is not READY')
        label=o['config']['labelColumn']; s=read(DATASET+'/internal/versions/'+o['versionId']+'/snapshot')
        preds={p['recordId']:p['label'] for p in o['predictions']}; rows=[]
        with conn() as c:
            for r in s['records']:
                i=r['recordId']; orig=r['values'][label]; pred=preds.get(i); d=get(c,t+':'+i)
                rows.append({'recordId':i,'values':r['values'],'label':orig or (d['label'] if d else pred),'labelStatus':'ORIGINAL' if orig else d['status'] if d else 'PREDICTED','prediction':pred})
        return o,s,rows
    @app.get('/api/v1/tasks/{t}/review')
    def review(t:str): return {'rows':view(t)[2]}
    @app.put('/api/v1/tasks/{t}/review/{r}')
    def decide(t:str,r:str,d:Decision):
        o,s,rows=view(t); row=next((x for x in rows if x['recordId']==r),None)
        if not row: fail(404,'Unknown record')
        if row['labelStatus']=='ORIGINAL': fail(409,'Original label is immutable')
        if d.label not in o['categories'] or d.status not in ('CONFIRMED','CORRECTED') or (d.status=='CONFIRMED')!=(d.label==row['prediction']): fail(422,'Invalid decision')
        with conn() as c: put(c,t+':'+r,d.model_dump())
        return d.model_dump()
    @app.get('/api/v1/tasks/{t}/export')
    def export(t:str):
        o,s,rows=view(t); out=io.StringIO(); w=csv.DictWriter(out,fieldnames=['recordId']+s['schema']+['label','labelStatus']); w.writeheader()
        for r in rows: w.writerow({'recordId':r['recordId'],**r['values'],'label':r['label'],'labelStatus':r['labelStatus']})
        return Response(out.getvalue(),media_type='text/csv',headers={'Content-Disposition':'attachment; filename=result.csv'})
