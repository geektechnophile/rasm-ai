"""Measures the walk on the real mesh, every 1/60 s: how far the boots go below the floor, how far a planted sole slides, and jumps of the hips.
Needs the dev server on 5199: npx vite --port 5199. Usage: check_walk.py [glb url]"""
import sys,numpy as np
from playwright.sync_api import sync_playwright
glb=sys.argv[1] if len(sys.argv)>1 else '/models/jinx-low.glb'; N=int(sys.argv[2]) if len(sys.argv)>2 else 240
JS='''async n=>{const {AvatarEngine}=await import('/src/core/engine.ts');const S=window.rigScene;let L;S.traverse(o=>{if(o.isMesh&&o.name==='leather')L=o});const P=S.getObjectByName('pelvis');
 const pos=L.geometry.attributes.position;const v=P.position.clone(),pick={R:[],L:[]};for(let i=0;i<pos.count;i++)if(pos.getY(i)<.045)pick[pos.getX(i)<0?'R':'L'].push(i);
 const e=new AvatarEngine(7),out=[];e.setPosture('walking');for(let f=0;f<n+180;f++){const p=e.update(1/60,{camera:[0,1.25,3],speech:null,userLevel:null});window.applyPose(p);if(f<180&&f>5&&n>0&&!window.full)continue;const r={x:p.pelvis,h:p.heading,j:{}};
  for(const k of['spine','chest','head','upperarm_R','upperarm_L','forearm_R','forearm_L','thigh_R','thigh_L','shin_R','shin_L','ankle_R','ankle_L','pelvis'])r.j[k]=p.joints.get(k);
  for(const s of['R','L']){let m=9,at=0,xs=[];for(const i of pick[s]){L.getVertexPosition(i,v);v.applyMatrix4(L.matrixWorld);if(v.y<m){m=v.y;at=i}xs.push(+v.x.toFixed(4),+v.y.toFixed(4),+v.z.toFixed(4))}r[s]=xs;r['m'+s]=m}out.push(r)}return out}'''
with sync_playwright() as p:
    b=p.chromium.launch(args=['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist']);pg=b.new_page(viewport={'width':300,'height':200});pg.on('pageerror',lambda e:print('E',e))
    pg.goto('http://localhost:5199/tools/character/poses.html');pg.wait_for_function('window.ready');pg.evaluate(f"load('{glb}')");R=pg.evaluate(JS,N)
C=float(open(__file__.replace('tools/character/check_walk.py','src/core/motion.json')).read().split('"cycle":')[1].split('}')[0].split(',')[0]); sp=float(open(__file__.replace('tools/character/check_walk.py','src/core/motion.json')).read().split('"stride":')[1].split('}')[0].split(',')[0]); R=R[-N:]
mn={s:np.array([r['m'+s] for r in R])*100 for s in 'RL'}; print('boots below the floor, cm: deepest right %.1f, left %.1f; frames deeper than 0.5 cm: %d and %d of %d'%(-mn['R'].min(),-mn['L'].min(),(mn['R']<-.5).sum(),(mn['L']<-.5).sum(),len(R)))
X=np.array([r['x'] for r in R]); d=np.diff(X,axis=0)*6000; print('hips: speed cm/s sideways %.0f up/down %.0f fore/aft %.0f; largest change of speed between frames %.0f cm/s'%(*np.abs(d).max(0),np.abs(np.diff(d,axis=0)).max()))
for k in R[0]['j']:
    q=np.array([r['j'][k] for r in R]);w=2*np.degrees(np.arccos(np.clip(np.abs((q[1:]*q[:-1]).sum(1)),0,1)));a=np.abs(np.diff(w)).max()
    if a>1.2 or w.max()>9: print('  %s: up to %.1f deg per frame, step change %.1f'%(k,w.max(),a))
H=np.radians([r['h'] for r in R])[1:,None]
for s in 'RL':
    q=np.array([r[s] for r in R]).reshape(len(R),-1,3); on=(q[1:,:,1]<.003)&(q[:-1,:,1]<.003); v=q[1:]-q[:-1]; e=np.hypot(v[...,0]+np.sin(H)*sp/C/60,v[...,2]+np.cos(H)*sp/C/60)*6000; o=[np.median(e[i][on[i]]) for i in range(len(e)) if on[i].any()]
    print('  boot %s on the floor in %d of %d frames, slides %.1f cm/s (median), %.1f (90th percentile)'%(s,len(o),len(e),np.median(o),np.percentile(o,90)))
