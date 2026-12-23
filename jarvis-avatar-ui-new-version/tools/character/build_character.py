"""Builds the rigged character GLB from the cleaned sheet layers.

usage: build_character.py <full|medium|low> <out.glb>

Coordinates: 1 unit = 1 m, +Y up, character faces +Z, character's left is +X.
Body, neck and hair cap come from body.py (cross-sections measured on the front and side sheets); the face is sculpted relief."""
import warnings; warnings.filterwarnings('ignore')
import numpy as np, cv2, json, struct, sys, math, os
from scipy.spatial import Delaunay, cKDTree
from scipy import ndimage, sparse
from skimage import measure
import os; sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import body as BD, garments as GM
W=os.path.join(os.path.dirname(os.path.abspath(__file__)),'work/'); LOD=sys.argv[1]; OUT=sys.argv[2]
Q={'full':1.0,'medium':1.45,'low':2.1}[LOD]; TX={'full':1.0,'medium':.5,'low':.25}[LOD]
S=1.62/996; BX,BY=200.,1021.            # body quarter-pixels -> metres
HS=138/1896*1.062; AX=1152.              # head pixels -> body quarter-pixels
CHIN=171.5; HZ=11.
def b3(x,y,z): return np.stack([(np.asarray(x)-BX)*S,(BY-np.asarray(y))*S,np.asarray(z)*S],-1)
def h3(x,y,z): return b3((np.asarray(x)-AX)*HS+BX,(np.asarray(y)-2055.)*HS+CHIN,np.asarray(z)*HS+HZ)

# ------------------------------------------------------------------ skeleton (quarter-pixel positions, z in the same unit)
J={}; order=[]
def j(n,p,x,y,z=0): J[n]=(p,np.array([(x-BX)*S,(BY-y)*S,z*S])); order.append(n)
j('root',None,200,1021); j('pelvis','root',200,462); j('spine','pelvis',200,405); j('chest','spine',200,325); j('neck','chest',200,206,-7); j('head','neck',200,166,-3)
for sd,m in (('R',-1),('L',1)):   # character right is on the viewer's left
    X=lambda a:200+m*a
    j(f'shoulder_{sd}','chest',X(26),214,-9); j(f'upperarm_{sd}',f'shoulder_{sd}',X(78),232,-22); j(f'forearm_{sd}',f'upperarm_{sd}',X(115),366,-18); j(f'wrist_{sd}',f'forearm_{sd}',X(157),503,14)
    j(f'thigh_{sd}','pelvis',X(46),484); j(f'shin_{sd}',f'thigh_{sd}',X(60),738,-6); j(f'ankle_{sd}',f'shin_{sd}',X(76),934,-20); j(f'boot_toe_{sd}',f'ankle_{sd}',X(84),998,34)
EYE={'R':868.,'L':1435.}; EYEY=1220.; ER=205.; EZ={}
def add_world(n,p,v): J[n]=(p,np.asarray(v,float)); order.append(n)

# ------------------------------------------------------------------ glTF writer
class G:
    def __init__(s): s.b=bytearray(); s.v=[]; s.a=[]; s.j={"asset":{"version":"2.0","generator":"jarvis-avatar/tools/character"},"scene":0}
    def raw(s,d,t=None):
        while len(s.b)%4: s.b.append(0)
        o={"buffer":0,"byteOffset":len(s.b),"byteLength":len(d)}
        if t:o["target"]=t
        s.b+=d; s.v.append(o); return len(s.v)-1
    def acc(s,a,ty,ct,t=None,mm=False):
        a=np.ascontiguousarray(a); o={"bufferView":s.raw(a.tobytes(),t),"componentType":ct,"count":len(a),"type":ty}
        if mm:o["min"]=a.min(0).tolist();o["max"]=a.max(0).tolist()
        s.a.append(o); return len(s.a)-1
gl=G(); MESH=[]; IMG=[]; MAT=[]; REP=set()   # REP: textures that repeat
def image(img,name,fmt='.jpg',q=88):
    if TX<1: img=cv2.resize(img,None,fx=TX,fy=TX,interpolation=cv2.INTER_AREA)
    ok,e=cv2.imencode(fmt,img,[cv2.IMWRITE_JPEG_QUALITY,q] if fmt=='.jpg' else [cv2.IMWRITE_PNG_COMPRESSION,9])
    IMG.append({"bufferView":gl.raw(e.tobytes()),"mimeType":"image/jpeg" if fmt=='.jpg' else "image/png","name":name}); return len(IMG)-1
def mat(name,tex=None,color=(1,1,1,1),rough=.8,metal=0.,double=False,alpha=None,emis=None,nrm=None,ns=1.,etex=None):
    if LOD=='low': nrm=None      # weak graphics: skip surface grain
    m={"name":name,"pbrMetallicRoughness":{"baseColorFactor":list(color),"roughnessFactor":rough,"metallicFactor":metal},"doubleSided":double}
    if tex is not None:m["pbrMetallicRoughness"]["baseColorTexture"]={"index":tex}
    if alpha=='MASK':m["alphaMode"]="MASK";m["alphaCutoff"]=.45
    if alpha=='BLEND':m["alphaMode"]="BLEND"
    if emis:m["emissiveFactor"]=list(emis)
    if nrm is not None:m["normalTexture"]={"index":nrm,"scale":ns}
    if etex is not None:m["emissiveTexture"]={"index":etex}
    MAT.append(m); return len(MAT)-1
def normals(P,F,group=None):
    n=np.cross(P[F[:,1]]-P[F[:,0]],P[F[:,2]]-P[F[:,0]]); N=np.zeros_like(P); idx=F if group is None else group[F]
    A=np.zeros((P.shape[0] if group is None else group.max()+1,3))
    for k in range(3): np.add.at(A,idx[:,k],n)
    if group is not None:A=A[group]
    return A/np.maximum(np.linalg.norm(A,axis=1,keepdims=True),1e-12)
def mesh(name,P,F,mt,uv=None,Wt=None,morphs=None,col=None,group=None,N=None):
    """Wt: dict joint->weight array"""
    assert np.isfinite(P).all(),f"{name}: bad vertex"
    P=P.astype('f4'); N=(normals(P,F,group) if N is None else N).astype('f4')
    names=list(Wt); M=np.stack([Wt[n] for n in names],1); top=np.argsort(-M,1)[:,:4]; w=np.take_along_axis(M,top,1); w/=np.maximum(w.sum(1,keepdims=True),1e-9)
    if w.shape[1]<4: pad=4-w.shape[1]; w=np.pad(w,((0,0),(0,pad))); top=np.pad(top,((0,0),(0,pad)))
    ids=np.array([order.index(n) for n in names])[top]; ids[w==0]=0
    pr={"attributes":{"POSITION":gl.acc(P,"VEC3",5126,34962,True),"NORMAL":gl.acc(N,"VEC3",5126,34962),"JOINTS_0":gl.acc(ids.astype('u2'),"VEC4",5123,34962),"WEIGHTS_0":gl.acc(w.astype('f4'),"VEC4",5126,34962)},"material":mt}
    if uv is not None: pr["attributes"]["TEXCOORD_0"]=gl.acc(uv.astype('f4'),"VEC2",5126,34962)
    if col is not None: pr["attributes"]["COLOR_0"]=gl.acc(col.astype('f4'),"VEC3",5126,34962)
    pr["indices"]=gl.acc(F.reshape(-1).astype('u4'),"SCALAR",5125,34963)
    o={"name":name,"primitives":[pr]}
    if morphs:
        pr["targets"]=[{"POSITION":gl.acc(d.astype('f4'),"VEC3",5126,None,True)} for d in morphs.values()]
        o["extras"]={"targetNames":list(morphs)}; o["weights"]=[0.]*len(morphs)
    MESH.append(o); print(f"  {name:12s} {len(P):6d} v {len(F):6d} t")

# ------------------------------------------------------------------ helpers
def smooth(a,b,x): t=np.clip((x-a)/(b-a),0,1); return t*t*(3-2*t)
def resample(poly,step,closed=True):
    p=np.vstack([poly,poly[:1]]) if closed else np.asarray(poly,float); d=np.r_[0,np.cumsum(np.hypot(*np.diff(p,axis=0).T))]; n=max(3,int(round(d[-1]/step)))
    t=np.linspace(0,d[-1],n+1)[:(-1 if closed else None)]; return np.stack([np.interp(t,d,p[:,i]) for i in(0,1)],1)
def spline(p,step,closed=True):
    from scipy.interpolate import splprep,splev
    p=np.asarray(p,float); 
    if closed:p=np.vstack([p,p[:1]])
    tck,_=splprep(p.T,s=0,per=closed,k=3 if len(p)>4 else 2); q=np.stack(splev(np.linspace(0,1,400),tck),1); return resample(q[:-1] if closed else q,step,closed)
def inside(poly,p): return measure.points_in_poly(p,poly)
def hexgrid(x0,x1,y0,y1,s):
    ys=np.arange(y0,y1,s*.866); return np.concatenate([np.stack([np.arange(x0+(i%2)*s/2,x1,s),np.full(len(np.arange(x0+(i%2)*s/2,x1,s)),y)],1) for i,y in enumerate(ys)])
