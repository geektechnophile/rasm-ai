"""Solid body, neck and hair cap from measured cross-sections.

Widths come from the front sheet, depths from the two side sheets (all in cm: +x character's left, +y up, +z forward).
The surface is a signed-distance field, so neck, shoulders, back and limbs join without seams.
Colour is projected from four matching views in ref/ and baked into one atlas."""
import os, numpy as np, cv2
from scipy import ndimage
from skimage import measure
REF=os.path.join(os.path.dirname(os.path.abspath(__file__)),'ref/'); W=os.path.join(os.path.dirname(os.path.abspath(__file__)),'work/')
S=1.62/996
def ss(a,b,x): t=np.clip((x-a)/(b-a),0,1); return t*t*(3-2*t)
def smin(a,b,k): h=np.maximum(k-np.abs(a-b),0)/k; return np.minimum(a,b)-h*h*k*.25

# y, half width, front z, back z
TORSO=np.array([(136,4.6,2.6,-4.6),(134.5,5.6,2.6,-5.6),(133,7.4,3.0,-6.5),(131.5,9.2,3.7,-7.2),(130,10.4,4.8,-7.7),(128,10.9,6.2,-8.2),(126,11.0,7.6,-8.5),(124,11.0,8.8,-8.6),(122,10.9,9.5,-8.5),(120,10.8,9.9,-8.2),(117,10.6,10.2,-7.6),(114,10.3,10.6,-7.0),(110,9.9,10.6,-6.2),(107,9.5,10.5,-5.6),(104,9.7,10.4,-5.3),(100,11.4,10.3,-5.9),(97,13.4,10.4,-6.8),(94,14.9,10.4,-7.6),(90,15.8,10.4,-8.1),(86,16.1,10.3,-8.1),(83,16.0,10.2,-7.6),(80,15.8,10.0,-7.0),(77,15.5,9.6,-6.2)])
NECK=np.array([(130,4.6,1.6,-6.2),(132,4.6,2.4,-6.1),(134,4.45,2.9,-5.7),(136,4.3,3.2,-5.0),(138,4.2,3.5,-4.4),(140,4.15,3.7,-3.9),(143,4.2,3.6,-3.6),(147,4.3,3.0,-3.6)])
# y, inner x, outer x, front z, back z
LEG=np.array([(90,1.2,15.4,9.6,-7.6),(86,.9,16.0,9.9,-7.6),(83,.6,16.0,10.0,-7.2),(80,.7,16.0,10.1,-6.9),(76,1.3,16.0,9.9,-6.0),(72,1.8,15.9,9.6,-5.6),(65,3.3,15.5,8.6,-5.0),(60,4.0,14.8,7.5,-4.6),(55,4.8,14.4,6.2,-4.5),(50,5.3,14.6,5.3,-5.7),(46,5.7,15.0,3.9,-7.2),(43.6,5.7,15.2,3.0,-7.7),(41.5,6.0,15.3,2.2,-8.0),(38,6.3,15.4,1.7,-8.2),(35,6.7,15.3,1.2,-8.1),(30,7.6,14.9,.5,-7.5),(25,8.0,14.8,.1,-7.2),(21,8.0,15.2,1.0,-7.8),(17,8.0,15.4,1.6,-8.3),(14,8.1,15.3,3.0,-8.8),(12,8.1,15.6,4.6,-9.0),(10,8.0,16.0,7.2,-9.0),(8.3,7.9,16.6,10.4,-9.1),(6.8,7.7,17.1,13.2,-9.2),(5,7.6,17.7,14.6,-9.3),(3,7.6,18.2,15.2,-9.4),(0,7.9,18.4,15.2,-9.3)])
CUFF=np.array([(29.6,6.6,15.9,1.0,-9.2),(28,6.2,16.4,1.5,-10.2),(26,5.7,17.4,1.6,-10.8),(23,5.1,18.8,1.8,-10.9),(20,4.8,19.5,1.6,-10.8),(18.4,4.9,19.4,1.0,-10.2)])
# the leg itself, under the trousers and inside the boot
SKINLEG=np.array([(90,2.4,13.6,8.2,-6.2),(83,1.6,14.4,8.6,-6.0),(76,2.4,14.6,8.4,-5.0),(65,4.4,14.2,7.2,-4.2),(55,5.9,13.3,5.0,-4.0),(50,6.3,13.4,3.9,-5.0),(46,6.3,14.0,3.1,-6.6),(43.6,6.0,14.6,2.7,-7.4),(41.5,6.1,15.0,2.1,-7.8),(38,6.4,15.2,1.6,-8.0),(35,6.8,15.1,1.1,-7.9),(30,7.8,14.6,.3,-7.2),(25,8.5,14.2,-.3,-6.6),(21,8.8,14.0,-.4,-6.4),(16,8.8,14.0,-.4,-6.4)])
# centre x, y, centre z, half width, half depth
ARM=np.array([(131.4,12.2,-3.6,1.6,1.8),(130.6,12.4,-3.6,3.0,3.3),(129.5,12.6,-3.6,3.75,4.05),(128,12.75,-3.6,4.1,4.45),(126,13.0,-3.6,4.2,4.5),(124,13.4,-3.55,4.0,4.35),(120,14.25,-3.3,3.6,4.05),(117,15.05,-3.15,3.5,4.0),(114,15.85,-3.05,3.55,3.95),(110,17.35,-3.0,3.3,3.8),(107,18.5,-3.0,3.4,3.6),(104,19.6,-2.95,3.65,3.65),(101,20.7,-2.5,3.95,4.1),(97,21.8,-1.6,3.8,3.95),(94,23.05,-.55,3.25,3.45),(90,24.6,.95,2.65,2.95),(88.4,25.1,1.5,2.75,3.0),(87.4,25.4,1.8,3.2,3.35),(86,25.7,2.1,3.2,3.35),(85.2,25.85,2.3,2.5,2.8),(83.4,26.2,2.7,2.1,2.5)])
# back of the hair, y, half width, front z, back z
CAP=np.array([(161.8,2.2,2.2,-3.4),(161,3.7,4.6,-5.0),(160,5.0,6.6,-6.4),(158,6.7,8.4,-7.8),(156,7.7,9.2,-8.5),(154,8.3,9.6,-8.9),(151,8.75,9.4,-8.9),(148,8.7,9.0,-8.4),(146,8.2,8.6,-7.9),(144,7.2,8.0,-7.1),(142,5.9,7.0,-6.1),(140.6,4.7,5.0,-5.2)])

