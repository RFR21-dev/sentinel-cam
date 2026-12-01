import os, time, json, secrets, hmac, hashlib, io, threading, urllib.request, urllib.parse
from http.cookies import SimpleCookie, CookieError
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageChops

ROOT=Path(__file__).parent
PASSWORD=os.environ.get('ADMIN_PASSWORD','')
TOKEN=os.environ.get('DEVICE_TOKEN','')
SECRET=os.environ.get('SESSION_SECRET','').encode()
if min(len(PASSWORD),len(TOKEN),len(SECRET))<16:
    raise RuntimeError('Set ADMIN_PASSWORD, DEVICE_TOKEN and SESSION_SECRET (at least 16 characters each).')
if len(TOKEN)<32 or len(SECRET)<32: raise RuntimeError('DEVICE_TOKEN and SESSION_SECRET need 32+ characters.')
LOCAL=os.environ.get('LOCAL_TEST')=='1'
BOT=os.environ.get('TELEGRAM_BOT_TOKEN',''); CHAT=os.environ.get('TELEGRAM_CHAT_ID','')
Image.MAX_IMAGE_PIXELS=640*480
lock=threading.RLock(); pool=ThreadPoolExecutor(max_workers=1)
settings={'flash':0,'resolution':1,'brightness':0,'contrast':0,'fps':1,'armed':True,'sensitivity':12}
actual={}; flash_until=0; last_seen=0; seq=0; frame=None; previous=None; streak=0; score=0; last_alert=0; suppress_until=0
history=deque(maxlen=50); attempts=deque(); alert_status='Configured' if BOT and CHAT else 'Not configured'

def equal(a,b): return hmac.compare_digest(str(a).encode(),str(b).encode())
def signature(s): return hmac.new(SECRET,s.encode(),hashlib.sha256).hexdigest()
def ticket():
    s=f'{int(time.time())+43200}.{secrets.token_hex(24)}'; return s+'.'+signature(s)
def session(e):
    try:
        c=SimpleCookie(); c.load(e.get('HTTP_COOKIE','')); v=c['sentinel'].value
        exp,nonce,sig=v.split('.'); s=exp+'.'+nonce
        if int(exp)>time.time() and equal(sig,signature(s)): return v
    except (KeyError,ValueError,CookieError): pass
    return None

def send_alert(value):
    global alert_status
    if not BOT or not CHAT: return
    try:
        data=urllib.parse.urlencode({'chat_id':CHAT,'text':f'Sentinel CAM: Motion detected ({value:.1f}% changed pixels). Open your private dashboard to check.'}).encode()
        with urllib.request.urlopen('https://api.telegram.org/bot'+BOT+'/sendMessage',data=data,timeout=10) as r:
            ok=json.load(r).get('ok',False)
        with lock: alert_status='Sent' if ok else 'Failed'
    except Exception:
        with lock: alert_status='Failed (check bot settings)'

def expire_flash(now):
    global suppress_until
    if settings['flash'] and now>=flash_until:
        settings['flash']=0; suppress_until=now+5