def seg_d(p,a,b):
    ab=b-a; t=np.clip(((p-a)@ab)/(ab@ab),0,1); return np.linalg.norm(p-(a+t[:,None]*ab),axis=1),t
def laplace(Wt,F,n,it):
    I=np.r_[F[:,0],F[:,1],F[:,2]]; K=np.r_[F[:,1],F[:,2],F[:,0]]; A=sparse.coo_matrix((np.ones(len(I)*2),(np.r_[I,K],np.r_[K,I])),shape=(n,n)).tocsr(); A.data[:]=1; D=sparse.diags(1/np.maximum(np.asarray(A.sum(1)).ravel(),1)); A=D@A
    M=np.stack(list(Wt.values()),1)
    for _ in range(it): M=.4*M+.6*(A@M)
    return dict(zip(Wt,M.T))

# ================================================================== BODY
def build_body():
    V,T,N=BD.body({'full':.95,'medium':1.3,'low':1.8}[LOD]); pt=BD.parts(V); n=len(V); x=V[:,0]/100/S+BX; y=BY-V[:,1]/100/S
    global NECK; NECK=V/100.
    p=np.stack([x,y],1); jp=lambda k:np.array([J[k][1][0]/S+BX,BY-J[k][1][1]/S])
    Wt={k:np.zeros(n) for k in ['pelvis','spine','chest','neck','head']+[f'{a}_{d}' for d in 'RL' for a in ('shoulder','upperarm','forearm','wrist','thigh','shin','ankle','boot_toe')]}
    pel=smooth(395,455,y); che=smooth(395,330,y); nk=smooth(218,196,y); hd=smooth(182,160,y)
    core={'pelvis':pel,'chest':che*(1-nk),'neck':nk*(1-hd),'head':nk*hd}; core['spine']=np.clip(1-pel-che,0,1)
    da=BD.f_arm(V); do=np.minimum(BD.f_torso(V),BD.f_leg(V)); wd=.5+2.2*BD.ss(116,123,V[:,1]); mix=np.where(V[:,1]<134,smooth(-wd,wd,do-da),0); armw=np.zeros(n)
    for d,m in (('R',-1),('L',1)):
        u=(x-200)*m; sh=jp(f'upperarm_{d}'); el=jp(f'forearm_{d}'); wr=jp(f'wrist_{d}'); a=mix*(u>0)
        t=(p-el)@((wr-sh)/np.linalg.norm(wr-sh)); fo=smooth(-16,16,t); t2=(p-wr)@((wr-el)/np.linalg.norm(wr-el)); wi=smooth(-8,8,t2)
        Wt[f'upperarm_{d}']=a*(1-fo); Wt[f'forearm_{d}']=a*fo*(1-wi); Wt[f'wrist_{d}']=a*fo*wi; armw+=a
        Wt[f'shoulder_{d}']=smooth(24,60,u)*smooth(282,232,y)*(1-a)*.55
        side=smooth(-7,7,u); side=np.where(y>548,(u>0)*1.,side); lg=smooth(462,528,y)*side; kn=smooth(712,764,y); an=smooth(915,948,y); to=smooth(24,46,V[:,2]/100/S)*smooth(950,965,y)
        Wt[f'thigh_{d}']=lg*(1-kn); Wt[f'shin_{d}']=lg*kn*(1-an); Wt[f'ankle_{d}']=lg*an*(1-to); Wt[f'boot_toe_{d}']=lg*an*to
    L=[f'{a}_{d}' for d in 'RL' for a in ('thigh','shin','ankle','boot_toe')]
    for k in L: Wt[k]=Wt[k]*(1-np.clip(armw,0,1))
    leg=sum(Wt[k] for k in L); cl=Wt['shoulder_R']+Wt['shoulder_L']
    for k,v in core.items(): Wt[k]=v*(1-np.clip(leg,0,1))*(1-np.clip(armw,0,1))*(1-cl*(k=='chest'))
    for d in 'RL': Wt[f'shoulder_{d}']*=core['chest']
    Wt=laplace(Wt,T,n,6); global BODYW; BODYW=(V,Wt,(pt==1)|(pt==2)); hid=GM.covered(V); T=T[~hid[T].all(1)]; print('  hidden under clothes:',int(hid.sum()),'of',n); u=np.unique(T); re=np.full(n,-1); re[u]=np.arange(len(u)); V,N,pt,T=V[u],N[u],pt[u],re[T]; Wt={k:v[u] for k,v in Wt.items()}
    ids,F,uv,A=BD.bake_body(V,T,N,pt,(2048,4096))
    mesh('body',V[ids]/100.,F,mat('body',image(A,'body'),rough=.82),uv,{k:v[ids] for k,v in Wt.items()},N=N[ids])

# ================================================================== HANDS (signed-distance sculpt)
_M={}
def LEATHERTEX():
    if 'lt' not in _M: lc,ln=GM.tx_leather(); _M['lt']=[(lambda i:(REP.add(i),i)[1])(image(I,n,q=q)) for I,n,q in ((lc,'leather',88),(ln,'leather_n',90))]
    return _M['lt']
def GLOVEMAT():
    if 'g' not in _M: a,b=LEATHERTEX(); _M['g']=mat('glove',a,rough=.6,double=True,nrm=b,ns=.6)
    return _M['g']
def STUDMAT():
    if 's' not in _M: _M['s']=mat('stud',rough=.35,metal=.55)
    return _M['s']