def tube(P,x0,x1,zf,zb,ys,p,round_=1.0):
    """superellipse sections stacked over height; distance is first-order accurate"""
    y=P[...,1]; o=np.argsort(ys); ip=lambda v:np.interp(y,ys[o],v[o]); a,b,c,d=ip(x0),ip(x1),ip(zf),ip(zb)
    u=np.abs(P[...,0]-(a+b)/2)/((b-a)/2)+1e-6; v=np.abs(P[...,2]-(c+d)/2)/((c-d)/2)+1e-6; rx,rz=(b-a)/2,(c-d)/2
    f=(u**p+v**p)**(1/p); g=np.hypot(u**(p-1)*f**(1-p)/rx,v**(p-1)*f**(1-p)/rz); dd=(f-1)/np.maximum(g,1e-3)
    dy=np.maximum(y-ys.max(),ys.min()-y); return np.where(dy>0,np.hypot(np.maximum(dd,0),np.maximum(dy,0)),np.maximum(dd,dy) if round_==0 else -smin(-dd,-dy,round_))
def capsule(P,a,b,ra,rb):
    a,b=np.array(a,float),np.array(b,float); ab=b-a; t=np.clip(((P-a)@ab)/(ab@ab),0,1); return np.linalg.norm(P-(a+t[...,None]*ab),axis=-1)-(ra+(rb-ra)*t)
def ell(P,c,r): r=np.array(r,float); q=(P-np.array(c,float))/r; k=np.linalg.norm(q,axis=-1); return (k-1)*k/np.maximum(np.linalg.norm(q/r,axis=-1),1e-6)
def f_torso(P):
    A=np.abs(P[...,0]); Q=np.stack([A,P[...,1],P[...,2]],-1); T=TORSO
    d=tube(P,-T[:,1],T[:,1],T[:,2],T[:,3],T[:,0],2.35,2.); N=NECK; n=tube(P,-N[:,1],N[:,1],N[:,2],N[:,3],N[:,0],2.05)
    d=smin(d,n,3.2); d=smin(d,capsule(Q,(3.0,133.6,-2.8),(11.6,130.0,-3.5),1.9,2.8),2.4)     # trapezius to shoulder
    d=smin(d,ell(Q,(5.1,119.2,5.6),(5.1,5.4,5.9)),2.2)                                       # chest
    d=smin(d,ell(Q,(6.4,87.4,-2.6),(7.6,8.2,6.6)),3.0)                                        # seat
    d=smin(d,ell(Q,(6.6,123.5,-5.0),(4.4,7.0,4.3)),3.0)                                       # shoulder blades
    d=d+.55*np.exp(-(P[...,0]/1.5)**2)*ss(-2,-5,P[...,2])*ss(98,106,P[...,1])*ss(133,127,P[...,1])  # spine groove
    return d
