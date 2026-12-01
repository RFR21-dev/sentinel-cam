import os,io,json,unittest
from wsgiref.util import setup_testing_defaults
from PIL import Image
os.environ.update(ADMIN_PASSWORD='test-password-long',DEVICE_TOKEN='d'*64,SESSION_SECRET='s'*64,LOCAL_TEST='1')
import app

def req(path,method='GET',body=b'',headers=None):
    e={};setup_testing_defaults(e);p,_,q=path.partition('?');e.update(PATH_INFO=p,QUERY_STRING=q,REQUEST_METHOD=method,CONTENT_LENGTH=str(len(body)));e['wsgi.input']=io.BytesIO(body);e.update(headers or {});result=[]
    data=b''.join(app.app(e,lambda s,h:result.extend([s,dict(h)])))
    return int(result[0].split()[0]),result[1],data

def jpeg(color):
    o=io.BytesIO();Image.new('RGB',(320,240),color).save(o,'JPEG');return o.getvalue()

class Test(unittest.TestCase):
    def test_end_to_end(self):
        self.assertEqual(req('/')[0],303);self.assertEqual(req('/api/frame')[0],401)
        self.assertEqual(req('/login','POST',b'{"password":"wrong"}',{'HTTP_X_SENTINEL':'1'})[0],401)
        st,h,_=req('/login','POST',b'{"password":"test-password-long"}',{'HTTP_X_SENTINEL':'1'});self.assertEqual(st,200)
        cookie=h['Set-Cookie'].split(';')[0];view={'HTTP_COOKIE':cookie};post={**view,'HTTP_X_SENTINEL':'1'}
        self.assertEqual(req('/api/frame',headers=view)[0],404)
        self.assertEqual(req('/device/frame','POST',jpeg('black'))[0],401)
        dev={'HTTP_AUTHORIZATION':'Bearer '+'d'*64}
        self.assertEqual(req('/device/frame','POST',b'bad',dev)[0],400)
        for col in ('black','white','black'):
            self.assertEqual(req('/device/frame','POST',jpeg(col),dev)[0],200)
        s=json.loads(req('/api/state',headers=view)[2]);self.assertTrue(s['online']);self.assertEqual(len(s['events']),1)
        st,h,b=req('/api/frame',headers=view);self.assertEqual(st,200);self.assertEqual(b,jpeg('black'))
        self.assertEqual(req('/api/frame?after='+h['X-Frame-Sequence'],headers=view)[0],204)
        self.assertEqual(req('/api/control','POST',b'{"flash":1}',view)[0],403)
        self.assertEqual(req('/api/control','POST',b'{"fps":9}',post)[0],400)
        self.assertEqual(req('/api/control','POST',b'{"flash":1,"fps":2,"resolution":2,"contrast":-1}',post)[0],200)
        self.assertEqual(req('/device/frame','POST',jpeg('white'),dev)[2],b'1 2 0 -1 2')
        app.flash_until=0
        self.assertEqual(req('/device/frame','POST',jpeg('white'),dev)[2],b'0 2 0 -1 2')
        self.assertEqual(req('/logout','POST',headers=post)[0],200)
        for p in ['/','/static/dashboard.js','/static/style.css']:
            self.assertEqual(req(p,headers=view)[0],200)
if __name__=='__main__':unittest.main()