def build_hands():
    def cap(p,a,b,ra,rb): 
        ab=b-a; t=np.clip(((p-a)@ab)/(ab@ab),0,1); return np.linalg.norm(p-(a+t[...,None]*ab),axis=-1)-(ra+(rb-ra)*t)
    def smin(a,b,k): h=np.clip(.5+.5*(b-a)/k,0,1); return b*(1-h)+a*h-k*h*(1-h)
    # hand space (cm): +y down the hand, x towards the thumb, z towards the palm
    fing=[('1',[(2.6,1.6,.6),(4.2,3.6,1.0),(4.9,5.5,1.2),(5.1,7.2,1.2)],(.98,.86,.74,.62)),
          ('2',[(2.7,7.6,0),(3.1,10.9,.1),(3.2,13.2,.35),(3.2,15.2,.7)],(.86,.76,.66,.54)),
          ('3',[(.9,8.1,0),(1.0,11.8,.1),(1.0,14.4,.4),(1.0,16.5,.8)],(.88,.78,.67,.55)),
          ('4',[(-.9,7.8,0),(-1.1,11.2,.15),(-1.15,13.6,.45),(-1.15,15.6,.85)],(.84,.74,.64,.52)),
          ('5',[(-2.5,7.0,.1),(-3.0,9.7,.25),(-3.15,11.6,.5),(-3.2,13.2,.85)],(.74,.65,.57,.47))]
    st={'full':.41,'medium':.52,'low':.66}[LOD]; ax=[np.arange(-5,7,st),np.arange(-2.4,18,st),np.arange(-2.6,3.4,st)]; X=np.stack(np.meshgrid(*ax,indexing='ij'),-1)
    tw=1.45+1.35*np.clip((X[...,1]-.2)/6.2,0,1); arch=.16*(X[...,0]/2.6)**2; q=np.stack([np.abs(X[...,0]-.1)-tw+.55,np.abs(X[...,1]-4.0)-3.5,np.abs(X[...,2]-arch-.12)-.38],-1); box=np.linalg.norm(np.maximum(q,0),axis=-1)+np.minimum(q.max(-1),0)-.72
    d=smin(box,cap(X*np.array([1,1,1.18]),np.array([0,-2.0,0.]),np.array([0,1.2,0.]),2.0,1.75)*.9,1.5); d=smin(d,cap(X,np.array([2.0,1.7,.7]),np.array([3.3,3.9,1.0]),.95,.95),1.1); d=smin(d,cap(X,np.array([-2.0,2.0,.5]),np.array([-2.2,5.6,.4]),.75,.7),.9)
    for _,c,r in fing:
        for i in range(3): d=smin(d,cap(X,np.array(c[i]),np.array(c[i+1]),r[i],r[i+1]),.45)
    V,F,_,_=measure.marching_cubes(d,0,spacing=(st,)*3); V+=np.array([a[0] for a in ax])
    skin=np.array([.66,.46,.385]); nail=np.array([.12,.32,.52]); col=np.repeat(skin[None],len(V),0); sh=1-.18*np.clip(V[:,2:3],0,1)
    # signed distance (cm) from the glove's finger openings: positive under the glove, negative on bare fingers
    near=np.stack([np.minimum.reduce([seg_d(V,np.array(c[i]),np.array(c[i+1]))[0]-r[i] for i in range(3)]) for _,c,r in fing],1); own=near.argmin(1); cut=[]
    for (k,c,r) in fing: c0,c1=np.array(c[0]),np.array(c[1]); L_=np.linalg.norm(c1-c0); cut.append((L_+.35 if k=='1' else L_*.60)-(V-c0)@((c1-c0)/L_))
    g=np.stack(cut,1)[np.arange(len(V)),own]; g=np.minimum(g,V[:,1]+1.9)
    for k,c,r in fing: tip=np.array(c[3]); nl=(np.linalg.norm(V-(tip+np.array([0,-.35,-.45])),axis=1)<.62)&(V[:,2]<tip[2]-.12); col[nl]=nail
    col*=sh*np.where(g[:,None]>-.35,.72,1)      # soft shade where the leather sits over the finger
    # the glove: a leather shell standing off the hand, cut open at the fingers, with a rolled hem
    nv=normals(V,F); nv*=np.sign(((V-V.mean(0))*nv).sum(1).mean()); lift=.17+.035*np.sin(V[:,1]*2.3+V[:,0]*1.7)*np.sin(V[:,0]*2.9-V[:,1]*.8); S0=V+nv*lift[:,None]; tri=[]; vs=list(range(len(V))); mixv=[]; cache={}
    def cross(i,j):
        k=(min(i,j),max(i,j))
        if k not in cache: t=g[k[0]]/(g[k[0]]-g[k[1]]); cache[k]=len(V)+len(mixv); mixv.append((k[0],k[1],t))
        return cache[k]
    rim=[]
    for f in F:
        on=g[f]>0; m=on.sum()
        if m==3: tri.append(f); continue
        if m==0: continue
        i=int(np.argmax(on) if m==1 else np.argmin(on)); a_,b_,c_=f[i],f[(i+1)%3],f[(i+2)%3]; p_,q_=cross(a_,b_),cross(a_,c_)
        if m==1: tri.append([a_,p_,q_]); rim.append((p_,q_))
        else: tri+= [[p_,b_,c_],[p_,c_,q_]]; rim.append((q_,p_))
    mi=np.array([(x[0],x[1]) for x in mixv]); mt_=np.array([x[2] for x in mixv])[:,None]; blend=lambda A:np.concatenate([A,A[mi[:,0]]*(1-mt_)+A[mi[:,1]]*mt_])
    GP=blend(S0); GN=blend(nv); GV=blend(V); G0=blend(np.arange(len(V))[:,None]*0.+1); GF=np.array(tri)
    rv=np.unique(np.array(rim)); r0=len(GP); rid={v:i for i,v in enumerate(rv)}; m_=len(rv); out_=GP[rv]+GN[rv]*.10; inn_=GV[rv]-GN[rv]*.10      # hem: raised lip, then down onto the finger
    GP=np.vstack([GP,GP[rv],out_,inn_]); src=np.r_[np.arange(r0),rv,rv,rv]; hem=[]
    for p_,q_ in rim: i,k=rid[p_],rid[q_]; A_,B_=r0+m_+i,r0+m_+k; hem+= [[p_,A_,q_],[q_,A_,B_],[A_,r0+2*m_+i,B_],[B_,r0+2*m_+i,r0+2*m_+k]]
    GF=np.vstack([GF,hem]); GC=np.repeat(np.array([[.060,.047,.030]]),len(GP),0)*(1+.22*np.sin(GP[:,:1]*3.1+GP[:,1:2]*1.3)*np.sin(GP[:,1:2]*2.1)); GC[r0:r0+2*m_]*=1.5; GC[r0+2*m_:]*=.4; GU=np.stack([GP[:,0]+GP[:,2]*.7,GP[:,1]],1)/7.
    used=np.unique(GF); re_=np.full(len(GP),-1); re_[used]=np.arange(len(used)); GF=re_[GF]; GP=GP[used]; GC=GC[used]; GU=GU[used]; gsrc=src[used]
    # knuckle studs and a seam piped along the back of the hand
    SP=[];SF=[];SO=[];o_=0
    for k,c,r in fing[1:]:
        c0=np.array(c[0])+[0,-.15,0]; z=c0[2]-r[0]-.32; an=np.linspace(0,2*np.pi,8,endpoint=False); rows=[(.50,.18),(.44,-.05),(.22,-.20)]; P_=np.vstack([np.stack([c0[0]+q*np.cos(an),c0[1]+q*1.25*np.sin(an),np.full(8,z+h)],1) for q,h in rows]+[[[c0[0],c0[1],z-.24]]]); n8=np.arange(8); nx=(n8+1)%8
        SP.append(P_); SF.append(np.vstack([np.vstack([np.stack([n8+8*i,nx+8*i,n8+8*i+8],1),np.stack([nx+8*i,nx+8*i+8,n8+8*i+8],1)]) for i in (0,1)]+[np.stack([n8+16,nx+16,n8*0+24],1)])+o_); o_+=25; SO.append(int(k))
    SP=np.vstack(SP); SF=np.vstack(SF)[:,::-1]
    hid=g>.45; keep=~hid[F].all(1); Vall,Fall=V,F
    scale=.0096
    for d_,m in (('R',-1),('L',1)):
        wr=J[f'wrist_{d_}'][1]; el=J[f'forearm_{d_}'][1]; dn=(wr-el)/np.linalg.norm(wr-el); dn=dn*np.array([.55,1,1.15]); dn/=np.linalg.norm(dn)
        # thumb forward, palm toward the thigh
        th=np.array([0,0,1.]); pal=np.cross(dn,th)*(1 if True else 1); pal=np.array([-m,0,0])-dn*np.dot(np.array([-m,0,0]),dn); pal/=np.linalg.norm(pal); th=np.cross(pal,dn)*1.; th*=np.sign(th[2])
        ang=math.radians(24); th2=th*math.cos(ang)-pal*math.sin(ang); pal2=pal*math.cos(ang)+th*math.sin(ang)
        R=np.stack([th2,dn,pal2],1); o=wr-dn*.004; P=(V*scale)@R.T+o
        # hand is slim compared with the forearm cuff
        FF=F if np.linalg.det(R)>0 else F[:,::-1]
        nm=normals(P,FF); c0=P.mean(0); 
        if np.mean(np.einsum('ij,ij->i',nm,P-c0))<0: FF=FF[:,::-1]
        Wt={f'wrist_{d_}':np.zeros(len(V))}; acc=[]
        for k,c,r in fing:
            c=np.array(c); par=f'wrist_{d_}'
            for i in range(3):
                n=f'finger_{d_}_{k}_{i+1}'; add_world(n,par,(c[i]*scale)@R.T+o); par=n; Wt[n]=np.zeros(len(V))
        ds=[];nm_=[]
        ds.append(np.linalg.norm(np.maximum(np.abs(V-np.array([0,3.6,0]))-np.array([2.7,3.9,1.1]),0),axis=1)); nm_.append(f'wrist_{d_}')
        for k,c,r in fing:
            for i in range(3): ds.append(np.maximum(seg_d(V,np.array(c[i]),np.array(c[i+1]))[0]-r[i],0)+(.0 if i else .15)); nm_.append(f'finger_{d_}_{k}_{i+1}')
        w=np.exp(-(np.stack(ds,1)/.42)**2)+1e-9; w/=w.sum(1,keepdims=True); Wt=dict(zip(nm_,w.T)); Wt=laplace(Wt,F,len(V),2)
        nh=normals(P,FF); Fk=FF[keep]; u=np.unique(Fk); re=np.full(len(P),-1); re[u]=np.arange(len(u)); mesh(f'hand_{d_}',P[u],re[Fk],HANDMAT,None,{k:v[u] for k,v in Wt.items()},col=np.clip(col[u],0,1),N=nh[u])
        flip=np.linalg.det(R)<0; ori=lambda A,Q_:A[:,::-1] if (np.einsum('ij,ij->i',np.cross(Q_[A[:,1]]-Q_[A[:,0]],Q_[A[:,2]]-Q_[A[:,0]]),Q_[A].mean(1)-Q_.mean(0)).sum()<0) else A
        PG=(GP*scale)@R.T+o; WG={k:blend(v[:,None])[gsrc,0] for k,v in Wt.items()}; mesh(f'glove_{d_}',PG,ori(GF,PG),GLOVEMAT(),GU,WG,col=np.clip(GC,0,1))
        PS=(SP*scale)@R.T+o; WS={k:np.zeros(len(PS)) for k in Wt}; WS[f'wrist_{d_}'][:]=1; mesh(f'studs_{d_}',PS,np.vstack([ori(SF[i*40:(i+1)*40],PS) for i in range(4)]),STUDMAT(),None,WS,col=np.repeat(np.array([[.42,.27,.10]]),len(PS),0))

# ================================================================== HEAD
LIP=[(955,1758),(1000,1760),(1040,1760),(1085,1760),(1115,1765),(1146,1771),(1177,1767),(1215,1760),(1260,1759),(1310,1761),(1354,1762)]
def liney(x): p=np.array(LIP,float); return np.interp(x,p[:,0],p[:,1])
MC,MW,MY=1152.,200.,1762.
UPL=[(1298,1258),(1330,1224),(1366,1186),(1405,1163),(1450,1156),(1495,1168),(1535,1191),(1580,1214)]
LOL=[(1580,1214),(1562,1250),(1530,1275),(1490,1289),(1440,1293),(1390,1286),(1345,1269),(1298,1258)]
UPR=[(737,1213),(768,1190),(800,1172),(850,1158),(900,1160),(938,1182),(975,1213),(1018,1260)]
LOR=[(1018,1260),(985,1266),(950,1273),(910,1287),(868,1292),(820,1286),(775,1262),(737,1213)]
def lid(side):
    a,b=(UPL,LOL) if side=='L' else (UPR,LOR); return spline(a,1,False),spline(b,1,False)
LID={s:lid(s) for s in 'LR'}
def ly(side,k,x): c=LID[side][k]; o=np.argsort(c[:,0]); return np.interp(x,c[o,0],c[o,1])