def f_leg(P):
    A=np.abs(P[...,0]); Q=np.stack([A,P[...,1],P[...,2]],-1); L=LEG; C=CUFF
    d=tube(Q,L[:,1],L[:,2],L[:,3],L[:,4],L[:,0],2.25,.8); return smin(d,tube(Q,C[:,1],C[:,2],C[:,3],C[:,4],C[:,0],2.6,.4),.5)
def f_arm(P):
    A=np.abs(P[...,0]); Q=np.stack([A,P[...,1],P[...,2]],-1); a=ARM; return tube(Q,a[:,1]-a[:,3],a[:,1]+a[:,3],a[:,2]+a[:,4],a[:,2]-a[:,4],a[:,0],2.05,1.2)
def f_skinleg(P): A=np.abs(P[...,0]); L=SKINLEG; return tube(np.stack([A,P[...,1],P[...,2]],-1),L[:,1],L[:,2],L[:,3],L[:,4],L[:,0],2.15,.8)
def f_core(P): return smin(f_torso(P),f_leg(P),1.6)      # clothed outline: what the garments are fitted to
def f_body(P):
    t=smin(f_torso(P)+.35*ss(99,92,P[...,1]),f_skinleg(P),1.6); return smin(t,f_arm(P),1.9*ss(117,124,P[...,1])+.05)
def hairline(y): return np.interp(y,[139,143,145,147,149,151,153,155.3,157],[-2.2,-1.6,-1.2,1.7,2.6,3.8,5.4,8.6,20])
def f_cap(P,cut=True):
    """swept-back hair: narrow at the temples, widest behind the ears"""
    C=CAP; T=np.stack([P[...,0]/(1-.20*ss(-4,5,P[...,2])*ss(158,150,P[...,1])),P[...,1],P[...,2]],-1); d=tube(T,-C[:,1],C[:,1],C[:,2],C[:,3],C[:,0],2.15,1.0)
    if not cut: return d
    return -smin(-d,-(P[...,2]-hairline(P[...,1]))*.8,.8)

def surface(f,lo,hi,cell):
    ax=[np.arange(l,h+cell,cell) for l,h in zip(lo,hi)]; D=np.stack([f(np.stack(np.meshgrid(ax[0],[y],ax[2],indexing='ij'),-1)[:,0]) for y in ax[1]],1)
    V,F,_,_=measure.marching_cubes(D,0,spacing=(cell,)*3); V=V+np.array(lo)
    g=lambda P:np.stack([f(P+np.eye(3)[i]*.12)-f(P-np.eye(3)[i]*.12) for i in range(3)],-1)
    for _ in range(3): n=g(V); V=V-n/np.maximum((n**2).sum(-1,keepdims=True),1e-3)*f(V)[:,None]*.24*.9
    # remove slivers: weld vertices closer than a third of a cell
    key=np.round(V/(cell*.34)).astype(int); _,ix,inv=np.unique(key,axis=0,return_index=True,return_inverse=True); inv=inv.ravel(); F=inv[F]; V=V[ix]; F=F[(F[:,0]!=F[:,1])&(F[:,1]!=F[:,2])&(F[:,0]!=F[:,2])]
    N=g(V); N/=np.maximum(np.linalg.norm(N,axis=1,keepdims=True),1e-9); fn=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]])
    if (fn*N[F].mean(1)).sum()<0: F=F[:,::-1]
    return V,F,N