def jsonb(obj): return json.dumps(obj,separators=(',',':')).encode()
def response(start,status,body=b'',ctype='text/plain; charset=utf-8',extra=()):
    headers=[('Content-Type',ctype),('Content-Length',str(len(body))),('Cache-Control','no-store'),('X-Content-Type-Options','nosniff'),('X-Frame-Options','DENY'),('Referrer-Policy','no-referrer'),('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")]
    if not LOCAL: headers.append(('Strict-Transport-Security','max-age=31536000'))
    start(status,headers+list(extra)); return [body]

def readbody(e,limit):
    try: n=int(e.get('CONTENT_LENGTH') or 0)
    except ValueError: raise ValueError('Invalid length')
    if n<=0 or n>limit: raise ValueError('Invalid body size')
    data=e['wsgi.input'].read(n)
    if len(data)!=n: raise ValueError('Incomplete body')
    return data

def app(e,start):
    global frame,seq,last_seen,previous,streak,score,last_alert,flash_until,suppress_until,actual
    p=e['PATH_INFO']; m=e['REQUEST_METHOD']; now=time.time(); sid=session(e)
    R=lambda status,body=b'',ctype='text/plain; charset=utf-8',extra=():response(start,status,body,ctype,extra)
    J=lambda obj,status='200 OK':R(status,jsonb(obj),'application/json')
    if p=='/health' and m=='GET': return J({'ok':True})
    if p in ('/static/style.css','/static/dashboard.js','/static/login.js') and m=='GET':
        file=ROOT/p.lstrip('/'); return R('200 OK',file.read_bytes(),'text/css' if p.endswith('.css') else 'application/javascript')
    if p=='/login' and m=='GET': return R('200 OK',(ROOT/'login.html').read_bytes(),'text/html; charset=utf-8')
    if p=='/login' and m=='POST':
        if e.get('HTTP_X_SENTINEL')!='1': return J({'error':'Invalid request'},'403 Forbidden')
        with lock:
            while attempts and now-attempts[0]>60: attempts.popleft()
            if len(attempts)>=15: return J({'error':'Too many attempts; retry in one minute'},'429 Too Many Requests')
            attempts.append(now)
        try: data=json.loads(readbody(e,2048)); good=isinstance(data,dict) and equal(data.get('password',''),PASSWORD)
        except (ValueError,TypeError): good=False
        if not good: return J({'error':'Incorrect password'},'401 Unauthorized')
        with lock: attempts.clear()
        cookie='sentinel='+ticket()+'; Path=/; Max-Age=43200; HttpOnly; SameSite=Strict'+('' if LOCAL else '; Secure')
        return R('200 OK',b'{"ok":true}','application/json',[('Set-Cookie',cookie)])
    if p=='/device/frame' and m=='POST':
        if not equal(e.get('HTTP_AUTHORIZATION',''),'Bearer '+TOKEN): return R('401 Unauthorized',b'Unauthorized')
        try:
            data=readbody(e,250000)
            with Image.open(io.BytesIO(data)) as im:
                if im.format!='JPEG' or im.width>640 or im.height>480: raise ValueError('Unsupported image')
                tiny=im.convert('L').resize((48,36))
                width,height=im.size
        except Exception: return R('400 Bad Request',b'Invalid JPEG')
        with lock:
            expire_flash(now); old_seen=last_seen; last_seen=now; seq+=1; frame=data
            actual={'width':width,'height':height,'flash':e.get('HTTP_X_FLASH','0')=='1'}
            if previous is not None and now-old_seen<12 and now>=suppress_until:
                hist=ImageChops.difference(previous,tiny).histogram(); score=100*sum(hist[24:])/1728
                streak=streak+1 if score>=settings['sensitivity'] and settings['armed'] else 0
                if streak>=2 and now-last_alert>=30:
                    last_alert=now; history.appendleft({'time':int(now),'score':round(score,1)}); streak=0
                    if BOT and CHAT: pool.submit(send_alert,score)
            else: streak=0; score=0
            previous=tiny
            out=' '.join(str(settings[k]) for k in ('flash','resolution','brightness','contrast','fps'))
        return R('200 OK',out.encode())
    if not sid:
        if p=='/' and m=='GET': return R('303 See Other',extra=[('Location','/login')])
        return J({'error':'Login required'},'401 Unauthorized')
    if p=='/' and m=='GET': return R('200 OK',(ROOT/'dashboard.html').read_bytes(),'text/html; charset=utf-8')
    if m=='POST' and e.get('HTTP_X_SENTINEL')!='1': return J({'error':'Invalid request'},'403 Forbidden')
    if p=='/logout' and m=='POST': return R('200 OK',b'{"ok":true}','application/json',[('Set-Cookie','sentinel=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict'+('' if LOCAL else '; Secure'))])
    if p=='/api/state' and m=='GET':
        with lock:
            expire_flash(now); return J({'online':bool(last_seen and now-last_seen<12),'lastSeen':int(last_seen),'seq':seq,'settings':settings,'actual':actual,'motionScore':round(score,1),'events':list(history),'telegram':alert_status})
    if p=='/api/frame' and m=='GET':
        with lock:
            if frame is None or now-last_seen>=12: return R('404 Not Found',b'No current frame')
            query=urllib.parse.parse_qs(e.get('QUERY_STRING','')); after=query.get('after',[''])[0]
            if after==str(seq): return R('204 No Content')
            return R('200 OK',frame,'image/jpeg',[('X-Frame-Sequence',str(seq))])
    if p=='/api/control' and m=='POST':
        try:
            data=json.loads(readbody(e,2048)); limits={'flash':(0,1),'resolution':(0,2),'brightness':(-2,2),'contrast':(-2,2),'fps':(1,3),'sensitivity':(3,50)}
            if not isinstance(data,dict) or not data: raise ValueError()
            for k,v in data.items():
                if k=='armed':
                    if type(v) is not bool: raise ValueError()
                elif k not in limits or type(v) is not int or not limits[k][0]<=v<=limits[k][1]: raise ValueError()
        except (ValueError,TypeError): return J({'error':'Invalid control'},'400 Bad Request')
        with lock:
            if 'flash' in data and data['flash'] and (not last_seen or now-last_seen>=12): return J({'error':'Camera offline'},'409 Conflict')
            if any(k in data and settings[k]!=data[k] for k in ('flash','resolution','brightness','contrast','armed')): suppress_until=now+5; streak=0
            if 'flash' in data: flash_until=now+30 if data['flash'] else 0
            settings.update(data)
        return J({'ok':True})
    return R('404 Not Found',b'Not found')

if __name__=='__main__':
    from wsgiref.simple_server import make_server
    with make_server('127.0.0.1',int(os.environ.get('PORT',8000)),app) as server: server.serve_forever()