def facez(x,y):
    u=np.abs(x-AX)/605.; base=640*np.power(np.maximum(1-np.power(u,2.35),0),.56)
    v=1-.20*smooth(900,430,y)**1.4-.10*smooth(1500,2080,y); z=base*v
    dx=x-AX; g=lambda cx,cy,sx,sy:np.exp(-((x-cx)/sx)**2-((y-cy)/sy)**2)
    # nose: ridge growing to the tip, then tucking under
    t=np.clip((y-1130)/(1545-1130),0,1.); ridge=np.where(y<=1545,18+150*t**1.35,168*np.clip(1-(y-1545)/88,0,1)**.7); ridge*=smooth(1040,1190,y); wd=48+62*t**2
    z=z+ridge*np.exp(-np.abs(dx/wd)**2.4); z+=34*(g(AX-88,1560,42,46)+g(AX+88,1560,42,46))
    z+=26*np.exp(-((y-1035)/70)**2)*np.exp(-((np.abs(dx)-250)/210)**2)       # brow ridge
    z-=60*(g(EYE['R'],1215,175,95)+g(EYE['L'],1215,175,95))                    # sockets
    z+=22*(g(AX-330,1430,150,130)+g(AX+330,1430,150,130))                      # cheekbones
    z+=36*g(AX,1735,150,42)+34*g(AX,1800,125,44)-12*np.exp(-((y-liney(x))/9)**2)*(np.abs(dx)<MW); z-=20*g(AX,1880,170,34); z+=42*g(AX,1975,130,75)
    return z

def eye_fields(side,x,y):
    """signed blend for lids: weight above/below the opening and where each vertex lands when closed"""
    cx=EYE[side]; xl,xr=(1298,1580) if side=='L' else (737,1018); xc=np.clip(x,xl,xr); yu,yl=ly(side,0,xc),ly(side,1,xc)
    out=np.maximum(np.maximum(xl-x,x-xr),0); side_f=np.exp(-(out/34.)**2)
    return yu,yl,side_f

