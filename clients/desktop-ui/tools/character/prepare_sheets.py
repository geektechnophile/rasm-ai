"""Master sheets -> upscaled crops, depth and mattes. Run each stage as its own process (needs ~2 GB RAM):
  python3 prepare_sheets.py extract <asset_breakdown.html> ; ... up ; ... depth ; ... matte_front ; ... matte_back
Then: head_textures.py, textures.py head, textures.py body, build_character.py full out.glb
ref/ holds the side and back sheets used by body.py: AI-edited copies of block 06 with braids, arms and guide lines removed.
Weights expected in /tmp:
  da.onnx    https://huggingface.co/onnx-community/depth-anything-v2-small/resolve/main/onnx/model_quantized.onnx
  esr.pth    https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-general-x4v3.pth
  isnet.onnx https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx
"""
import sys,os,re,json,base64
stage=sys.argv[1]
def extract(p):
    t=open(p,encoding='utf8').read(); i=t.index('const BLOCKS = ')+15; B,_=json.JSONDecoder().raw_decode(t[i:]); os.makedirs('/tmp/a',exist_ok=True)
    for b in B:
        svg=base64.b64decode(b['src'].split(',',1)[1]).decode(); m=re.search(r'data:image/webp;base64,([^"\']+)',svg); open(f"/tmp/a/{b['num']}_{b['key']}.webp",'wb').write(base64.b64decode(m[1]))
if stage=='extract': extract(sys.argv[2])
if stage=='up':
    import torch,torch.nn as nn,numpy as np,cv2,sys
    from PIL import Image
    class S(nn.Module):
        def __init__(s,nf=64,nc=32,up=4):
            super().__init__(); s.body=nn.ModuleList([nn.Conv2d(3,nf,3,1,1),nn.PReLU(nf)])
            for _ in range(nc): s.body+= [nn.Conv2d(nf,nf,3,1,1),nn.PReLU(nf)]
            s.body.append(nn.Conv2d(nf,3*up*up,3,1,1)); s.u=nn.PixelShuffle(up); s.up=up
        def forward(s,x):
            o=x
            for l in s.body:o=l(o)
            return s.u(o)+nn.functional.interpolate(x,scale_factor=s.up,mode='nearest')
    m=S(); d=torch.load('/tmp/esr.pth',map_location='cpu'); m.load_state_dict(d.get('params',d)); m.eval()
    def up(im,t=200,p=12):
        a=torch.from_numpy(np.asarray(im.convert('RGB')).astype('f4')/255).permute(2,0,1)[None]; _,_,H,W=a.shape
        o=np.zeros((H*4,W*4,3),'u1')
        with torch.no_grad():
            for y in range(0,H,t):
                for x in range(0,W,t):
                    y0,x0=max(0,y-p),max(0,x-p); y1,x1=min(H,y+t+p),min(W,x+t+p)
                    r=m(a[:,:,y0:y1,x0:x1])[0].permute(1,2,0).clamp(0,1).numpy()
                    ye,xe=min(H,y+t),min(W,x+t)
                    o[y*4:ye*4,x*4:xe*4]=(r[(y-y0)*4:(ye-y0)*4,(x-x0)*4:(xe-x0)*4]*255).round()
        return Image.fromarray(o)
    def flat(n,bg=(20,26,38)):
        im=Image.open(n).convert('RGBA'); b=Image.new('RGBA',im.size,bg+(255,)); b.alpha_composite(im); return b.convert('RGB')
    flat('/tmp/a/33_lip_closure.webp').crop((0,60,1152,700)).save('/tmp/h33.png'); up(Image.open('/tmp/h33.png')).save('/tmp/h33x4.png')
    up(flat('/tmp/a/17_eye_blink_track.webp').crop((180,20,880,864))).save('/tmp/h17x4.png')
    up(flat('/tmp/a/03_prop.webp').crop((220,50,620,1100))).save('/tmp/b03x4.png')
    up(flat('/tmp/a/06_ortho.webp').crop((820,30,1060,600))).save('/tmp/bkx4.png')
if stage in('depth','matte_front','matte_back'):
    import sys,gc,numpy as np,onnxruntime as ort,cv2
    from PIL import Image
    def depth(im,out):
        s=ort.InferenceSession('/tmp/da.onnx',providers=['CPUExecutionProvider']); W,H=im.size
        k=518/min(W,H) if max(W,H)*518/min(W,H)<900 else 900/max(W,H); w,h=[int(round(v*k/14))*14 for v in(W,H)]
        a=np.asarray(im.resize((w,h),3)).astype('f4')/255; a=(a-[.485,.456,.406])/[.229,.224,.225]
        d=s.run(None,{s.get_inputs()[0].name:a.transpose(2,0,1)[None].astype('f4')})[0].squeeze(); np.save(out+'.npy',d)
        d=(d-d.min())/(d.max()-d.min()); Image.fromarray((d*255).astype('u1')).resize((W//4,H//4)).save(out+'.png')
    def matte(im,out):
        o=ort.SessionOptions();o.enable_cpu_mem_arena=False;o.intra_op_num_threads=1;s=ort.InferenceSession('/tmp/isnet.onnx',o,providers=['CPUExecutionProvider'])
        a=np.asarray(im.resize((1024,1024),3)).astype('f4')/255-.5
        d=s.run(None,{s.get_inputs()[0].name:a.transpose(2,0,1)[None].astype('f4')})[0].squeeze(); d=(d-d.min())/(d.max()-d.min())
        Image.fromarray((d*255).astype('u1')).resize(im.size,3).save(out)
if stage=='depth':
    h=Image.open('/tmp/h33x4.png').crop((0,0,2304,2560));depth(h,'/tmp/d_head')
    b=Image.open('/tmp/b03x4.png'); depth(b,'/tmp/d_body')
if stage=='matte_front':
    b=Image.open('/tmp/b03x4.png')
    bs=b.crop((0,0,1600,4200)); c=Image.new('RGB',(4200,4200),(24,32,46)); c.paste(bs,(1300,0)); matte(c,'/tmp/m_c.png'); Image.open('/tmp/m_c.png').crop((1300,0,2900,4200)).save('/tmp/m_body.png')
if stage=='matte_back':
    bk=Image.open('/tmp/bkx4.png'); c=Image.new('RGB',(2300,2300),(24,32,46)); c.paste(bk,(670,10)); matte(c,'/tmp/m_c.png'); Image.open('/tmp/m_c.png').crop((670,10,670+bk.width,10+bk.height)).save('/tmp/m_back.png')
