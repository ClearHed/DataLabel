"""Black-box HTTP acceptance test; no direct reads of service storage."""
import argparse, csv, io, json, time
from pathlib import Path
import requests
BASE=Path(__file__).resolve().parents[1]
def run(base,output):
    output.mkdir(parents=True,exist_ok=True); checks=[]; start=time.monotonic()
    def check(name,condition,detail=''):
        checks.append({'test':name,'passed':bool(condition),'detail':str(detail)}); print(('PASS' if condition else 'FAIL')+' '+name+' '+str(detail),flush=True)
        assert condition,name
    def req(method,path,code,**kw):
        r=requests.request(method,base+path,timeout=15,**kw); assert r.status_code==code,(path,r.status_code,r.text); return r
    check('web_ui',req('GET','/',200).text.find('DataLabel')>=0)
    req('POST','/api/v1/datasets',400,files={'file':('bad.csv',b'x,x\n1,2')}); check('invalid_csv',True,'400')
    data=req('POST','/api/v1/datasets',201,files={'file':('demo.csv',(BASE/'example/demo.csv').read_bytes())}).json(); v=data['versionId']; check('upload',data['schema']==['x1','x2','category'],'201; 12 rows')
    cfg={'versionId':v,'features':['x1','x2'],'labelColumn':'category','categories':['A','B']}
    req('POST','/api/v1/tasks',422,json={**cfg,'features':['missing']}); check('invalid_config',True,'422')
    r=req('POST','/api/v1/tasks',202,json=cfg).json(); t=r['taskId']; check('async_submit',r['status']=='QUEUED','202 QUEUED')
    states=['QUEUED']; now=time.monotonic()
    for _ in range(150):
        st=req('GET','/api/v1/tasks/'+t,200).json();
        if st['status']!=states[-1]: states.append(st['status'])
        if st['status']!='QUEUED': break
        time.sleep(.2)
    check('async_ready',st['status']=='READY',f'{" → ".join(states)}; {time.monotonic()-now:.2f} s')
    path='/api/v1/tasks/'+t; rows=req('GET',path+'/review',200).json()['rows']; original=[x for x in rows if x['labelStatus']=='ORIGINAL']; pred=[x for x in rows if x['labelStatus']=='PREDICTED']; check('review_counts',len(rows)==12 and len(original)==4 and len(pred)==8,'4 ORIGINAL / 8 PREDICTED')
    expected={str(i):('A' if i<=6 else 'B') for i in range(1,13)}; correct=sum(x['label']==expected[x['recordId']] for x in pred); check('demo_predictions',correct==8,f'{correct}/8; synthetic sample only')
    a,b=pred[:2]; req('PUT',path+'/review/'+a['recordId'],200,json={'label':a['label'],'status':'CONFIRMED'}); check('confirm',True,'200')
    alt='B' if b['label']=='A' else 'A'; req('PUT',path+'/review/'+b['recordId'],200,json={'label':alt,'status':'CORRECTED'}); check('correct',True,'200')
    req('PUT',path+'/review/'+original[0]['recordId'],409,json={'label':'B','status':'CORRECTED'}); check('protect_original',True,'409')
    req('PUT',path+'/review/'+a['recordId'],422,json={'label':'Z','status':'CORRECTED'}); check('invalid_category',True,'422')
    req('GET','/api/v1/tasks/unknown',404); check('unknown_task',True,'404')
    exp=req('GET',path+'/export',200).text; ex=list(csv.DictReader(io.StringIO(exp))); counts={k:sum(x['labelStatus']==k for x in ex) for k in ['ORIGINAL','PREDICTED','CONFIRMED','CORRECTED']}; check('export',counts=={'ORIGINAL':4,'PREDICTED':6,'CONFIRMED':1,'CORRECTED':1} and next(x for x in ex if x['recordId']==b['recordId'])['label']==alt,counts)
    (output/'result.csv').write_text(exp,encoding='utf-8'); (output/'review_before.json').write_text(json.dumps(rows,indent=2,ensure_ascii=False)); report={'base':base,'taskId':t,'checks':checks,'passed':sum(x['passed'] for x in checks),'elapsed_s':round(time.monotonic()-start,2)}; (output/'test_results.json').write_text(json.dumps(report,indent=2,ensure_ascii=False)); print('PASSED',report['passed'],'/',len(checks)); return report
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',default='http://127.0.0.1:8080');p.add_argument('--out',type=Path,default=BASE/'evidence');a=p.parse_args();run(a.base,a.out)