# ------------------------------------------------------------------ reference views
def pushpull(I,k):
    I=I.astype('f4')*k[...,None]; w=k.astype('f4'); st=[]
    while min(w.shape)>2: st.append((I,w)); h=(max(1,w.shape[1]//2),max(1,w.shape[0]//2)); I=cv2.resize(I,h,interpolation=cv2.INTER_AREA); w=cv2.resize(w,h,interpolation=cv2.INTER_AREA)
    c=I/np.maximum(w,1e-6)[...,None]
    for I,w in st[::-1]: up=cv2.resize(c,w.shape[::-1],interpolation=cv2.INTER_LINEAR); a=np.clip(w,0,1)[...,None]; c=np.where(a>0,I/np.maximum(w,1e-6)[...,None]*a+up*(1-a),up)
    return c
class View:
    def __init__(s,img,mask,fu,fv,er=5): k=cv2.erode(mask.astype('u1'),np.ones((er,er)))>0; s.k=mask; s.I=np.clip(pushpull(img,k),0,255).astype('u1'); s.fu,s.fv=fu,fv
    def __call__(s,P): u,v=s.fu(P).astype('f4'),s.fv(P).astype('f4'); return np.concatenate([cv2.remap(s.I,u[i:i+30000,None],v[i:i+30000,None],cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)[:,0] for i in range(0,len(u),30000)])
def gray_mask(I):
    I=I.astype('f4'); bg=np.median(np.r_[I[:8].reshape(-1,3),I[:,:8].reshape(-1,3)],0); m=np.abs(cv2.GaussianBlur(I,(0,0),1)-bg).max(2)>14
    m=ndimage.binary_closing(ndimage.binary_opening(m,iterations=2),iterations=4); m=ndimage.binary_fill_holes(m); l,n=ndimage.label(m); return l==1+np.argmax(ndimage.sum(m,l,range(1,n+1)))
def side_view(name,sgn,u0):
    I=cv2.imread(REF+name); m=gray_mask(I); r=np.where(m.any(1))[0]; k=(r[-1]-r[0])/162.; return View(I,m,lambda P:(u0-P[:,2]*sgn)*k,lambda P:r[-1]-P[:,1]*k)
def view(n):
    if n=='F':
        f=cv2.imread(W+'bfront.png'); m=cv2.imread(W+'bmask.png',0)>127; c=np.zeros(f.shape[:2],'u1'); c[1140:2330,782:818]=255; g=f[1100:2360,700:900]; f[1100:2360,700:900]=cv2.inpaint(g,c[1100:2360,700:900],7,cv2.INPAINT_TELEA); return View(f,m,lambda P:(P[:,0]/100/S+200)*4,lambda P:(1021-P[:,1]/100/S)*4,9)
    if n=='B':
        b=cv2.imread(REF+'back_no_braids.png'); mb=gray_mask(b); r=np.where(mb.any(1))[0]; k=(r[-1]-r[0])/162.; return View(b,mb,lambda P:336-P[:,0]*k,lambda P:r[-1]-P[:,1]*k)
    return side_view({'L':'side_left.png','l':'torso_left.png','R':'side_right.png','r':'torso_right.png'}[n],1 if n in'Ll' else -1,33.5 if n in'Ll' else 33.7)

def raster(uv,F,size,attrs):
    """per-texel interpolation of vertex attributes over the atlas"""
    H,Wd=size; out=[np.zeros((H,Wd,a.shape[1]),'f4') for a in attrs]; hit=np.zeros((H,Wd),bool); T=uv[F]
    lo=np.floor(T.min(1)-1).astype(int); hi=np.ceil(T.max(1)+1).astype(int); a,b,c=T[:,0],T[:,1],T[:,2]; den=(b[:,1]-c[:,1])*(a[:,0]-c[:,0])+(c[:,0]-b[:,0])*(a[:,1]-c[:,1])
    for i in range(len(F)):
        if abs(den[i])<1e-6: continue
        x0,y0=np.maximum(lo[i],0); x1,y1=np.minimum(hi[i],(Wd-1,H-1)); X,Y=np.meshgrid(np.arange(x0,x1+1),np.arange(y0,y1+1))
        w0=((b[i,1]-c[i,1])*(X-c[i,0])+(c[i,0]-b[i,0])*(Y-c[i,1]))/den[i]; w1=((c[i,1]-a[i,1])*(X-c[i,0])+(a[i,0]-c[i,0])*(Y-c[i,1]))/den[i]; w2=1-w0-w1
        k=(w0>-.02)&(w1>-.02)&(w2>-.02)
        if not k.any(): continue
        yy,xx=Y[k],X[k]; hit[yy,xx]=True
        for o,at in zip(out,attrs): v=at[F[i]]; o[yy,xx]=w0[k,None]*v[0]+w1[k,None]*v[1]+w2[k,None]*v[2]
    return out,hit
def charts(V,F,N,part,size,pad=5):
    """split by body part and facing direction, project each piece flat, pack into rows"""
    fn=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]]); fn/=np.maximum(np.linalg.norm(fn,axis=1,keepdims=True),1e-9); n=.4*fn+.6*N[F].mean(1)
    sc=np.stack([n[:,2]*1.12,-n[:,2]*1.12,n[:,0],-n[:,0]],1); adj=measure  # smooth the direction choice so islands stay large
    I=F.ravel(); cnt=np.bincount(I,minlength=len(V))
    for _ in range(6): vs=np.stack([np.bincount(I,np.repeat(sc[:,k],3),len(V))/np.maximum(cnt,1) for k in range(4)],1); sc=.4*sc+.6*vs[F].mean(1)
    lab=sc.argmax(1); fp=part[F]; fp=np.where(fp[:,0]==fp[:,1],fp[:,0],fp[:,2]); key=fp*4+lab; proj=[(0,1,1),(0,1,-1),(2,1,-1),(2,1,1)]
    Vi=[];Fo=np.zeros_like(F);uv=[]; dens=(1.3,1.0,.8,.8);boxes=[];off=0
    for k in np.unique(key):
        t=np.where(key==k)[0]; ids,inv=np.unique(F[t],return_inverse=True); Fo[t]=inv.reshape(-1,3)+off; off+=len(ids); a,b,s=proj[k%4]; q=np.stack([V[ids,a]*s,-V[ids,b]],1)*dens[k%4]*(.85 if k>=12 else 1); lo=q.min(0); boxes.append((q.max(0)-lo)); uv.append(q-lo); Vi.append(ids)
    H,Wd=size; order=np.argsort([-b[1] for b in boxes]); lo,hi=1.,60.
    def pack(d):
        x=y=pad; rh=0; pos={}
        for i in order:
            w,h=boxes[i]*d+pad*2
            if x+w>Wd-pad: x=pad; y+=rh; rh=0
            if y+h>H-pad or w>Wd-2*pad: return None
            pos[i]=(x,y); x+=w; rh=max(rh,h)
        return pos
    for _ in range(30): m=(lo+hi)/2; lo,hi=(m,hi) if pack(m) else (lo,m)
    pos=pack(lo); print(f'    {len(boxes)} charts, {lo:.1f} px/cm'); return np.concatenate(Vi),Fo,np.concatenate([u*lo+np.array(pos[i])+pad for i,u in enumerate(uv)])