def build_head():
    contour=spline(np.array([p for p in SKINP if not (p[0]>1660 and 1112<p[1]<1560)]),26*Q); fine=12*Q
    holes={s:np.vstack([resample(LID[s][0],fine,False)[:-1],resample(LID[s][1],fine,False)[:-1]]) for s in 'LR'}
    lipl=resample(np.array(LIP,float),13*Q,False)
    # upper/lower lip outlines keep the colour edge crisp while deforming
    ul=np.array([(975,1757),(1030,1723),(1096,1698),(1146,1709),(1196,1698),(1269,1723),(1335,1757)],float); ll=np.array([(1005,1777),(1054,1811),(1115,1833),(1161,1837),(1215,1831),(1269,1804),(1323,1769)],float)
    fixed=[contour,holes['L'],holes['R'],lipl,resample(ul,20*Q,False),resample(ll,20*Q,False)]
    B=np.vstack(fixed)
    big=hexgrid(560,1900,470,2070,50*Q); sm=np.vstack([hexgrid(700,1060,1050,1400,18*Q),hexgrid(1240,1640,1050,1400,18*Q),hexgrid(900,1400,1500,1980,25*Q)])
    lo=np.array([[700,1050],[1240,1050],[900,1500]]); hi=np.array([[1060,1400],[1640,1400],[1400,1980]])
    big=big[~np.any([(big>l).all(1)&(big<h).all(1) for l,h in zip(lo,hi)],0)]; g=np.vstack([big,sm]); g=g[inside(contour,g)&~inside(holes['L'],g)&~inside(holes['R'],g)]
    kd=cKDTree(B); g=g[kd.query(g)[0]>np.where(((g[:,1]>1050)&(g[:,1]<1400))|(g[:,1]>1500),10*Q,24*Q)]
    P2=np.vstack([B,g]); _,ui=np.unique(np.round(P2,1),axis=0,return_index=True); P2=P2[np.sort(ui)]
    T=Delaunay(P2).simplices; c=P2[T].mean(1); T=T[inside(contour,c)&~inside(holes['L'],c)&~inside(holes['R'],c)]
    a=P2[T]; ar=np.abs(np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0])); T=T[ar>4]; a=P2[T]; cr=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]); T[cr>0]=T[cr>0][:,::-1]
    # split along the lip line
    d,_=cKDTree(lipl).query(P2); on=np.where((d<.6)&(P2[:,0]>lipl[0,0]+2)&(P2[:,0]<lipl[-1,0]-2))[0]; c=P2[T].mean(1); below=(c[:,1]>liney(c[:,0]))
    remap=np.arange(len(P2)); remap[on]=len(P2)+np.arange(len(on)); isl=np.r_[P2[:,1]>liney(P2[:,0]),np.ones(len(on),bool)]; isl[on]=False; P2=np.vstack([P2,P2[on]]); T[below]=remap[T[below]]
    corner=(np.hypot(P2[:,0]-lipl[0,0],P2[:,1]-lipl[0,1])<1)|(np.hypot(P2[:,0]-lipl[-1,0],P2[:,1]-lipl[-1,1])<1); isl[corner]=False
    x,y=P2.T.copy(); z=facez(x,y)
    # wrap lids on the eyeballs
    for s_ in 'LR':
        cx=EYE[s_]; ez=facez(np.array([cx]),np.array([EYEY]))[0]-ER+46; EZ[s_]=ez; r=np.hypot((x-cx)/1.0,(y-EYEY)/.78); rr=np.minimum(np.hypot(x-cx,y-EYEY),ER*.93); sz=ez+np.sqrt(ER**2-rr**2)+17
        w=smooth(235,140,r); z=z*(1-w)+np.maximum(sz,z*0+sz)*w
    ear=smooth(1705,1745,x)*(y<1560); z=np.where(ear>0,z*(1-ear)+ear*(60+40*np.exp(-((x-1800)/50)**2)),z)
    n=len(x)
    # ---- blendshapes in head pixels: dx,dy(down+),dz
    M={}; Z0=np.zeros(n)
    def add(k,dx=0,dy=0,dz=0): M[k]=np.stack([Z0+dx,Z0+dy,Z0+dz],1)
    G=lambda cx,cy,sx,sy:np.exp(-((x-cx)/sx)**2-((y-cy)/sy)**2)
    L_=smooth(AX-45,AX+45,x); sidew={'L':L_,'R':1-L_}; sg={'L':1,'R':-1}
    lowf=isl*1.; dl=np.where(isl,y-liney(x),0); du=np.where(~isl,liney(x)-y,0)
    prof=np.clip(1-np.abs((x-MC)/MW)**2.3,0,1)
    jawreg=smooth(1640,1800,y)*smooth(620,300,np.abs(x-MC))*lowf
    lipD=np.where(isl,prof*np.exp(-(dl/110.)**2),0); rigid=smooth(20,170,dl)*smooth(560,250,np.abs(x-MC))*lowf; cheekpull=(~isl)*smooth(1560,1790,y)*smooth(470,240,np.abs(x-MC))*smooth(130,215,np.abs(x-MC)); lowside=lowf*smooth(150,230,np.abs(x-MC))*smooth(470,230,np.abs(x-MC))
    jd=np.maximum(lipD*195,rigid*118*np.maximum(.75,prof)); jd=np.maximum(jd,lowside*62*smooth(1740,1840,y)); jd=np.where(isl,jd,cheekpull*24)
    cn=np.exp(-((np.abs(x-MC)-MW)/46)**2-((y-MY)/60)**2)
    add('jawOpen',dx=-np.sign(x-MC)*cn*16,dy=jd+cn*22-(~isl)*prof*np.exp(-(du/70)**2)*16,dz=-jd*.22)
    add('jawForward',dz=70*np.maximum(jawreg,lipD),dy=0); add('jawLeft',dx=70*np.maximum(jawreg*.9,lipD)); add('jawRight',dx=-70*np.maximum(jawreg*.9,lipD))
    lipr=np.exp(-((x-MC)/(MW*1.25))**4-((y-MY-10)/95)**2); up=(~isl)*np.exp(-(du/85)**2)*prof**.6; lw=lowf*np.exp(-(dl/85)**2)*prof**.6
    add('mouthClose',dy=-lw*150-rigid*20+up*8); add('mouthFunnel',dx=-(x-MC)*.40*lipr,dy=-up*34+lw*40,dz=80*lipr); add('mouthPucker',dx=-(x-MC)*.52*lipr,dy=-up*4+lw*4,dz=105*lipr*np.exp(-((x-MC)/140)**2))
    add('mouthLeft',dx=70*lipr); add('mouthRight',dx=-70*lipr)
    for s_ in 'LR':
        m=sg[s_]; cxm=MC+m*MW; sd=sidew[s_]; cor=np.exp(-((x-cxm)/115)**2-((y-MY)/95)**2); wide=np.exp(-((x-cxm)/200)**2-((y-MY+40)/170)**2)
        add(f'mouthSmile{s_}',dx=m*(58*cor+10*wide),dy=-(66*cor+14*wide),dz=-16*cor+16*G(MC+m*300,1500,120,120)); add(f'mouthFrown{s_}',dx=m*8*cor,dy=58*cor,dz=0)
        add(f'mouthDimple{s_}',dx=m*42*cor,dy=-6*cor,dz=-26*cor); add(f'mouthStretch{s_}',dx=m*66*cor,dy=22*cor,dz=-14*cor)
        add(f'mouthPress{s_}',dy=sd*(up*12-lw*14),dz=-sd*(up+lw)*12); add(f'mouthLowerDown{s_}',dy=sd*lw*62*np.exp(-((x-MC-m*70)/150)**2)); add(f'mouthUpperUp{s_}',dy=-sd*up*52*np.exp(-((x-MC-m*70)/150)**2),dz=sd*up*6)
        add(f'cheekSquint{s_}',dy=-30*G(MC+m*320,1410,170,90),dz=30*G(MC+m*320,1420,150,100)); add(f'noseSneer{s_}',dy=-26*G(MC+m*85,1540,70,90)-sd*up*14,dx=m*5*G(MC+m*85,1540,70,70),dz=8*G(MC+m*70,1420,60,80))
        # brows
        bx=EYE[s_]; rb=np.exp(-((y-1025)/105)**2); inn=np.exp(-((x-(AX+m*115))/115)**2); out=np.exp(-((x-(AX+m*420))/170)**2); allb=np.exp(-((x-(AX+m*280))/230)**2)
        add(f'browDown{s_}',dx=-m*20*rb*inn,dy=rb*(34*allb+16*inn),dz=6*rb*allb); add(f'browOuterUp{s_}',dy=-rb*62*out)
        # eyes
        yu,yl,sf=eye_fields(s_,x,y); H=np.maximum(yl-yu,1); above=(y<=yu+3)&(np.abs(x-bx)<330); belo=(y>=yl-3)&(np.abs(x-bx)<330)&~above; belo=belo*1.0; above=above*1.0
        target=yl-10; edge=np.exp(-(np.maximum(yu-y,0)/62.)**2)*above*sf
        rim=smooth(0,20,np.abs(yl-yu)); rm=lambda ny:(EZ[s_]+np.sqrt(np.maximum(ER**2-np.minimum(np.hypot(x-bx,ny-EYEY),ER*.93)**2,0)))
        dy=edge*(target-yu); ny=y+dy; dz=np.where(edge>.02,(rm(ny)+19-z)*np.clip(edge*1.6,0,1),0); add(f'eyeBlink{s_}',dy=dy-belo*sf*np.exp(-(np.maximum(y-yl,0)/60)**2)*8,dz=dz)
        add(f'eyeSquint{s_}',dy=-belo*sf*np.exp(-(np.maximum(y-yl,0)/80)**2)*H*.30+edge*H*.16,dz=belo*sf*8); add(f'eyeWide{s_}',dy=-edge*26+belo*sf*np.exp(-(np.maximum(y-yl,0)/50)**2)*7)
        add(f'eyeLookUp{s_}',dy=-edge*16); add(f'eyeLookDown{s_}',dy=edge*H*.34+belo*sf*np.exp(-(np.maximum(y-yl,0)/50)**2)*6,dz=edge*6); add(f'eyeLookIn{s_}',dx=-m*5*(edge)); add(f'eyeLookOut{s_}',dx=m*5*edge)
    rb=np.exp(-((y-1025)/110)**2); add('browInnerUp',dy=-rb*58*np.exp(-((np.abs(x-AX)-105)/120)**2))
    add('cheekPuff',dx=np.sign(x-AX)*22*np.exp(-((np.abs(x-AX)-340)/140)**2-((y-1660)/150)**2),dz=85*np.exp(-((np.abs(x-AX)-300)/150)**2-((y-1660)/140)**2))
    add('mouthRollLower',dy=-lw*16,dz=-lw*34); add('mouthRollUpper',dy=up*14,dz=-up*30); add('mouthShrugLower',dy=-lw*22-G(AX,1950,150,70)*14,dz=lw*14); add('mouthShrugUpper',dy=-up*20,dz=up*12); add('tongueOut',dy=lw*18)
    # ---- rim: turn the outline backwards so the head has sides
    con=cKDTree(contour).query(P2)[0]<.7; ci=np.where(con)[0]; t=[np.argmin(np.hypot(*(contour-P2[i]).T)) for i in ci]; ci=ci[np.argsort(t)]; m=len(ci)
    ring=[]; PX=[np.stack([x,y,z],1)]; FF=[T]; prev=ci; tot=n; uvx=[P2]
    jw=smooth(1560,1700,P2[ci][:,1]); xn=(P2[ci][:,0]-AX)*HS*S*100; tx=np.clip(xn*.62,-3.7,3.7); ty=139.6+2.2*(np.abs(xn)/6)**2; tz=3.45-4.2*(np.abs(xn)/6)**2; TG=np.stack([tx/100/S/HS+AX,(BY-ty/100/S-CHIN)/HS+2055.,(tz/100/S-HZ)/HS],1)
    for k,(sh,bz) in enumerate(((.98,-90),(.95,-230),(.88,-430))):
        cx_,cy_=AX,1250.; q=P2[ci]; nx=cx_+(q[:,0]-cx_)*sh; ny=cy_+(q[:,1]-cy_)*(sh if k==0 else sh); nz=np.minimum(z[ci]+bz,z[ci]+bz); u_=(.4,.8,1.)[k]; q3=np.stack([q[:,0],q[:,1],z[ci]],1); jp_=q3*(1-u_)+TG*u_; jp_[:,1]+=(12,6,0)[k]*(1-np.abs(xn)/8); PX.append(np.stack([nx,ny,nz],1)*(1-jw[:,None])+jp_*jw[:,None]); uvx.append(cx_+(q-np.array([cx_,cy_]))*np.array([.965,.965])+np.array([cx_,cy_])-np.array([cx_,0]) if False else np.array([cx_,cy_])+(q-np.array([cx_,cy_]))*.965)
        idx=np.arange(tot,tot+m); i0,i1=prev,np.roll(prev,-1); o0,o1=idx,np.roll(idx,-1); FF.append(np.stack([i0,o0,i1],1)); FF.append(np.stack([i1,o0,o1],1)); prev=idx; tot+=m
    A=np.vstack(PX); F=np.vstack(FF); uvp=np.vstack(uvx)
    # orient rim faces outward
    P=h3(A[:,0],A[:,1],A[:,2]); c0=h3(np.array([AX]),np.array([1250.]),np.array([0.]))[0]; fn=np.cross(P[F[:,1]]-P[F[:,0]],P[F[:,2]]-P[F[:,0]]); cen=P[F].mean(1)-c0; rimf=np.arange(len(F))>=len(T); fl=rimf&(np.einsum('ij,ij->i',fn,cen)<0); F[fl]=F[fl][:,::-1]
    mor={}
    for k,v in M.items(): d_=np.zeros((len(A),3)); d_[:n]=v; 
    for k,v in M.items():
        d_=np.zeros((len(A),3)); d_[:n]=v
        for r_ in range(3): d_[n+r_*m:n+(r_+1)*m]=v[ci]*(.8,.4,.1)[r_]
        mor[k]=np.stack([d_[:,0],-d_[:,1],d_[:,2]],1)*HS*S
    img=cv2.imread(W+'skin.png'); hh,ww=img.shape[:2]; k=np.zeros((hh,ww),'u1'); cv2.fillPoly(k,[np.round(contour).astype(int)],1); k=cv2.erode(k,np.ones((9,9),'u1')); yy_,xx_=np.mgrid[0:hh,0:ww]
    k[(xx_>1632)&(yy_>1060)&(yy_<1600)]=0; k[(xx_<668)&(yy_>1060)&(yy_<1700)]=0; k[(xx_>1600)&(yy_>930)&(yy_<=1060)]=0; bl=(img[...,0].astype(int)>img[...,2]+4); k[bl&((xx_<760)|(xx_>1560))]=0; img=np.clip(pushpull(img,k>0),0,255).astype('u1')[440:2100,560:1900]   # clean cheeks and temples: the painted ear and stray hair are separate meshes img=cv2.resize(img,(1340*1536//1660,1536),interpolation=cv2.INTER_AREA)
    uv=np.stack([(uvp[:,0]-560)/1340,(uvp[:,1]-440)/1660],1); one={'head':np.ones(len(A))}
    mesh('face',P,F,mat('face',image(img,'face',q=92),rough=.72),uv,one,mor)
    build_mouth(); build_eyes(); build_ears(); build_hair()

