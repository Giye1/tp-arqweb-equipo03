import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4
import redis
from redis.exceptions import ResponseError

JOBS='export:jobs'
OUTBOX='export:outbox'
GROUP='export-workers-v1'
PUBLISHERS='export-publishers-v1'
PREFIX='export:job:'

CREATE='''
local old=redis.call('GET',KEYS[2])
if old then
 local raw=redis.call('GET',ARGV[5]..old)
 if not raw then return {-2,old} end
 local existing=cjson.decode(raw)
 if existing.fingerprint~=ARGV[2] then return {-1,old} end
 return {0,old}
end
redis.call('SET',KEYS[1],ARGV[3])
redis.call('SET',KEYS[2],ARGV[1])
redis.call('XADD',KEYS[3],'*','job_id',ARGV[1])
redis.call('XADD',KEYS[4],'*','event',ARGV[4])
return {1,ARGV[1]}
'''
START='''
local raw=redis.call('GET',KEYS[1])
if not raw then return false end
local j=cjson.decode(raw)
if j.state=='done' or j.state=='failed' then return false end
j.state='running'; j.owner=ARGV[1]; j.updated_at=ARGV[2]
j.attempts=(j.attempts or 0)+1
local data=cjson.encode(j)
redis.call('SET',KEYS[1],data)
return data
'''
FINISH='''
local raw=redis.call('GET',KEYS[1])
if not raw then return 0 end
local previous=cjson.decode(raw)
if previous.owner~=ARGV[1] or previous.state~='running' then return 0 end
redis.call('SET',KEYS[1],ARGV[2])
if ARGV[3]~='' then redis.call('XADD',KEYS[3],'*','event',ARGV[3]) end
redis.call('XACK',KEYS[2],ARGV[4],ARGV[5])
return 1
'''


def now():
    return datetime.now(timezone.utc).isoformat()


def event(kind, job, result=None):
    payload={'job_id':job['job_id'],'format':job['format'],
             'actor':{'id':None,'name':'Servicio de exportacion CNA'}}
    if kind=='export.requested':
        payload['source']=job['source']
    else:
        payload.update(object_key=result['object_key'],size_bytes=result['size_bytes'])
    return dict(event_id=str(uuid4()),type=kind,version='1.0',occurred_at=now(),
                request_id=job['request_id'],payload=payload)


def public(job, queued=False):
    result={key:job[key] for key in ('job_id','created_at','updated_at','format')}
    result['state']='queued' if queued else job['state']
    result['status_url']='https://api.bookstack.local/v2/exports/'+job['job_id']
    if not queued and job['state']=='done':
        result['file']={key:job['file'][key] for key in ('url','expires_at','content_type','size_bytes')}
    if not queued and job['state']=='failed':
        result['failure']=job['failure']
    return result


class Store:
    def __init__(self, settings, client=None):
        self.settings=settings
        self.redis=client or redis.Redis(host=settings.redis_host,port=settings.redis_port,
            password=settings.redis_password,decode_responses=True,socket_connect_timeout=3,socket_timeout=5)

    def ping(self):
        self.redis.ping()

    def initialize(self):
        for stream,group in ((JOBS,GROUP),(OUTBOX,PUBLISHERS)):
            try:
                self.redis.xgroup_create(stream,group,id='0',mkstream=True)
            except ResponseError as exc:
                if not str(exc).startswith('BUSYGROUP'):
                    raise

    def get(self, job_id):
        data=self.redis.get(PREFIX+job_id)
        return json.loads(data) if data else None

    def create(self, source, fmt, request_id, key):
        job_id=str(uuid4())
        fingerprint=json.dumps({'source':source,'format':fmt},sort_keys=True)
        job=dict(job_id=job_id,state='queued',created_at=now(),updated_at=now(),
                 source=source,format=fmt,request_id=request_id,fingerprint=fingerprint,attempts=0)
        idem='export:idem:'+hashlib.sha256(key.encode()).hexdigest()
        result=self.redis.eval(CREATE,4,PREFIX+job_id,idem,JOBS,OUTBOX,
            job_id,fingerprint,json.dumps(job),json.dumps(event('export.requested',job)),PREFIX)
        if int(result[0])==-1:
            raise ValueError('Idempotency-Key ya utilizada con otra solicitud')
        if int(result[0])==-2:
            raise RuntimeError('Estado inconsistente de solicitud')
        return self.get(result[1])

    def next(self, stream, group, consumer):
        # Recuperar mensajes de un proceso muerto antes de tomar trabajo nuevo.
        claimed=self.redis.xautoclaim(stream,group,consumer,self.settings.lease_ms,'0-0',count=1)
        if claimed[1]:
            return claimed[1][0]
        rows=self.redis.xreadgroup(group,consumer,{stream:'>'},count=1,block=1000)
        return rows[0][1][0] if rows else None

    def start(self, job_id, owner):
        data=self.redis.eval(START,1,PREFIX+job_id,owner,now())
        return json.loads(data) if data else None

    def finish(self, job, message_id, owner, result=None, failure=None):
        job=dict(job,updated_at=now(),state='done' if result else 'failed')
        if result:
            job['file']=result
        else:
            job['failure']=failure
        payload=json.dumps(event('export.completed',job,result)) if result else ''
        return bool(self.redis.eval(FINISH,3,PREFIX+job['job_id'],JOBS,OUTBOX,
            owner,json.dumps(job),payload,GROUP,message_id))

    def ack_job(self, message_id):
        self.redis.xack(JOBS,GROUP,message_id)

    def ack_event(self, message_id):
        self.redis.xack(OUTBOX,PUBLISHERS,message_id)