def finish(A,hit):
    """grow colours past chart edges so filtering never picks up the background"""
    h=hit.astype('u1'); k=np.ones((3,3),'u1')
    for _ in range(7): g=cv2.dilate(h,k); D=cv2.dilate(A,k); e=(g>0)&(h==0); A[e]=D[e]; h=g
    A[h==0]=(60,60,70); return A
def bake_body(V,F,N,part,size):
    ids,F2,uv=charts(V,F,N,part,size); (P,Nm,Pt),hit=raster(uv,F2,size,[V[ids],N[ids],part[ids][:,None].astype(float)]); p=P[hit]; n=Nm[hit]; pt=np.round(Pt[hit,0]).astype('i1'); lg=pt>2; near=near_clothes(p,pt); p[lg,1]=np.clip(p[lg,1],28.8,41.2); n=n/np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-6)
    del P,Nm,Pt; out=np.zeros((len(p),3),'f4')
    for vn in 'FBLRlr':
        vw=view(vn)
        for i in range(0,len(p),400000): j=slice(i,i+400000); out[j]+=weights(p[j],n[j],pt[j],vn)[:,None]*vw(p[j])
        del vw
    x,y,z=p.T; arm=(pt==1)|(pt==2); skin=np.array([150,166,202.],'f4'); k=(np.maximum(ss(138.0,139.5,y),ss(133.2,135,y)*ss(-.2,.3,n[:,2])*ss(4.3,3.4,np.abs(x)))*(~arm)).astype('f4'); lum=1-.12*np.clip(-n[:,2],0,1); out=out*(1-k[:,None])+skin*lum[:,None]*k[:,None]   # bare neck under the hair
    A=np.zeros(size+(3,),'u1'); A[hit]=np.clip(out,0,255); return ids,F2,uv/np.array([size[1],size[0]]),finish(undress(A,hit,near),hit)
def near_clothes(p,pt):
    """where the sheets show clothing on or right next to the skin"""
    import garments as GM
    x,y,z=p.T; th=np.arctan2(x,z-.4); arm=(pt==1)|(pt==2); left=x>0; strap=(z<-2)&(y>120)&(y<137)&(np.abs(x)<np.interp(y,[121,129,131,137],[2.4,2.4,5.5,8.5]))
    return np.where(arm,np.where(left,(y<122.5),(y<103.)),(((y>107.8)&(y<GM.top_edge(th)+1.3))|(y<102.2)|strap)&(pt==0))