def build_ears():
    """lifted from the side sheet; the back edge stands slightly off the head"""
    I=cv2.imread(BD.REF+'head_side.png'); u0,v0=330,245; I=cv2.resize(I[v0:380,u0:420],None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
    pl=np.array([(350,300),(352,281),(363,264),(381,259),(396,263),(404,276),(403,300),(396,323),(385,343),(372,357),(358,361),(348,352),(349,325)],float); c=spline(pl,5*Q); g=hexgrid(345,408,255,365,6*Q); g=g[inside(c,g)]; g=g[cKDTree(c).query(g)[0]>3*Q]; p=np.vstack([c,g]); T=Delaunay(p).simplices; T=T[inside(c,p[T].mean(1))]
    k=cv2.fillPoly(np.zeros(I.shape[:2],'u1'),[np.round((c-[u0,v0])*2).astype(int)],1); tex=image(np.clip(pushpull(I,cv2.erode(k,np.ones((5,5)))>0),0,255).astype('u1'),'ear'); m_=mat('ear',tex,rough=.75,double=True); uv=(p-[u0,v0])/np.array([90,135])
    e=np.minimum(cKDTree(c).query(p)[0]/9.,1); back=np.clip((p[:,0]-348)/56,0,1); zc=(369-p[:,0])/17.6; yc=(551-p[:,1]/5.268)/3.34; lum=(I[np.clip(((p[:,1]-v0)*2).astype(int),0,269),np.clip(((p[:,0]-u0)*2).astype(int),0,179)].mean(1)/255-.55)
    for sd,m in (('R',-1),('L',1)):
        xc=6.7+1.05*np.minimum(back/.22,1)+1.0*back+.42*np.sqrt(e)+.9*lum*e; P=np.stack([m*xc,yc,zc],1)/100.; F=T.copy(); fn=np.cross(P[F[:,1]]-P[F[:,0]],P[F[:,2]]-P[F[:,0]]); F[fn[:,0]*m<0]=F[fn[:,0]*m<0][:,::-1]; mesh(f'ear_{sd}',P,F,m_,uv,{'head':np.ones(len(P))})

def build_mouth():
    """teeth + tongue lifted from the open-mouth sheet, in front of a dark cavity; the lower part follows jawOpen"""
    I=cv2.imread(W+'mouth.png'); ox,oy=900,1650     # already in head pixels
    inner=np.array([(971,1768),(996,1737),(1046,1714),(1096,1706),(1163,1714),(1236,1705),(1296,1714),(1326,1737),(1360,1768),(1346,1815),(1316,1862),(1276,1900),(1226,1930),(1166,1940),(1106,1930),(1056,1900),(1016,1857),(986,1812)],float)-[ox,oy]
    a=np.zeros(I.shape[:2],'u1'); cv2.fillPoly(a,[np.round(inner).astype(int)],255); I=np.clip(pushpull(I,cv2.erode(a,np.ones((7,7)))>0),0,255).astype('u1')
    upt=np.zeros_like(a); cv2.fillPoly(upt,[np.array([(1002,1700),(1344,1700),(1346,1722),(1328,1746),(1290,1751),(1248,1752),(1236,1762),(1098,1762),(1092,1750),(1030,1746),(1002,1722)])-[ox,oy]],255)
    al=cv2.GaussianBlur(upt,(0,0),1.5); g=I.max(2); al=np.where(g>105,al,0).astype('u1'); al=cv2.GaussianBlur(al,(0,0),1.2)
    lo=a.copy(); lo[:1786-oy]=0; lo=cv2.dilate(lo,np.ones((9,9),'u1')); lo=cv2.GaussianBlur(lo,(0,0),2)
    tex=image(np.dstack([np.vstack([I,I]),np.vstack([al,lo])]),'mouth','.png'); H,Wd=a.shape
    mt=mat('mouth',tex,rough=.4,alpha='MASK',double=True); dark=mat('mouthcavity',color=(.018,.004,.005,1),rough=1,double=True)
    def card(name,x0,x1,y0,y1,z0,curve,half,jaw,m,dy=0):
        nx,ny=13,5; u,v=np.meshgrid(np.linspace(0,1,nx),np.linspace(0,1,ny)); X=x0+(x1-x0)*u.ravel(); Y=y0+(y1-y0)*v.ravel(); zz=facez(np.full(X.shape,MC),np.full(X.shape,1700.))*0+z0-curve*((X-MC)/200)**2
        P=h3(X,Y+dy,zz); i=np.arange((ny-1)*nx).reshape(ny-1,nx)[:,:-1].ravel(); F=np.vstack([np.stack([i,i+nx,i+1],1),np.stack([i+1,i+nx,i+nx+1],1)])
        uv=np.stack([(X-ox)/Wd,((Y-oy)/H+half)/2],1); d=np.zeros((len(X),3)); d[:,1]=-jaw; d[:,2]=-jaw*.2 if name!='cavity' else 0
        if name=='cavity': d[:,1]*=v.ravel()
        jl=np.zeros((len(X),3)); jl[:,0]=60 if jaw else 0; 
        mesh(name,P,F,m,uv,{'head':np.ones(len(X))},{'jawOpen':d*HS*S,'jawLeft':jl*HS*S,'jawRight':-jl*HS*S})
    zl=facez(np.array([MC]),np.array([MY]))[0]
    card('teethUpper',985,1360,1690,1772,zl-46,70,0,0,mt); card('teethLower',955,1375,1780,1950,zl-62,70,1,186,mt,dy=-186+6); card('cavity',850,1455,1660,1800,zl-120,60,0,215,dark)

def build_eyes():
    N=512; yy,xx=np.mgrid[0:N,0:N]; u=(xx-N/2)/(N/2)*ER; v=(yy-N/2)/(N/2)*ER; r=np.hypot(u,v)
    I=np.zeros((N,N,3),'f4'); I[:]=(212,214,222); I*=(1-.30*smooth(80,190,r))[...,None]; I*=(.62+.38*smooth(-75,-12,v))[...,None]
    ir=70.; a=np.arctan2(v,u); fib=.5+.5*np.sin(a*46+3*np.sin(a*7)); t=r/ir; low=smooth(-40,60,v)
    c=np.array([98,66,44])*(1-low[...,None])+np.array([206,158,112])*low[...,None]; c=c*(.80+.26*fib[...,None]*smooth(.35,.9,t)[...,None]); c=c*(1-.72*smooth(.80,1.,t))[...,None]
    w=smooth(ir+3,ir-3,r)[...,None]; I=I*(1-w)+c*w; w=smooth(33,29,r)[...,None]; I=I*(1-w)+np.array([20,12,10])*w
    for (hx,hy,ra,rb,s) in ((-27,-26,13,11,1),(-6,-24,4,6,.9),(30,32,14,8,.75)): d=np.hypot((u-hx)/ra,(v-hy)/rb); w=smooth(1.1,.85,d)[...,None]*s; I=I*(1-w)+255*w
    tex=image(np.clip(I,0,255).astype('u1'),'eye',q=93); m=mat('eye',tex,rough=.18)
    for s_ in 'RL':
        c=h3(np.array([EYE[s_]]),np.array([EYEY]),np.array([EZ[s_]]))[0]; add_world(f'eye_{s_}','head',c); R=ER*HS*S; na,nr=40,14; th=np.linspace(0,.95,nr); ph=np.linspace(0,2*math.pi,na,endpoint=False); T_,P_=np.meshgrid(th,ph,indexing='ij'); d=np.stack([np.sin(T_)*np.cos(P_),np.sin(T_)*np.sin(P_),np.cos(T_)],-1).reshape(-1,3); P=c+d*R
        F=[]
        for i in range(nr-1):
            for k in range(na): A,B,C,D=i*na+k,i*na+(k+1)%na,(i+1)*na+k,(i+1)*na+(k+1)%na; F+=[(A,C,B),(B,C,D)]
        uv=np.stack([.5+d[:,0]*.5,.5-d[:,1]*.5],1); mesh(f'eyeball_{s_}',P,np.array(F),m,uv,{f'eye_{s_}':np.ones(len(P))},N=d)

def build_hair():
    H=cv2.imread(W+'hair.png',-1); al=H[...,3]; m=cv2.dilate((al>40).astype('u1'),np.ones((15,15),'u1')); D=np.load(W+'d_head.npy'); D=cv2.resize(D,(2304,2560))[:,:2300]
    # depth-net units -> face units, fitted on visible skin
    ys,xs=np.mgrid[620:1950:30,820:1620:30]; ys,xs=ys.ravel(),xs.ravel(); k=al[ys,xs]<10; A=np.stack([D[ys,xs],np.ones(len(ys))],1)[k]; b=facez(xs[k].astype(float),ys[k].astype(float)); (ga,gb),*_=np.linalg.lstsq(A,b,rcond=None); print('  depth fit',ga,gb)
    core=cv2.erode((al>200).astype('u1'),np.ones((19,19),'u1'))>0; Z=(D*ga+gb).astype('f4'); sm=lambda X,w:cv2.GaussianBlur(X*w,(0,0),14)/np.maximum(cv2.GaussianBlur(w,(0,0),14),1e-3)
    Zs=cv2.resize(pushpull(cv2.resize(Z,None,fx=.25,fy=.25)[...,None].repeat(3,2),cv2.resize(core.astype('u1'),None,fx=.25,fy=.25,interpolation=cv2.INTER_NEAREST)>0)[...,0],(2300,2560)); Zs=cv2.GaussianBlur(Zs,(0,0),9)
    st=46*Q; g=hexgrid(0,2300,100,2560,st); cs,_=cv2.findContours(m,cv2.RETR_CCOMP,cv2.CHAIN_APPROX_NONE); B=np.vstack([resample(c[:,0,:].astype(float),st*.8) for c in cs if len(c)>120]); dt=cv2.distanceTransform(m,cv2.DIST_L2,3)
    g=g[dt[np.clip(g[:,1].astype(int),0,2559),np.clip(g[:,0].astype(int),0,2299)]>st*.5]; P2=np.vstack([B,g]); T=Delaunay(P2).simplices; c=P2[T].mean(1).astype(int); T=T[dt[c[:,1],c[:,0]]>1]
    a=P2[T]; cr=np.cross(a[:,1]-a[:,0],a[:,2]-a[:,0]); T[cr>0]=T[cr>0][:,::-1]; x,y=P2.T; s=lambda I:ndimage.map_coordinates(I,[np.clip(y,0,2559),np.clip(x,0,2299)],order=1)
    z=s(Zs); e=s(cv2.GaussianBlur(dt,(0,0),6)); infa=(np.abs(x-AX)<600)&(y>480); fz=np.where(infa,facez(x,y),-1e3); 
    # crown rolls back; fringe stays in front of the face
    crown=np.sqrt(np.clip(1-((x-1165)/720.)**2,0,1)*np.clip(1-((np.minimum(y,1000)-1000)/860.)**2,0,1)); shell=640*crown; hairline=smooth(980,560,y)
    z=np.where(x<980,np.maximum(z*.85,shell*.9),shell*1.0); z=np.maximum(z,np.where(fz>-500,fz+34,z)); z=np.where((x>1600),np.minimum(z,shell+20),z); left=smooth(760,200,x); z=z*(1-left*.45)+left*130; z+=np.minimum(e,60)*.5
    o=np.array(z)
    for _ in range(2):
        I=np.r_[T[:,0],T[:,1],T[:,2]]; K=np.r_[T[:,1],T[:,2],T[:,0]]; acc=np.bincount(np.r_[I,K],np.r_[o[K],o[I]],len(o)); cnt=np.bincount(np.r_[I,K],minlength=len(o)); o=.5*o+.5*acc/np.maximum(cnt,1)
    q=h3(x,y,z)*100; hz=np.full(len(x),np.nan)
    for zz in np.arange(11,-7,-.25): ins=np.isnan(hz)&(BD.f_cap(np.stack([q[:,0]*.985,np.minimum(q[:,1],161.2),np.full(len(x),zz)],-1),cut=False)<0); hz[ins]=zz
    ok=~np.isnan(hz); hz[~ok]=-2.5; cz=((hz+.35)/100/S-HZ)/HS; kf=smooth(930,1090,x)*smooth(-60,60,1700-y); o=o*(1-kf)+cz*kf
    for _ in range(2): acc=np.bincount(np.r_[I,K],np.r_[o[K],o[I]],len(o)); o=.6*o+.4*acc/np.maximum(cnt,1)
    fr=smooth(1060,900,x)*smooth(640,1000,y); tz=((11.2-7.2*smooth(900,230,x)-1.6*smooth(1500,2300,y))/100/S-HZ)/HS; o=o*(1-fr)+tz*fr
    z=np.maximum(o,np.where((fz>-500)&(x>760),fz+26,o)); P=h3(x,y,z); fn=np.cross(P[T[:,1]]-P[T[:,0]],P[T[:,2]]-P[T[:,0]]); fn/=np.maximum(np.linalg.norm(fn,axis=1,keepdims=True),1e-12); c=P2[T].mean(1); T=T[~(((np.abs(fn[:,2])<.52)&(c[:,0]>1250))|((c[:,0]>1560)&(c[:,1]>640)))]
    from scipy.sparse.csgraph import connected_components
    lb=connected_components(sparse.coo_matrix((np.ones(len(T)*2),(np.r_[T[:,0],T[:,1]],np.r_[T[:,1],T[:,2]])),shape=(len(P),len(P))),False)[1]; T=T[np.bincount(lb[T[:,0]])[lb[T[:,0]]]>80]
    img=cv2.resize(H,(1380,1536),interpolation=cv2.INTER_AREA); uv=np.stack([x/2300,y/2560],1)
    # fringe bones
    pr='head'; ys_=[1150,1600,2050]
    for i,yb in enumerate(ys_): n=f'fringe_{i+1}'; add_world(n,pr,h3(np.array([720.]),np.array([float(yb)]),np.array([420.]))[0]); pr=n
    lf=smooth(980,820,x); w1=smooth(1080,1420,y)*lf; w2=smooth(1500,1780,y)*lf; w3=smooth(1950,2250,y)*lf
    Wt={'head':1-w1,'fringe_1':w1*(1-w2),'fringe_2':w1*w2*(1-w3),'fringe_3':w1*w2*w3}
    mesh('hair_front',P,T,mat('hair',image(img,'hair','.png'),rough=.8,double=True,alpha='MASK'),uv,Wt)
    # skull cap: closes the head at the sides, crown and nape
    V,F,N=BD.cap({'full':.6,'medium':.9,'low':1.3}[LOD]); ids,F,uv,A=BD.bake_cap(V,F,N,(1024,1536)); mesh('hair_back',V[ids]/100.,F,mat('hairback',image(A,'hairback'),rough=.8),uv,{'head':np.ones(len(ids))},N=N[ids])
    build_braids()

def build_braids():
    """three-strand braids on 12-bone chains, with cuffs and a loose tail"""
    nb=12; 
    for sd,m in (('R',-1),('L',1)):
        top=np.array([m*.044,1.452,-.058]); ky=np.array([1.452,1.40,1.35,1.28,1.20,1.10,.95,.75,.50]); kx=np.array([4.4,4.9,5.4,5.9,6.2,6.4,6.6,6.8,7.0]); kz=np.array([-5.8,-7.6,-9.4,-10.9,-11.6,-11.7,-11.6,-11.5,-11.4]); yb=np.linspace(1.452,.50,nb+1)[::-1]; C=np.stack([m*np.interp(yb,ky[::-1],kx[::-1])/100,yb,np.interp(yb,ky[::-1],kz[::-1])/100],1)[::-1]
        par='head'
        for i in range(nb): n=f'braid_{sd}_{i+1:02d}'; add_world(n,par,C[i]); par=n
        L=np.r_[0,np.cumsum(np.linalg.norm(np.diff(C,axis=0),axis=1))]; tot=L[-1]; at=lambda s:np.stack([np.interp(s,L,C[:,i]) for i in range(3)],-1)
        ns=int(150/Q); s=np.linspace(0,tot*.86,ns); per=.080; amp=.0104; Pp=[];Ff=[];Cc=[];off=0; ring=7 if Q<1.4 else 5
        base=np.array([[.004,.045,.120],[.012,.110,.250],[.020,.165,.340]])
        for k in range(3):
            ph=2*math.pi*(s/per)+k*2*math.pi/3; taper=.82+.18*np.sin(math.pi*np.clip(s/tot,0,1)); c=at(s)+np.stack([amp*np.sin(ph)*taper,0*s,amp*.62*np.sin(2*ph)*taper],1); tn=np.gradient(c,axis=0); tn/=np.linalg.norm(tn,axis=1,keepdims=True); up=np.array([0,0,1.]); a=np.cross(tn,up); a/=np.linalg.norm(a,axis=1,keepdims=True); b=np.cross(tn,a); an=np.linspace(0,2*math.pi,ring,endpoint=False)
            r=.0104*taper; P=(c[:,None]+r[:,None,None]*(np.cos(an)[None,:,None]*a[:,None]*1.0+np.sin(an)[None,:,None]*b[:,None]*.9)).reshape(-1,3); i=np.arange((ns-1)*ring).reshape(ns-1,ring); i2=np.roll(i,-1,1); F=np.vstack([np.stack([i.ravel(),i2.ravel(),i.ravel()+ring],1),np.stack([i2.ravel(),i2.ravel()+ring,i.ravel()+ring],1)])
            fz=np.sin(2*ph); sh=(.5+.5*fz)[:,None]*.8+.2; st=(.88+.24*(np.arange(ring)%2))[None,:]; co=(base[0]*(1-sh[...,None])+base[2]*sh[...,None])*st[...,None]; co=np.broadcast_to(co,(ns,ring,3)).reshape(-1,3); Pp.append(P);Ff.append(F+off);Cc.append(co);off+=len(P)
        def lathe(s0,s1,prof,colr,rg=14):
            nonlocal off
            q=np.linspace(0,1,len(prof)); c=at(s0+(s1-s0)*q); an=np.linspace(0,2*math.pi,rg,endpoint=False); P=(c[:,None]+np.array(prof)[:,None,None]*np.stack([np.cos(an),0*an,np.sin(an)],1)[None]).reshape(-1,3); n=len(prof); i=np.arange((n-1)*rg).reshape(n-1,rg); i2=np.roll(i,-1,1); F=np.vstack([np.stack([i.ravel(),i2.ravel(),i.ravel()+rg],1),np.stack([i2.ravel(),i2.ravel()+rg,i.ravel()+rg],1)]); cc=np.array(colr) if np.ndim(colr)==2 else np.repeat(np.array(colr)[None],n,0); Pp.append(P);Ff.append(F+off);Cc.append(np.repeat(cc,rg,0));off+=len(P)
        gold=(.33,.20,.065)
        for f0 in (.10,.40,.66,.84): lathe(tot*f0,tot*(f0+(.042 if f0>.2 else .014)),[.016,.0222,.0210,.0210,.0222,.016],[gold,(.42,.27,.09),gold,gold,(.42,.27,.09),gold])
        lathe(tot*.865,tot*1.02,[.015,.022,.026,.023,.016,.007,.001],[(.02,.17,.35)]*3+[(.02,.14,.30)]*2+[(.012,.09,.22)]*2,10)
        P=np.vstack(Pp);F=np.vstack(Ff);c=np.vstack(Cc); d=np.stack([np.abs((top[1]-P[:,1])-(top[1]-(C[i][1]+C[i+1][1])/2)) for i in range(nb)],1); w=np.exp(-(d/.055)**2); Wt={f'braid_{sd}_{i+1:02d}':w[:,i] for i in range(nb)}
        mesh(f'braid_{sd}',P,F,BRAIDMAT,None,Wt,col=c)

def build_clothes():
    """garments.py makes the pieces; here they get materials and follow the same joints as the body under them"""
    W=GM.dress(Q*{'full':1.45,'medium':1.25,'low':1.6}[LOD]); V,Wt,arm=BODYW; names=list(Wt); M=np.stack([Wt[k] for k in names],1); trees={}
    def boot(P):
        """A boot is stiff: sole and upper belong to the foot, only the shaft follows the shin. The sole flexes at the ball."""
        w=np.zeros((len(P),len(names))); y=P[:,1]; sh=smooth(10.5,18.5,y); to=smooth(3.6,8.4,P[:,2])*(1-smooth(7,10,y))
        for d,sel in (('R',P[:,0]<0),('L',P[:,0]>0)):
            for k,v in (('shin',sh),('ankle',(1-sh)*(1-to)),('boot_toe',(1-sh)*to)): w[sel,names.index(f'{k}_{d}')]=v[sel]
        return w
    def near(P,zone):
        out=np.zeros((len(P),len(names))); left=P[:,0]>0; low=P[:,1]<79
        for key,sel,src in (('arm+',left,arm&(V[:,0]>0)),('arm-',~left,arm&(V[:,0]<0))) if zone=='arm' else (('leg+',low&left,~arm&(V[:,0]>.3)&(V[:,1]<84)),('leg-',low&~left,~arm&(V[:,0]<-.3)&(V[:,1]<84)),('trunk',~low,~arm)):
            if not sel.any(): continue
            if key not in trees: trees[key]=(cKDTree(V[src]*[1,1.35,1]),M[src])
            t,m=trees[key]; d,i=t.query(P[sel]*[1,1.35,1],k=8); w=1/(d+.4)**2; w/=w.sum(1,keepdims=True); out[sel]=(m[i]*w[...,None]).sum(1)
        return out
    tex=lambda n,I,q=88:(lambda i:(REP.add(i),i)[1])(image(I,n,q=q)); wc,wn=GM.tx_weave(); (LC,LN),WC,WN=LEATHERTEX(),tex('weave',wc),tex('weave_n',wn,90); TR=tex('trousers',GM.stripes(1024,1024,15,3)); ST=tex('stripe',GM.stripes(256,256,4,9,False)); SA=tex('sash',GM.tx_sash()); GL=tex('glow',GM.tx_glow())
    MT={'trousers':mat('trousers',TR,rough=.88,double=True),'stripe':mat('sleeve',ST,rough=.9,double=True,nrm=WN,ns=.4),'sash':mat('sash',SA,rough=.92,double=True,nrm=WN,ns=.5),'cloth':mat('cloth',WC,rough=.9,double=True,nrm=WN,ns=.5),'leather':mat('leather_kit',LC,rough=.62,double=True,nrm=LN,ns=.55),'metal':mat('metal',rough=.36,metal=.55,double=True),'metal2':mat('wood',rough=.45),'glow':mat('energy',GL,rough=.2,emis=(.75,.85,1.),etex=GL)}
    for k,ps in W.b.items():
        P=np.vstack([p[0] for p in ps]); o=np.cumsum([0]+[len(p[0]) for p in ps]); F=np.vstack([p[1]+q for p,q in zip(ps,o)]); uv=np.vstack([p[2] for p in ps]); col=np.clip(np.vstack([p[3] for p in ps]),0,1.5); w=np.zeros((len(P),len(names))); N=np.zeros_like(P)
        for p,q in zip(ps,o):
            sl=slice(q,q+len(p[0]))
            if p[5]: w[sl,names.index(p[5])]=1
            else: w[sl]=boot(p[0]) if p[6]=='boot' else near(p[0],p[6])
            if p[4] is not None: N[sl]=p[4]
            else: _,g=np.unique(np.round(p[0]*400).astype('i8'),axis=0,return_inverse=True); N[sl]=normals(p[0],p[1],g.ravel())
        mesh({'metal2':'grip','glow':'gun_energy'}.get(k,k),P/100.,F,MT[k],uv,dict(zip(names,w.T)),col=col if k not in('trousers','sash','stripe') else np.clip(col,0,1.35),N=N)

def build_choker():
    P=[];F=[];o=0; rg=40; sec=8; an=np.linspace(0,2*math.pi,rg,endpoint=False); t=np.linspace(0,2*math.pi,sec,endpoint=False)
    for yb,tilt,roll,h_ in ((177,.26,.03,3.2),(184.5,.20,-.10,2.6),(191,.40,.04,3.0)):
        near=NECK[np.abs(BY-NECK[:,1]/S-yb)<7]/S; q0=np.stack([near[:,0],near[:,2]+3],1); q0=q0[np.hypot(*q0.T)<60]; ra=np.array([(q0@np.array([math.cos(t_),math.sin(t_)])).max() for t_ in an]); ra=np.minimum(ndimage.gaussian_filter1d(ra,1.5,mode='wrap')+.7,31.); ra=np.minimum(ra,31.)
        # support function -> convex ring hugging the neck
        dr=np.gradient(np.r_[ra[-2:],ra,ra[:2]],2*math.pi/rg)[2:-2]; cx=200+ra*np.cos(an)-dr*np.sin(an); cz=-3+ra*np.sin(an)+dr*np.cos(an); rx,rz=ra,ra; cy=yb+tilt*rz*np.sin(an)*.8+roll*rx*np.cos(an)
        nx,nz=np.cos(an),np.sin(an); q=np.stack([b3(cx+nx*(1.1*np.cos(a)),cy+h_*np.sin(a),cz+nz*(1.1*np.cos(a))) for a in t],1).reshape(-1,3); i=np.arange(rg*sec).reshape(rg,sec); a,b,c,d=i,np.roll(i,-1,0),np.roll(i,-1,1),np.roll(np.roll(i,-1,0),-1,1)
        P.append(q);F.append(np.vstack([np.stack([a.ravel(),c.ravel(),b.ravel()],1),np.stack([b.ravel(),c.ravel(),d.ravel()],1)])+o);o+=len(q)
    P=np.vstack(P);F=np.vstack(F); fn=np.cross(P[F[:,1]]-P[F[:,0]],P[F[:,2]]-P[F[:,0]]); c0=np.array([0,0,0]); rad=P[F].mean(1)*np.array([1,0,1])
    y=(BY-P[:,1]/S); w=smooth(190,172,y)*.35; mesh('choker',P,F,mat('leather',color=(.030,.022,.014,1),rough=.7,double=True),None,{'neck':1-w,'head':w})

from textures import pushpull, SKIN as SKINP
HANDMAT=mat('hands',rough=.75); BRAIDMAT=mat('braids',rough=.45)
print(LOD); build_body(); build_hands(); build_choker(); build_clothes(); build_head()
# ------------------------------------------------------------------ assemble
nodes=[]; 
for n in order:
    p,w=J[n]; o={"name":n,"translation":(w-(J[p][1] if p else 0)).tolist()}; ch=[order.index(k) for k in order if J[k][0]==n]
    if ch:o["children"]=ch
    nodes.append(o)
ibm=np.zeros((len(order),16),'f4')
for i,n in enumerate(order): m=np.eye(4); m[3,:3]=-J[n][1]; ibm[i]=m.reshape(-1)
skin={"joints":list(range(len(order))),"inverseBindMatrices":gl.acc(ibm,"MAT4",5126),"skeleton":0}
base=len(nodes)
for i,m in enumerate(MESH): nodes.append({"name":m["name"],"mesh":i,"skin":0})
gl.j.update(nodes=nodes,scenes=[{"nodes":[0]+list(range(base,len(nodes)))}],meshes=MESH,skins=[skin],materials=MAT,images=IMG,textures=[{"source":i,"sampler":int(i in REP)} for i in range(len(IMG))],samplers=[{"magFilter":9729,"minFilter":9987,"wrapS":33071,"wrapT":33071},{"magFilter":9729,"minFilter":9987,"wrapS":10497,"wrapT":10497}],accessors=gl.a,bufferViews=gl.v)
while len(gl.b)%4: gl.b.append(0)
gl.j["buffers"]=[{"byteLength":len(gl.b)}]; js=json.dumps(gl.j,separators=(',',':')).encode(); js+=b' '*(-len(js)%4)
open(OUT,'wb').write(struct.pack('<III',0x46546C67,2,28+len(js)+len(gl.b))+struct.pack('<II',len(js),0x4E4F534A)+js+struct.pack('<II',len(gl.b),0x004E4942)+bytes(gl.b))
tri=sum(gl.a[m["primitives"][0]["indices"]]["count"]//3 for m in MESH); print(f"{OUT}: {tri} triangles, {len(order)} joints, {(28+len(js)+len(gl.b))/1e6:.1f} MB")
