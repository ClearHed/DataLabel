"""Test-only HTTP reverse proxy when Nginx is unavailable; not a production component."""
import os,re
from pathlib import Path
import httpx
from fastapi import FastAPI, Request
from fastapi.responses import Response, HTMLResponse
app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None)
BASE=Path(__file__).resolve().parents[1]
@app.get('/')
@app.get('/index.html')
def index():
    return HTMLResponse((BASE/'index.html').read_text(encoding='utf-8'))
@app.api_route('/{path:path}',methods=['GET','POST','PUT'])
async def proxy(path:str,request:Request):
    path='/'+path
    if path=='/api/v1/datasets': target=os.environ['DATASET_URL']
    elif re.fullmatch(r'/api/v1/tasks/[^/]+/(review(/[^/]+)?|export)',path): target=os.environ['REVIEW_URL']
    elif re.fullmatch(r'/api/v1/tasks(/[^/]+)?',path): target=os.environ['TASK_URL']
    else: return Response(status_code=404)
    headers={k:v for k,v in request.headers.items() if k.lower() not in ('host','content-length','connection')}
    async with httpx.AsyncClient(timeout=15,trust_env=False) as client:
        r=await client.request(request.method,target+path,params=request.query_params,headers=headers,content=await request.body())
    return Response(r.content,status_code=r.status_code,headers={k:v for k,v in r.headers.items() if k.lower() in ('content-type','content-disposition')})