def undress(A,hit,near):
    """replace leather, purple and olive texels by the skin around them, so nothing is painted on the body"""
    I=A.astype('i2'); B,G_,R=I[...,0],I[...,1],I[...,2]; v=I.max(2); w=cv2.GaussianBlur(v.astype('f4'),(0,0),2)
    bad=(w<118)|((R-G_>34)&(B-G_>12))|((G_-B>16)&(np.abs(R-G_)<16)&(v<175))|((R-B<20)&(v<128)); zone=np.zeros(hit.shape,bool); zone[hit]=near; bad&=zone&~((B-R>4)&(v>112)); bad=cv2.dilate((bad&hit).astype('u1'),np.ones((13,13),'u1'))>0; bad&=zone; good=hit&~bad
    sc=2; k=good[::sc,::sc]; f=pushpull(A[::sc,::sc],k); f=cv2.GaussianBlur(f.astype('f4'),(0,0),3); f=cv2.resize(f,(A.shape[1],A.shape[0]),interpolation=cv2.INTER_LINEAR)
    a=cv2.GaussianBlur((bad|~hit).astype('f4'),(0,0),3)[...,None]; a=np.maximum(a,bad[...,None]); return np.clip(A*(1-a)+f*a,0,255).astype('u1')
def weights(p,n,pt,vn):
    x,y,z=p.T; arm=(pt==1)|(pt==2); left=x>0; q=4.
    wf=np.maximum(n[:,2],0)**q*1.5+1e-3; wb=np.maximum(-n[:,2],0)**q*1.3+1e-3; ws=np.abs(n[:,0])**q
    t=wf+wb+ws; return ({'F':wf,'B':wb,'L':ws*(left&arm),'R':ws*(~left&arm),'l':ws*(left&~arm),'r':ws*(~left&~arm)}[vn]/t).astype('f4')   # the arm hides the flank in the full side sheets, so the trunk uses the armless ones
def bake_cap(V,F,N,size):
    part=np.zeros(len(V),int); ids,F2,uv=charts(V,F,N,part,size); (P,Nm),hit=raster(uv,F2,size,[V[ids],N[ids]]); p=P[hit]; n=Nm[hit]
    I=cv2.imread(REF+'head_side.png'); m=gray_mask(I); hsv=cv2.cvtColor(I,cv2.COLOR_BGR2HSV); hair=m&(hsv[...,0]>92)&(hsv[...,0]<118)&(hsv[...,1]>90); hair[480:]=False; hair=ndimage.binary_opening(hair,iterations=2)
    sd=View(I,hair,lambda P:369-P[:,2]*17.6,lambda P:(551-P[:,1]*3.34)*5.268,9)
    B=cv2.imread(REF+'back_no_braids.png'); mb=gray_mask(B); r=np.where(mb.any(1))[0]; k=(r[-1]-r[0])/162.; h=cv2.cvtColor(B,cv2.COLOR_BGR2HSV); hb=mb&(h[...,0]>92)&(h[...,0]<118)&(h[...,1]>90); hb[240:]=False; hb[:,420:]=False
    bk=View(B,hb,lambda P:336-P[:,0]*k,lambda P:r[-1]-P[:,1]*k,7)
    wb=np.maximum(-n[:,2],0)**3+1e-3; ws=np.abs(n[:,0])**3+.6*np.maximum(n[:,1],0)**3+np.maximum(n[:,2],0)**3+1e-3; a=(wb/(wb+ws))[:,None]; c=bk(p)*a+sd(p)*(1-a)
    A=np.zeros(size+(3,),'u1'); A[hit]=np.clip(c,0,255); return ids,F2,uv/np.array([size[1],size[0]]),finish(A,hit)
def parts(V):   # 0 trunk, 1/2 arms, 3/4 legs
    a=f_arm(V)<np.minimum(f_torso(V),f_leg(V))+.2; r=V[:,0]<0; leg=V[:,1]<82; return np.where(a,np.where(r,1,2),np.where(leg,np.where(r,3,4),0))
def body(cell): V,F,N=surface(f_body,(-31,-.6,-13),(31,147.5,17.5),cell); return V,F,N
def cap(cell): return surface(f_cap,(-10.5,139,-11),(10.5,163.5,12),cell)
