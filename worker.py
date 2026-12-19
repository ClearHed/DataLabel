"""Independent categorization process; standard sklearn LabelSpreading."""
import time
import numpy as np
from sklearn.preprocessing import StandardScaler
from sklearn.semi_supervised import LabelSpreading
from common import *
init()
def calculate(m):
    cfg=m['config']; s=read(DATASET+'/internal/versions/'+m['versionId']+'/snapshot'); records=s['records']; cats=cfg['categories']; col=cfg['labelColumn']
    x=StandardScaler().fit_transform(np.array([[float(r['values'][f]) for f in cfg['features']] for r in records])); y=np.array([cats.index(r['values'][col]) if r['values'][col] else -1 for r in records])
    model=LabelSpreading(kernel='knn',n_neighbors=min(5,len(records)),alpha=.2,max_iter=100); model.fit(x,y)
    if np.any(model.label_distributions_[y==-1].sum(axis=1)==0): raise ValueError('Unreachable unlabeled row')
    return [{'recordId':r['recordId'],'label':cats[int(p)]} for r,p,i in zip(records,model.transduction_,y) if i==-1]
def handle(m):
    with conn() as c: saved=get(c,m['jobId'])
    if saved: return
    body={k:m[k] for k in ('jobId','taskId')}
    for attempt in range(3):
        try: body['predictions']=calculate(m); route='jobs.finished'; break
        except Exception as e:
            if attempt==2: body['error']=str(e); route='jobs.failed'
            else: time.sleep(.3)
    with conn() as c: put(c,m['jobId'],body); emit(c,route,body)
if __name__=='__main__':
    while True:
        q=None
        try:
            q=queue()
            while True:
                flush(q); msg=q.take('jobs')
                if msg:
                    tag,m=msg
                    try: handle(m)
                    except (KeyError,TypeError): q.reject(tag)
                    else: q.ack(tag)
                time.sleep(.15)
        except Exception as e: print('Worker retry:',e,flush=True); time.sleep(1)
        finally:
            if q:
                try: q.close()
                except Exception: pass
