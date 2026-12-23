"""Pre-rendered faces for the watch view and for devices without WebGL. Needs the dev server on :5199 and playwright.
Writes public/models/faces.webp and src/render/faces.json"""
import json,io,os
from playwright.sync_api import sync_playwright
from PIL import Image
R=os.path.dirname(os.path.abspath(__file__))+'/../..'; Z=300; C=6
F=[]
for e in ['neutral','happy','sad','excited','angry','confused','laughing']:
    for m,j in (('rest',None),('mid',{'jawOpen':.26,'mouthLowerDownL':.15,'mouthLowerDownR':.15}),('open',{'jawOpen':.58})): F.append((f'{e}.{m}',dict(emotion=e,i=.9,morphs=j or {},noblink=1)))
F+=[('round',dict(morphs={'jawOpen':.4,'mouthFunnel':.6},noblink=1)),('pucker',dict(morphs={'jawOpen':.18,'mouthPucker':.75},noblink=1)),('teeth',dict(morphs={'jawOpen':.08,'mouthRollLower':.55,'mouthUpperUpL':.28,'mouthUpperUpR':.28},noblink=1)),('seal',dict(morphs={'mouthRollLower':.35,'mouthRollUpper':.3,'mouthPressL':.35,'mouthPressR':.35},noblink=1)),
    ('blink',dict(morphs={'eyeBlinkL':1,'eyeBlinkR':1})),('sleep',dict(morphs={'eyeBlinkL':1,'eyeBlinkR':1,'browInnerUp':.2},i=.3,emotion='sad')),('thinking',dict(conv='thinking',noblink=1)),('listening',dict(conv='listening',noblink=1))]
rows=-(-len(F)//C); im=Image.new('RGB',(Z*C,Z*rows)); idx={}
with sync_playwright() as p:
    b=p.chromium.launch(args=['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist']); g=b.new_page(viewport={'width':Z,'height':Z},device_scale_factor=2)
    g.goto('http://localhost:5199/tools/character/poses.html'); g.wait_for_function('window.ready'); g.evaluate("load('/models/jinx-full.glb')")
    for i,(n,a) in enumerate(F):
        g.evaluate('a=>shot(a)',{'shot':'face','t':1.6,**a}); im.paste(Image.open(io.BytesIO(g.screenshot())).convert('RGB').resize((Z,Z),Image.LANCZOS),((i%C)*Z,(i//C)*Z)); idx[n]=i
im.save(R+'/public/models/faces.webp',quality=86); json.dump({'cols':C,'rows':rows,'index':idx},open(R+'/src/render/faces.json','w')); print(len(F),os.path.getsize(R+'/public/models/faces.webp')//1024,'KB')
