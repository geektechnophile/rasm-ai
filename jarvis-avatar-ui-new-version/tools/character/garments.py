"""The costume, as separate pieces worn over the body: every garment has its own surface, thickness, folds and open edges.

Units are cm in the rest pose (+x character's left, +y up, +z forward). Each piece is fitted to the clothed outline in body.py,
then pushed outwards by its own ease, so nothing is painted on the skin. Pieces are collected per material and skinned like the body."""
import numpy as np, cv2, math
import body as BD
ss=BD.ss
def unit(v): return v/np.maximum(np.linalg.norm(v,axis=-1,keepdims=True),1e-9)
def grad(f,P,e=.15): return unit(np.stack([f(P+np.eye(3)[i]*e)-f(P-np.eye(3)[i]*e) for i in range(3)],-1))
def cast(f,C,D,rmax=26.,n=70):
    """distance from an inside point to the surface along each direction"""
    r=np.linspace(.0,rmax,n); g=np.stack([f(C+D*t) for t in r],-1); k=np.argmax(g>0,-1); k=np.where((g>0).any(-1),k,n-1); lo=r[np.maximum(k-1,0)]; hi=r[k]
    for _ in range(9): m=(lo+hi)/2; o=f(C+D*m[...,None])>0; hi=np.where(o,m,hi); lo=np.where(o,lo,m)
    return (lo+hi)/2
def snap(f,P,off,it=8):
    P=np.array(P,float); off=np.asarray(off,float)*np.ones(P.shape[:-1])
    for _ in range(it): P=P-grad(f,P)*(f(P)-off)[...,None]*.8
    return P
def smooth_closed(x,k,axis=0,it=1):
    for _ in range(it): x=sum(np.roll(x,i,axis) for i in range(-k,k+1))/(2*k+1)
    return x
def hull_radius(r,th):
    """taut cloth: the convex ring around radii r(th)"""
    from scipy.spatial import ConvexHull
    out=[]
    for q in r:
        p=np.stack([q*np.sin(th),q*np.cos(th)],1); h=p[ConvexHull(p).vertices]; h=np.vstack([h,h[:1]]); a,b=h[:-1],h[1:]; d=np.stack([np.sin(th),np.cos(th)],1); e=b-a
        den=d[:,None,0]*e[None,:,1]-d[:,None,1]*e[None,:,0]; t=(a[None,:,0]*e[None,:,1]-a[None,:,1]*e[None,:,0])/np.where(abs(den)<1e-9,1e-9,den); u=(a[None,:,0]*d[:,None,1]-a[None,:,1]*d[:,None,0])/np.where(abs(den)<1e-9,1e-9,den)
        t=np.where((u>=-1e-6)&(u<=1+1e-6)&(t>0),t,0); out.append(np.maximum(t.max(1),q))
    return np.array(out)

class Wardrobe:
    def __init__(s,q): s.q=q; s.b={}; s.zone='trunk'
    def n(s,k,lo=3): return max(lo,int(round(k/s.q)))
    def add(s,m,P,F,uv=None,col=1.,N=None,fix=None):
        """fix: joint that carries the piece rigidly; otherwise it is skinned like the body"""
        P=np.asarray(P,float).reshape(-1,3); col=np.broadcast_to(np.asarray(col,float),(len(P),3)) if np.ndim(col)!=1 or len(np.atleast_1d(col))==3 else np.repeat(np.asarray(col,float)[:,None],3,1)
        uv=np.zeros((len(P),2)) if uv is None else np.asarray(uv,float).reshape(-1,2); s.b.setdefault(m,[]).append((P,np.asarray(F,int),uv,col,N,fix,s.zone))
    def grid(s,m,P,uv=None,col=1.,closed=False,out=None,fix=None,cap=False):
        """P: rows x columns x 3. out: direction the surface faces (point it looks away from, or per-vertex vectors)"""
        P=np.asarray(P,float); R,C=P.shape[:2]; col=np.asarray(col,float); col=np.broadcast_to(col if col.ndim==3 else col[...,None] if col.ndim==2 else col,(R,C,3)); uv=np.zeros((R,C,2)) if uv is None else np.asarray(uv,float)
        if closed: P=np.concatenate([P,P[:,:1]],1); col=np.concatenate([col,col[:,:1]],1); uv=uv if uv.shape[1]==C+1 else np.concatenate([uv,uv[:,:1]],1); C+=1
        i=np.arange((R-1)*C).reshape(R-1,C)[:,:-1].ravel(); F=np.vstack([np.stack([i,i+C,i+1],1),np.stack([i+1,i+C,i+C+1],1)]); V=P.reshape(-1,3)
        fn=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]]); ok=np.linalg.norm(fn,axis=1)>1e-7
        if out is not None:
            o=np.asarray(out,float); d=(V[F].mean(1)-o) if o.ndim==1 else o.reshape(-1,3)[F].mean(1) if o.shape[:2]==(R,C) else None
            if d is not None and (fn*d).sum()<0: F=F[:,::-1]
        F=F[ok]; s.add(m,V,F,uv.reshape(-1,2),col.reshape(-1,3),fix=fix)
    # ---------------------------------------------------------------- strips and small parts
    def strip(s,m,P,N,w,t=.35,uvs=8.,col=(1,1,1),closed=False,fix=None,edge=.7,v=(0,1),taper=None):
        """flat strap with thickness along a path; N points away from the body"""
        P=np.asarray(P,float); N=unit(np.asarray(N,float)); T=unit(np.roll(P,-1,0)-np.roll(P,1,0)) if closed else unit(np.gradient(P,axis=0)); B=unit(np.cross(T,N)); N=unit(np.cross(B,T)); w=np.broadcast_to(np.asarray(w,float),(len(P),))/2
        prof=[(-1,0,.55),(-1,.65,edge),(-.86,1,1),(.86,1,1),(1,.65,edge),(1,0,.55)]; Q=np.stack([P+B*(a*w)[:,None]+N*(b*t) for a,b,_ in prof],1); L=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]
        uv=np.stack(np.broadcast_arrays(L[:,None]/uvs,np.array([v[0]+(v[1]-v[0])*(a+1)/2 for a,_,_ in prof])[None]),-1); c=np.asarray(col)[None,None]*np.array([k for *_,k in prof])[None,:,None]*np.ones((len(P),1,1)); O=np.stack([N+B*a*.8 for a,_,_ in prof],1)
        if closed: Q=np.concatenate([Q,Q[:1]]); O=np.concatenate([O,O[:1]]); c=np.concatenate([c,c[:1]]); uv=np.concatenate([uv,np.stack([np.full(6,(L[-1]+np.linalg.norm(P[0]-P[-1]))/uvs),uv[0,:,1]],-1)[None]])
        s.grid(m,Q,uv,c,out=O,fix=fix)
        if not closed:
            for e,d in ((0,-T[0]),(-1,T[-1])): s.grid(m,np.stack([Q[e][:3],Q[e][5:2:-1]],0),None,c[e][:3][None]*.8,out=np.broadcast_to(d,(2,3,3)),fix=fix)
    def tube(s,m,P,r,k=8,col=(1,1,1),closed=False,fix=None,uvs=6.):
        k=max(3,min(k,s.n(k)))
        P=np.asarray(P,float); T=unit(np.roll(P,-1,0)-np.roll(P,1,0)) if closed else unit(np.gradient(P,axis=0)); r=np.broadcast_to(np.asarray(r,float),(len(P),)); a=np.linspace(0,2*np.pi,k,endpoint=False); u=np.array([.31,.9,.23]); X=unit(np.cross(T,u)); 
        for i in range(1,len(P)): x=X[i-1]-T[i]*(X[i-1]@T[i]); X[i]=x/max(np.linalg.norm(x),1e-9)
        Y=np.cross(T,X); O=X[:,None]*np.cos(a)[None,:,None]+Y[:,None]*np.sin(a)[None,:,None]; Q=P[:,None]+O*r[:,None,None]; L=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P,axis=0),axis=1))]/uvs; uv=np.stack(np.broadcast_arrays(L[:,None],np.linspace(0,1,k+1)[None]),-1)
        if closed: Q=np.concatenate([Q,Q[:1]]); O=np.concatenate([O,O[:1]]); uv=np.concatenate([uv,uv[:1]+[1,0]])
        c=np.broadcast_to(np.asarray(col,float),(len(Q),k,3)) if np.ndim(col)==1 else np.repeat(np.asarray(col,float)[:,None],k,1); s.grid(m,Q,uv,c,closed=True,out=np.concatenate([O,O[:,:1]],1),fix=fix)
    def lathe(s,m,o,ax,prof,k=20,col=(1,1,1),fix=None,ell=None,uv=False):
        """profile of (distance along the axis, radius[, shade])"""
        ax=unit(np.asarray(ax,float)); x=unit(np.cross(ax,ell if ell is not None else ([0,0,1] if abs(ax[2])<.8 else [0,1,0]))); y=np.cross(ax,x); k=s.n(k*.85,6); a=np.linspace(0,2*np.pi,k,endpoint=False); O=x*np.cos(a)[:,None]+y*np.sin(a)[:,None]; p=np.array([q[:2] for q in prof],float); sh=np.array([q[2] if len(q)>2 else 1 for q in prof])
        P=np.asarray(o,float)+p[:,None,None,0]*ax+p[:,None,None,1]*O[None]; c=np.asarray(col,float)[None,None]*sh[:,None,None]*np.ones((1,k,1)); U=np.stack(np.broadcast_arrays(np.linspace(0,1,k+1)[None],np.linspace(0,1,len(p))[:,None]),-1)
        i=np.arange((len(p)-1)*(k+1)).reshape(-1,k+1)[:,:-1].ravel(); K=k+1; P=np.concatenate([P,P[:,:1]],1); c=np.concatenate([c,c[:,:1]],1); F=np.vstack([np.stack([i,i+K,i+1],1),np.stack([i+1,i+K,i+K+1],1)]); V=P.reshape(-1,3); fn=np.cross(V[F[:,1]]-V[F[:,0]],V[F[:,2]]-V[F[:,0]]); vol=(fn*(V[F].mean(1)-V.mean(0))).sum(); F=F if vol>0 else F[:,::-1]; F=F[np.linalg.norm(fn,axis=1)>1e-9]
        s.add(m,V,F,U.reshape(-1,2),c.reshape(-1,3),fix=fix)
    def torus(s,m,c,n,R,r,col=(1,1,1),fix=None,k=20,squash=1.,up=None):
        n=unit(np.asarray(n,float)); x=unit(np.cross(n,up if up is not None else [0,1,.01])); y=np.cross(n,x); a=np.linspace(0,2*np.pi,s.n(k,8),endpoint=False); s.tube(m,np.asarray(c,float)+R*(x*np.cos(a)[:,None]+y*np.sin(a)[:,None]*squash),r,(3 if s.q>1.3 else 4) if R<.6 else max(4,s.n(6)),col,True,fix)
    def box(s,m,c,ax,size,col=(1,1,1),fix=None,bev=.12):
        """ax: 3 orthonormal axes, size: full extents; bevelled so edges catch light"""
        ax=np.asarray(ax,float); h=np.asarray(size,float)/2; b=min(bev,h.min()*.6); P=[];F=[]
        for i in range(3):
            j,k=(i+1)%3,(i+2)%3
            for sg in (1,-1):
                o=len(P)*0+sum(len(x) for x in P); q=np.array([[sg*h[i],a*(h[j]-b),d*(h[k]-b)] for a,d in ((-1,-1),(1,-1),(1,1),(-1,1))]); v=np.zeros((4,3)); v[:,i],v[:,j],v[:,k]=q[:,0],q[:,1],q[:,2]; P.append(v); F+= [[o,o+1,o+2],[o,o+2,o+3]] if sg>0 else [[o,o+2,o+1],[o,o+3,o+2]]
        P=np.vstack(P)
        from scipy.spatial import ConvexHull
        H=ConvexHull(P); T=[]; ctr=P.mean(0)
        for t in H.simplices: a_,b_,c_=P[t]; T.append(t if np.cross(b_-a_,c_-a_)@((a_+b_+c_)/3-ctr)>0 else t[::-1])
        V=P[np.array(T)].reshape(-1,3)@ax; fn=unit(np.cross(V[1::3]-V[::3],V[2::3]-V[::3])); flip=(fn*V[::3]).sum(1)<0; Fi=np.arange(len(V)).reshape(-1,3); Fi[flip]=Fi[flip][:,::-1]; fn[flip]*=-1; s.add(m,np.asarray(c,float)+V,Fi,None,col,np.repeat(fn,3,0),fix)
    def cone(s,m,c,n,h,r,col=(1,1,1),fix=None): s.lathe(m,c,n,[(0,r*1.25,.7),(h*.12,r*1.2,.9),(h*.15,r,1),(h*.6,r*.52,1),(h,.03,1.2)],8,col,fix)

LEATHER=np.array([.030,.025,.016]); STRAP=np.array([.040,.031,.020]); BROWN=np.array([.115,.050,.026]); BRASS=np.array([.42,.265,.095]); STEEL=np.array([.21,.215,.225]); BOOT=np.array([.040,.028,.034]); PURPLE=np.array([.125,.034,.110]); LACE=np.array([.20,.030,.125]); CREAM=np.array([.62,.50,.33]); OLIVE=np.array([.21,.19,.10]); WOOD=np.array([.23,.075,.028])
tcol=lambda c:np.asarray(c)
def noise(u,v,k): return sum(math.sin(k*1.7+i*2.1)*.0+np.sin(u*a+v*b+k*3.1+i*1.9)/(i+1.5) for i,(a,b) in enumerate(((2,.31),(3,-.47),(5,.63),(7,-.9))))/1.6

# ================================================================== the pieces
def trousers(W):
    f=BD.f_core; H=W.n(40); K=W.n(12); ofs=lambda y:np.interp(y,[42,45,49,54,60,70,79,88,96],[2.3,1.9,1.35,1.05,.95,.75,.55,.6,.65]); zc=lambda y:np.interp(y,[43,50,60,70,79,90,97],[-2.6,-.8,1.2,1.8,1.6,1.2,1.4])
    def fold(P,ph,y,s):
        back=.5-.5*np.cos(ph); knee=.62*np.exp(-((y-55)/6.5)**2)*np.sin(2*np.pi*(y+1.6*np.cos(ph+s)+.8*np.sin(2*ph))/4.6)*(.35+.65*back); hem=ss(53,43,y)*(.75*np.sin(6*ph+s)+.4*np.sin(11*ph+2*s))
        hip=.42*np.exp(-((y-79)/7)**2)*np.sin(2*np.pi*(y+.75*np.abs(P[...,0]))/6.2)*(.5+.5*np.cos(ph)); seat=.4*np.exp(-((y-75)/4)**2)*np.sin(2*np.pi*(y-.4*np.abs(P[...,0]))/5.)*back; long=.38*ss(84,70,y)*ss(48,56,y)*noise(ph,y*.16,s)
        return knee+hem+hip+seat+long
    for s in (1,-1):
        th=np.linspace(0,np.pi,H+1); C_=lambda y:np.stack([0*y,y,zc(y)],-1)
        yt=94.0+2.6*np.sin(th)*s+.8*np.cos(th); t=np.linspace(0,1,W.n(15))[:,None]; Y=yt*(1-t)+79.*t; D=np.stack([s*np.sin(th),0*th,np.cos(th)],-1)[None]*np.ones(Y.shape+(1,)); C=C_(Y); r=cast(f,C,D); P=C+D*r[...,None]; N=grad(f,P); d=ofs(Y)+fold(P,th[None],Y,s*1.3); top=P+N*d[...,None]
        # crotch line joins front and back, then each leg closes around it
        a,b=top[-1,-1],top[-1,0]; u=np.linspace(0,1,K+2)[1:-1]; cr=a+(b-a)*u[:,None]; cr[:,1]-=1.1*np.sin(np.pi*u); cr[:,0]=0; a[0]=b[0]=0; ring0=np.vstack([top[-1],cr])
        cx=lambda y:np.interp(y,BD.LEG[::-1,0],((BD.LEG[:,1]+BD.LEG[:,2])/2)[::-1]); ph0=np.unwrap(np.arctan2((ring0[:,0]*s-cx(79.))/1.,ring0[:,2]-zc(79.))); ph0=ph0 if ph0[H//2]>ph0[0] else -ph0; ph0=np.unwrap(ph0); n=len(ph0); even=ph0[0]+np.arange(n)*2*np.pi/n
        rng=np.random.default_rng(5+s); tooth=np.interp(np.arange(n)/n*10,np.arange(0,10.5,.5),np.r_[[v for _ in range(10) for v in (0,rng.uniform(1.6,4.6))],0]); hem=46.4-tooth
        t=np.linspace(0,1,W.n(34)); base=79-t*(79-50.); rows=[];cols=[]
        def ringat(Y,k,off,fo=1.):
            ph=ph0*(1-k)+even*k; x=cx(Y); C=np.stack([s*x,Y,zc(Y)],-1); D=np.stack([s*np.sin(ph),0*ph,np.cos(ph)],-1); r=cast(lambda P:BD.f_leg(P),C,D,14.,48); P=C+D*r[:,None]; N=unit(grad(BD.f_leg,P)*[1,.25,1]); P=P+N*(off+fo*fold(P,ph,Y,s*1.3))[:,None]; P[:,0]=s*np.maximum(P[:,0]*s,.14); return P,ph
        for y in base[1:]:
            Y=np.full(n,y); k=float(ss(79,66,y)); P,ph=ringat(Y,k,ofs(Y)); w=float(ss(79,74,y)); g=ring0.copy(); g[:,1]=y+(ring0[:,1]-79)*(1-w); P=P*w+(g*[1,1,1])*(1-w)*1. ; rows.append(P)
        lo=[]
        for t_ in np.linspace(0,1,W.n(9))[1:]: Y=50*(1-t_)+hem*t_; lo.append(ringat(Y,1.,ofs(Y))[0])
        inn=[ringat(hem+.1,1.,ofs(hem)-.42)[0]]+[ringat(np.maximum(hem,0)*(1-q)+53*q,1.,(ofs(hem)-.42)*(1-q)**2-.55*q,(1-q)*.6)[0] for q in (.5,1.)]
        leg=np.array([ring0]+rows+lo); per=np.r_[0,np.cumsum(np.linalg.norm(np.diff(np.vstack([leg[len(leg)//2],leg[len(leg)//2][:1]]),axis=0),axis=1))]; U=per/per[-1]
        vv=lambda P:(97-P[...,1])/56.; sh=1-.35*np.exp(-((leg[...,1]-hem[None])/1.2)**2); val=np.array([fold(p,(ph0*(1-.5)+even*.5),p[:,1],s*1.3) for p in leg]); sh=sh*np.clip(1+.38*val,.55,1.35)*(1-.4*np.exp(-(leg[...,0]/2.2)**2)*ss(60,78,leg[...,1]))
        ctr=leg.mean(1,keepdims=True)*[1,1,1]; uvl=np.stack([np.broadcast_to(U[None],(len(leg),n+1)),vv(np.concatenate([leg,leg[:,:1]],1))],-1); W.grid('trousers',leg,uvl,sh,closed=True,out=np.concatenate([leg-ctr,(leg-ctr)[:,:1]],1))
        sp=(.5+.5*ss(96,88,top[...,1]))*np.clip(1+.38*fold(top,th[None],top[...,1],s*1.3),.6,1.3); W.grid('trousers',top,np.stack([np.broadcast_to(U[None,:H+1],top.shape[:2]),vv(top)],-1),sp,out=top-C)
        I=np.array([leg[-1]]+inn); W.grid('trousers',I,np.stack([np.broadcast_to(U[None],(len(I),n+1)),vv(np.concatenate([I,I[:,:1]],1))],-1),np.array([.8,.5,.22,.10])[:,None]*np.ones((1,n)),closed=True,out=np.concatenate([(ctr[-1]-I),(ctr[-1]-I)[:,:1]],1))
        # side pocket welt and outer seam
        k=int(H*.42); pk=np.array([top[i,min(H,k+int(j))]+unit((top[i]-C[i])[k])*.18 for i,j in zip(np.linspace(len(top)*.35,len(top)*.85,7).astype(int),np.linspace(-H*.16,H*.12,7))]); W.tube('cloth',pk,.17,5,PURPLE*.55)

def top_edge(th):
    """upper edge of the halter over the angle around the trunk (0 = front, pi = back)"""
    a=np.abs(th); return np.interp(a,np.radians([0,10,20,30,38,46,52,58,66,76,88,104,120,135,150,162,172,180]),[129.4,129.6,130.4,132.2,134.6,134.9,131.6,128.4,124.6,120.6,117.6,115.6,115.4,116.6,118.8,121.0,122.6,123.0])
def halter(W):
    f=BD.f_torso; n=W.n(104); th=np.linspace(-np.pi,np.pi,n,endpoint=False); zc=lambda y:np.interp(y,[108,116,124,130,136],[2.0,1.4,.4,-1.2,-1.2]); R=W.n(26); t=np.linspace(0,1,R)[:,None]; Yt=top_edge(th); Y=109.2+(Yt-109.2)*t
    C=np.stack([0*Y,Y,zc(Y)],-1); D=np.stack([np.sin(th),0*th,np.cos(th)],-1)[None]*np.ones((R,1,1)); r=cast(f,C,D)
    # cloth spans the hollows: taut around the chest and straight down from the bust to the hem band
    ys=np.linspace(108.5,127,24); full=cast(f,np.stack([0*ys,ys,zc(ys)],-1)[:,None]*np.ones((1,n,1)),D[:1]*np.ones((24,1,1))); full=hull_radius(full,th); full=np.maximum(full,ndimage_max(full,ys)); from scipy.interpolate import RegularGridInterpolator as RG
    ti=np.r_[th,np.pi]; rr=RG((ys,ti),np.concatenate([full,full[:,:1]],1),bounds_error=False,fill_value=None)(np.stack([np.clip(Y,ys[0],ys[-1]),np.broadcast_to(th,Y.shape)],-1)); w=ss(128,122,Y); r=np.maximum(r,rr*w+r*(1-w)); a=np.abs(th)[None]
    wr=.16*np.exp(-((Y-114.5)/2.4)**2)*np.sin(9*th+Y*.7)+.10*np.sin(5*th+Y*.5)*w; P=C+D*(r+.42+wr)[...,None]; N=grad(f,P); lift=ss(Yt-2.2,Yt,Y)*.10; P=P+N*lift[...,None]
    sh=np.clip(1+1.1*wr,.6,1.3)*(1-.25*ss(112.5,110,Y)); uv=np.stack([np.concatenate([th,[np.pi]])[None]*2.2*np.ones((R,1)),np.concatenate([Y,Y[:,:1]],1)/8],-1); W.grid('leather',P,uv,LEATHER[None,None]*sh[...,None],closed=True,out=np.concatenate([D,D[:,:1]],1))
    I=np.stack([P[-1],P[-1]-N[-1]*.35,P[-1]-N[-1]*.45-[0,1.3,0]]); W.grid('leather',I,None,LEATHER[None,None]*np.array([.8,.5,.3])[:,None,None]*np.ones((1,n,1)),closed=True,out=-np.concatenate([np.stack([D[0]]*3),np.stack([D[0]]*3)[:,:1]],1))
    E=P[-1]+N[-1]*.05; W.tube('leather',smooth_closed(E,1),.27,6,LEATHER*.75,True); S=P[-3]*0+C[0]*0+snap(f,P[-1]-unit(np.gradient(P[:, :],axis=0)[-1])*1.0,np.linalg.norm(P[-1]-(C+D*r[...,None])[-1],axis=-1)+.08,3); W.tube('leather',smooth_closed(S,1),.07,4,LEATHER*2.2,True)
    # front panel seams, eyelets and crossed lacing
    g=lambda x,y,o=.45:snap(f,np.array([[x,y,14.]]),o,14)[0]
    ey=[(-3.2,127.0),(3.2,127.0),(-4.5,122.4),(4.6,122.4)]; q=[surf(P,D,C,x,y) for x,y in ey]
    for a_,b_ in ((1,2),(0,3)):
        n_=9; A,B=q[a_],q[b_]; L=np.array([surf(P,D,C,ey[a_][0]+(ey[b_][0]-ey[a_][0])*k,ey[a_][1]+(ey[b_][1]-ey[a_][1])*k) for k in np.linspace(0,1,n_)]); nn=np.tile([0,.15,1.],(n_,1)); L[:,2]=np.maximum(L[:,2],np.linspace(A[2],B[2],n_)); L=L+[0,0,.22+.30*(a_==0)]+np.sin(np.linspace(0,np.pi,n_))[:,None]*[0,0,.25]; W.strip('cloth',L,nn,1.75,.28,6,CREAM,edge=.6)
    for p in q: W.torus('metal',p+[0,0,.12],[0,.12,1],1.12,.30,BRASS,k=18); W.lathe('metal',p+[0,0,.02],[0,.12,1],[(0,.95,.04),(.03,.9,.03),(.04,.02,.02)],14,(1,1,1))
    # straps over the shoulders, meeting in the back
    for s in (1,-1):
        a0=np.radians(42); k=int(np.argmin(np.abs(th-s*a0))); pts=np.array([P[-1,k],[s*6.6,134.6,-1.6],[s*5.6,133.6,-5.4],[s*2.9,131.8,-8.0],[s*.4,129.6,-9.0]]); L=snap(f,spline3(pts,W.n(18)),.35); W.strip('leather',L,grad(f,L),1.9,.32,8,LEATHER*1.15)
    L=snap(f,spline3(np.array([[0,130.2,-9],[0,126.5,-9],[0,122.2,-9]]),W.n(8)),.45); W.strip('leather',L,grad(f,L),2.0,.35,8,LEATHER*1.2); c=snap(f,np.array([[0,129.6,-10.]]),.95)[0]; W.torus('metal',c,[0,.1,-1],1.05,.24,BRASS,squash=.8); c=snap(f,np.array([[0,122.9,-10.]]),.95)[0]; W.torus('metal',c,[0,.05,-1],.9,.2,BRASS,squash=.7)
    # belt around the hem
    ys=np.full(n,111.4)+.5*np.cos(th); rb=np.array([np.interp(111.4,Y[:,i],np.linalg.norm((P-C)[:,i],axis=-1)) for i in range(n)]); L=np.stack([np.sin(th)*(rb+.14),ys,zc(ys)+np.cos(th)*(rb+.14)],-1); Nn=np.stack([np.sin(th),0*th+.02,np.cos(th)],-1); W.strip('leather',L,Nn,3.5,.40,8,STRAP*1.05,True); hem=np.stack([np.sin(th)*(rb+.18),0*th+109.2,zc(ys)+np.cos(th)*(rb+.18)],-1); W.tube('leather',hem,.26,6,LEATHER*.8,True)
    k=np.argmin(np.abs(th-.28)); buckle(W,L[k]+Nn[k]*.42,Nn[k],[0,1,0],2.6,3.9,None); k=np.argmin(np.abs(th+.42)); W.box('metal',L[k]+Nn[k]*.45,frame(Nn[k],[1,1,0]),(1.5,1.5,.3),BRASS*.8); 
    for d in (-.05,.62): k=np.argmin(np.abs(th-d)); W.strip('leather',np.array([L[k]+[0,y,0]+Nn[k]*.42 for y in (-1.95,0,1.95)]),np.tile(Nn[k],(3,1)),.95,.22,8,STRAP*.9)
    for d in (2.6,-2.6): k=np.argmin(np.abs(th-d)); W.box('metal',L[k]+Nn[k]*.45,frame(Nn[k],[0,1,0]),(1.1,4.1,.25),BRASS*.6)
def ndimage_max(full,ys):
    """hang straight from the fullest point down to the hem"""
    k=np.argmax(full,0); out=full.copy()
    for i in range(full.shape[1]):
        top=full[k[i],i]; low=full[0,i]; j=np.arange(k[i]+1); out[:k[i]+1,i]=np.maximum(full[:k[i]+1,i],low+(top-low)*(j/max(k[i],1))**.62*.98)
    return out
def surf(P,D,C,x,y):
    """front point of a ring-built garment at x, y"""
    q=P.reshape(-1,3); q=q[q[:,2]>0]; d=np.hypot(q[:,0]-x,q[:,1]-y); k=np.argsort(d)[:4]; w=1/(d[k]+.05); return np.array([x,y,(q[k,2]*w).sum()/w.sum()])
def spline3(p,n):
    from scipy.interpolate import splprep,splev
    t,_=splprep(np.asarray(p,float).T,s=0,k=min(3,len(p)-1)); return np.stack(splev(np.linspace(0,1,n),t),-1)
def frame(n,up): n=unit(np.asarray(n,float)); x=unit(np.cross(np.asarray(up,float),n)); return np.stack([x,np.cross(n,x),n])
def buckle(W,c,n,up,w,h,fix,col=BRASS):
    X,Y,Z=frame(n,up); 
    for sg in (1,-1): W.box('metal',c+X*sg*w/2+Z*.1,(X,Y,Z),(.3,h,.32),col,fix); W.box('metal',c+Y*sg*h/2+Z*.1,(X,Y,Z),(w+.3,.3,.32),col,fix)
    W.box('metal',c+Z*.28+X*w*.22,(X,Y,Z),(w*.62,.22,.2),col*.85,fix)

def ring_y(f,th,Y,zc,off):
    C=np.stack([0*Y,Y,zc+0*Y],-1); D=np.stack([np.sin(th),0*th,np.cos(th)],-1); return C+D*(cast(f,C,D)+off)[...,None],D
def drape(W,m,th,yt,yb,off,flare,col,uvs,ruf,seed,R=9):
    """cloth wrapped round the hips: open at the bottom, with a turned edge"""
    f=BD.f_core; R=W.n(R,4); t=np.linspace(0,1,R)[:,None]; Y=yt*(1-t)+yb*t; T=np.broadcast_to(th,Y.shape); P,D=ring_y(f,T,Y,1.2,0.); r=np.linalg.norm(P-np.stack([0*Y,Y,0*Y+1.2],-1),axis=-1); r=np.maximum.accumulate(r-.35*np.arange(R)[:,None]*0,0) if False else r
    fo=ruf*(t**1.2)*np.sin(9*T+seed)+.4*ruf*np.sin(17*T+seed*2+3*t)+.25*ruf*np.sin(2*np.pi*(t*2.2+T*.8)); r=r+off+flare*t**1.6+fo; P=np.stack([np.sin(T)*r,Y,1.2+np.cos(T)*r],-1); sh=np.clip(1+.55*fo,.55,1.3)*(1-.3*(1-t)**4); L=np.r_[0,np.cumsum(np.linalg.norm(np.diff(P[R//2],axis=0),axis=1))]; uv=np.stack([np.broadcast_to(L/uvs,Y.shape),(yt.max()-Y)/uvs],-1)
    c=np.asarray(col)[None,None]*sh[...,None]; W.grid(m,P,uv,c,out=D); I=P-D*.38; W.grid(m,I,uv,c*.35,out=-D); W.grid(m,np.stack([P[-1],I[-1]]),np.stack([uv[-1]]*2),np.stack([c[-1]*.8]*2),out=np.broadcast_to([0,-1.,0],(2,)+P[-1].shape))
    for e in (0,-1): W.grid(m,np.stack([P[:,e],I[:,e]]),np.stack([uv[:,e]]*2),np.stack([c[:,e]*.8]*2),out=np.broadcast_to(np.cross([0,1.,0],D[0,e])*(1 if e else -1),(2,R,3)))
    return P,D
def hips(W):
    f=BD.f_core; n=W.n(52)
    # purple flap on her right with a pale bound edge, olive sash across to her left
    th=np.radians(np.linspace(-10,-172,W.n(40))); a=np.degrees(-th); yt=np.interp(a,[10,40,90,130,172],[95.4,97.6,97.8,97.2,96.4]); yb=np.interp(a,[10,24,45,62,80,110,140,158,172],[93.4,90.0,85.6,82.8,82.4,84.0,84.2,85.6,91.6]); P,D=drape(W,'cloth',th,yt,yb,1.0,1.7,PURPLE,7.,.28,1.,10); W.tube('cloth',np.vstack([P[-1]]),.24,5,CREAM*.42)
    th=np.radians(np.linspace(-16,176,W.n(48))); a=np.degrees(th); yt=np.interp(a,[-16,20,60,95,140,176],[94.0,93.6,94.6,96.0,95.2,93.8]); yb=np.interp(a,[-16,-4,14,40,70,92,110,140,165,176],[92.8,90.4,87.2,84.6,82.6,82.2,83.2,85.4,88.2,90.4]); drape(W,'sash',th,yt,yb,1.15,1.5,(1,1,1),14.,.34,2.4,10)
    # spiked belt, high on the left hip
    th=np.linspace(-np.pi,np.pi,W.n(72),endpoint=False); Y=95.0+4.9*np.sin(th)+.4*np.cos(th); of=np.interp(np.sin(th),[-1,-.2,.3,1],[2.35,2.2,1.6,1.0]); L,D=ring_y(f,th,Y,1.2,of); L=np.stack([smooth_closed(L[:,i],2) for i in range(3)],-1); N=unit(D+[0,.08,0]); W.strip('leather',L,N,4.3,.5,9,STRAP,True); B=unit(np.cross(unit(np.roll(L,-1,0)-np.roll(L,1,0)),N)); B*=np.sign(B[:,1:2])
    at=lambda d:int(np.argmin(np.abs(th-math.radians(d))))
    for d in range(48,133,12):
        for v in (-1.05,1.05): k=at(d+(4 if v>0 else 0)); W.cone('metal',L[k]+N[k]*.45+B[k]*v,N[k]+[0,.12,0],1.65,.46,STEEL*1.7)
    for d in (30,40,142,152,-60,-75,-90,-105): k=at(d); W.torus('metal',L[k]+N[k]*.5,N[k],.42,.13,BRASS*.8,k=10)
    k=at(-2); c=L[k]+N[k]*.6; X,Yv,Z=frame(N[k],B[k]); W.torus('metal',c,N[k],2.75,.38,BRASS,squash=.95,k=26,up=B[k]); W.lathe('metal',c-Z*.1,Z,[(0,2.5,.35),(.12,2.5,.35),(.13,.05,.3)],20,BRASS*.5)
    for g in (.75,-.75): W.box('metal',c+Z*.35,np.stack([X*math.cos(g)+Yv*math.sin(g),-X*math.sin(g)+Yv*math.cos(g),Z]),(5.4,1.0,.42),BRASS*1.1)
    for d in (-27,): k=at(d); buckle(W,L[k]+N[k]*.5,N[k],B[k],3.0,4.9,None,BRASS*.85)
    # brown double belt that carries the holster, lower on the left
    Y2=90.6-2.0*np.sin(th)+.3*np.cos(th); L2,D2=ring_y(f,th,Y2,1.2,np.interp(np.sin(th),[-1,-.4,.1,1],[2.75,2.5,1.9,2.35])); L2=np.stack([smooth_closed(L2[:,i],2) for i in range(3)],-1); W.strip('leather',L2,D2,2.7,.42,8,BROWN,True)
    for d in list(range(-20,60,16))+[118,134,150]: k=at(d); W.lathe('metal',L2[k]+D2[k]*.4,D2[k],[(0,.34),(.14,.3),(.2,.02)],8,BRASS)
    for d in (24,33): k=at(d); X,Yv,Z=frame(D2[k],[0,1,0]); [W.box('metal',L2[k]+Z*.55+Yv*g*.62-X*.2,np.stack([X*.7+Yv*g*.71,-X*g*.71+Yv*.7,Z]),(1.9,.5,.3),BRASS) for g in (1,-1)]
    # hanging straps with chevrons
    for s,front in ((-1,[(-6.6,91.6),(-9.2,86.6),(-12.4,79.6),(-15.9,72.6)]),(1,[(7.4,92.0),(9.6,86.6),(12.4,80.2),(15.6,73.6)])):
        fr=[[x,y,16.] for x,y in front]; bk=[[s*18.6,70.6,-1.5],[s*14.5,74.6,-9.],[s*9.,81.,-12.],[s*3.4,88.4,-12.],[s*1.0,91.6,-12.]]; p=snap(f,np.array(fr[:3]),[2.3,2.3,1.6],14); p2=snap(f,np.array([[s*17.6,72.2,4.5],[s*18.4,71.0,-1.5]]),1.6,14); b=snap(f,np.array(bk[1:]),[1.5,1.5,2.5,2.8],14); L=spline3(np.vstack([p,p2,b]),W.n(44)); L=L+grad(f,L)*np.maximum(1.0-f(L),0)[:,None]; N=grad(f,L); W.strip('leather',L,N,2.3,.36,8,STRAP*1.05,edge=1.3)
        T=unit(np.gradient(L,axis=0))
        for q in (.17,.235):
            k=int(q*len(L)); Z=N[k]; X=T[k]; Yv=np.cross(Z,X)
            for g in (1,-1): W.box('metal',L[k]+Z*.5+Yv*g*.68,np.stack([X*.62+Yv*g*.78*-1,X*g*.78+Yv*.62,Z]),(2.1,.55,.3),BRASS)
        for q in (.42,.72): k=int(q*len(L)); W.torus('metal',L[k]+N[k]*.42,N[k],.36,.11,BRASS*.8,k=8)
def arm_ring(s,Y,off,th,sl=0.):
    A=BD.ARM[::-1]; Yv=Y+sl*np.cos(th); x=np.interp(Yv,A[:,0],A[:,1]); z=np.interp(Yv,A[:,0],A[:,2]); C=np.stack([s*x,Yv,z],-1); D=np.stack([s*np.sin(th),0*th,np.cos(th)],-1); r=cast(BD.f_arm,C,D,7.,40); return C+D*(r+off)[...,None],D
def sleeve(W,m,s,ys,off,col,uvs=(6.,8.),sl=(0,0),fo=None,lip_top=True,lip_bot=True,k=44,wob=0.):
    """tube of cloth or leather round an arm, open ends rolled inwards"""
    k=W.n(k,12); th=np.linspace(0,2*np.pi,k,endpoint=False); P=[];D=[]
    for i,(y,o) in enumerate(zip(ys,off)): e=(fo(th,y) if fo else 0)+wob*np.sin(3*th+y); p,d=arm_ring(s,np.full(k,y),o+e,th,np.interp(y,[ys[-1],ys[0]],[sl[1],sl[0]])); P.append(p); D.append(d)
    P,D=np.array(P),np.array(D); sh=np.ones(P.shape[:2]); 
    if fo: sh=np.clip(1+.9*np.array([fo(th,y) for y in ys]),.55,1.35)
    U=np.stack(np.broadcast_arrays(np.linspace(0,1,k+1)[None]*uvs[0],(np.array(ys)/uvs[1])[:,None]),-1); c=np.asarray(col)[None,None]*sh[...,None]; O=np.concatenate([D,D[:,:1]],1); W.grid(m,P,U,c,closed=True,out=O)
    for e,on in ((0,lip_top),(-1,lip_bot)):
        if on: sg=-1 if e==0 else 1; o=off[e]; I=np.stack([P[e],P[e]-D[e]*.34,P[e]-D[e]*max(o-.05,.3)+[0,sg*2.2,0]]); W.grid(m,I,None,np.asarray(col)[None,None]*np.array([.85,.55,.18])[:,None,None]*np.ones((1,k,1)),closed=True,out=-np.stack([O[e]]*3))
    return P,D
def armstrap(W,s,y,w,off,sl=0.,col=STRAP,bk=0.35):
    th=np.linspace(0,2*np.pi,W.n(36,12),endpoint=False); P,D=arm_ring(s,np.full(len(th),float(y)),off,th,sl); W.strip('leather',P,D,w,.42,7,col,True); k=int(np.argmin(np.abs(th-(bk if bk>=0 else bk+2*np.pi)))); buckle(W,P[k]+D[k]*.42,D[k],[0,1,0],1.5,w+.7,None,BRASS*.8); return P,D
def arms(W):
    # right: long glove, loose and open at the top, thick wrist strap
    fo=lambda th,y:.22*np.sin(3*th+y*.5)*ss(88,99,y)+.16*np.sin(2*np.pi*(y+.8*np.cos(th))/4.3)*ss(100,92,y)
    ys=np.linspace(101.6,85.2,W.n(15)); sleeve(W,'leather',-1,ys,np.interp(ys,[85,90,96,101.6],[.45,.55,.85,1.45]),LEATHER*1.15,(3.,8.),(1.2,0),fo,lip_bot=False); sleeve(W,'leather',-1,[88.8,88.2,86.6,85.6,85.0],[.8,1.35,1.55,1.3,.7],STRAP*.9,(3.,5.),(.4,.4)); th=np.linspace(0,2*np.pi,W.n(40),endpoint=False); p,_=arm_ring(-1,np.full(len(th),101.6),1.45+.22*np.sin(3*th+50.8),th,1.2); W.tube('leather',p,.22,5,LEATHER*.8,True)
    p,d=arm_ring(-1,np.full(3,86.9),1.55,np.array([1.2,1.6,2.0])); W.box('metal',p[1],frame(d[1],[0,1,0]),(1.4,2.0,.3),BRASS*.8)
    # left: two buckled straps, dark gathered sleeve, purple striped sleeve with a folded cuff, metal wrist band
    armstrap(W,1,118.6,2.7,.35,.5); armstrap(W,1,114.6,2.5,.75,.4,bk=.55)
    g=lambda th,y:.34*np.sin(2*np.pi*(y+1.2*np.cos(th+.6))/3.6)+.16*np.sin(4*th+y)
    ys=np.linspace(115.6,101.0,W.n(22)); sleeve(W,'leather',1,ys,np.interp(ys,[101,104,112,115.6],[.8,.95,.75,.6]),np.array([.040,.036,.024]),(3.,8.),(.3,0),g,lip_bot=False); armstrap(W,1,104.6,1.7,1.15,-.6,bk=.9)
    h=lambda th,y:.20*np.sin(10*th+.4*y)+.24*np.sin(2*np.pi*(y+.7*np.cos(th))/3.1)*ss(95,90,y)
    ys=np.linspace(98.6,87.0,W.n(18)); sleeve(W,'stripe',1,ys,np.interp(ys,[87,89,92,98.6],[.45,.6,.6,.7]),(1,1,1),(2.,16.),(0,0),h,lip_top=False); c=[102.9,102.5,101.2,99.4,97.6,97.0]; sleeve(W,'stripe',1,c,[.85,1.25,1.45,1.4,1.2,.75],(1.12,1.08,1.12),(2.,16.),(.7,-.5),lambda th,y:.16*np.sin(7*th+1)+.08*np.sin(12*th))
    sleeve(W,'metal',1,[88.2,87.9,86.3,85.9],[.6,.95,.95,.55],STEEL*.6); sleeve(W,'leather',1,[86.4,85.0,84.0],[.5,.5,.35],LEATHER,lip_top=False,lip_bot=False)

# ================================================================== boots
SOLE=np.array([(15.4,0),(14.6,3.0),(12.0,4.9),(8.5,5.3),(4.5,4.7),(0.5,4.0),(-3.5,3.9),(-7,4.0),(-9.0,3.2),(-9.9,0)])   # z, half width
def bootsdf(P):
    """upper of one boot in its own frame: x across, y up, z forward"""
    foot=BD.ell(P,(0,4.3,7.0),(5.0,4.6,8.0)); toe=BD.ell(P,(0,3.6,10.0),(4.9,3.9,5.3)); vamp=BD.capsule(P,(0,5.2,6.),(0,11.5,-3.2),3.7,4.1); heel=BD.ell(P,(0,4.6,-4.4),(4.0,6.6,5.2)); shaft=BD.capsule(P*[1,1,.93],(0,9.,-3.4),(0,21.5,-3.5),4.15,4.45); d=BD.smin(BD.smin(foot,toe,1.5),BD.smin(vamp,heel,2.2),2.2); d=BD.smin(d,shaft,1.6)
    cr=.22*np.sin(2*np.pi*(P[...,1]+.55*P[...,2])/2.5)*np.exp(-((P[...,1]-10.5)/3.2)**2)*ss(-6,3,P[...,2])+.18*np.sin(2*np.pi*P[...,1]/3.1)*np.exp(-((P[...,1]-13)/3.4)**2)*ss(0,-5,P[...,2]); d=d-cr; return np.maximum(np.maximum(d,2.2-P[...,1]),P[...,1]-21.8)
def boots(W):
    from skimage import measure
    for s in (1,-1):
        c=np.array([s*11.6,0,-.2]); yaw=math.radians(6*s); R=np.array([[math.cos(yaw),0,-math.sin(yaw)],[0,1,0],[math.sin(yaw),0,math.cos(yaw)]]); G=lambda P:np.asarray(P)@R+c; Gn=lambda N:np.asarray(N)@R
        V,F,N=BD.surface(bootsdf,(-6.4,1.4,-11.2),(6.4,22.6,16.6),.92*W.q**.75); y=V[:,1]; k=V[F][:,:,1]; keep=~((N[F][:,:,1].mean(1)>.8)&(k.mean(1)>21))&~((N[F][:,:,1].mean(1)<-.8)&(k.mean(1)<2.6)); F=F[keep]; used,inv=np.unique(F,return_inverse=True); V,N=V[used],N[used]; F=inv.reshape(-1,3); y=V[:,1]
        x,z=V[:,0],V[:,2]; ao=ss(2.0,4.0,y)*.45+.55; cre=.75+.35*np.sin(2*np.pi*(y+.55*z)/2.5+1.5)*np.exp(-((y-10.5)/3.2)**2); col=BOOT[None]*(ao*np.clip(cre,.6,1.2)*(1+.5*ss(9,14,z)*ss(3.5,6,y)))[:,None]; tong=(np.abs(x)<1.9)&(z>-2)&(y>8.6); col=np.where(tong[:,None],BOOT*.62,col); col=np.where((ss(17,21.8,y)>.5)[:,None],col*.8,col)
        uv=np.stack([np.arctan2(x,z)*1.2,y/7.],1); W.add('leather',G(V),F,uv,col)
        # sole: welt, lugged edge and separate heel
        zz=np.r_[SOLE[:,0],SOLE[-2:0:-1,0]]; hw=np.r_[SOLE[:,1],-SOLE[-2:0:-1,1]]; o=np.stack([hw,zz],1); from scipy.interpolate import splprep,splev; t,_=splprep(np.vstack([o,o[:1]]).T,s=.4,per=True); m=W.n(84,28); O=np.stack(splev(np.linspace(0,1,m,endpoint=False),t),1); nn=unit(np.stack([-(np.roll(O,-1,0)-np.roll(O,1,0))[:,1],(np.roll(O,-1,0)-np.roll(O,1,0))[:,0]],1)); nn*=np.sign((nn*O).sum(1).mean()); lug=(np.arange(m)//2)%2*.42; arch=ss(-3.6,-2.6,O[:,1])*ss(3.4,1.6,O[:,1])*1.1
        lv=[(3.0,-.5,.9),(3.0,.35,1.25),(2.55,.62,1.15),(2.35,.42,.6),(2.2,.60,.95),(1.5,.62,.9),(1.35,.62-lug,.8),(.12,.55-lug,.7),(0,.1-lug*.4,.5)]; P=np.array([np.stack([O[:,0]+nn[:,0]*e,np.maximum(np.full(m,h),arch if h<1.4 else 0),O[:,1]+nn[:,1]*e],1) for h,e,_ in lv]); RUB=np.array([.055,.042,.030]); C=np.array([k for *_,k in lv])[:,None,None]*RUB[None,None]*np.ones((1,m,1)); bot=np.repeat(P[-1].mean(0)[None,None]*[1,0,1]+[[[0,.02,0]]],m,1); W.grid('leather',G(np.concatenate([P,bot])),None,np.concatenate([C,C[-1:]*.7]),closed=True,out=G(np.array([0,1.6,3.])))
        st=np.stack([O[:,0]-nn[:,0]*.05,np.full(m,3.22),O[:,1]-nn[:,1]*.05],1); W.tube('cloth',G(st),.13,4,CREAM*.30,True)
        # metal toe cap, worn, with a raised rim
        a=np.linspace(-1.22,1.22,W.n(26,9)); e=np.linspace(0,1,W.n(10,4)); A,E_=np.meshgrid(a,e); EL=E_*(.98-.22*np.abs(A)**1.5+.07*np.sin(5*A+s)); D=np.stack([np.sin(A)*np.cos(EL),np.sin(EL)+0*A,np.cos(A)*np.cos(EL)],-1); C0=np.array([0,3.05,8.8]); r=cast(bootsdf,np.broadcast_to(C0,D.shape),D,12,46); lim=1+.0*A; P=C0+D*(r+.32)[...,None]; edge=P[-1]; dent=1+.14*np.sin(A*7+E_*5+s)*np.sin(E_*9+A*3)+.07*np.sin(A*17+E_*13); W.grid('metal',G(P),None,(STEEL*.62)[None,None]*np.clip(dent*(.5+.75*E_),.3,1.5)[...,None],out=Gn(D)); W.tube('metal',G(np.vstack([P[:,0][::1],edge[1:-1],P[::-1,-1]])),.24,5,BRASS*.75 if s<0 else STEEL*.8)
        for q in (-.95,-.3,.35,1.0): d=unit(np.array([math.sin(q)*.93,.36,math.cos(q)*.93])); p=C0+d*(cast(bootsdf,C0[None],d[None],12,46)[0]+.34); W.lathe('metal',G(p),Gn(d),[(0,.36),(.14,.32),(.2,.02)],7,BRASS*.8)
        # heel counter, side seam
        a=np.linspace(-1.15,1.15,W.n(18,7)); e=np.linspace(0,1,W.n(8,3)); A,E_=np.meshgrid(a,e); C0=np.stack([0*A,3.0+E_*(6.2-1.5*np.abs(A)),0*A-3.6],-1); D=np.stack([np.sin(A),0*A,-np.cos(A)],-1); P=C0+D*(cast(bootsdf,C0,D,9,40)+.22)[...,None]; W.grid('leather',G(P),np.stack([A,E_],-1),(BOOT*1.35)[None,None]*np.ones(A.shape+(1,)),out=Gn(D)); W.tube('cloth',G(P[-1]),.1,4,CREAM*.32)
        for g in (.78,-.78): X=np.array([math.cos(g),math.sin(g),0.]); p=P[len(e)//2,len(a)//2]+[0,0,-.18]; W.box('cloth',G(p),np.stack([Gn(X),Gn(np.array([-X[1],X[0],0])),Gn([0,0,-1.])]),(2.7,.55,.16),CREAM*.45)
        # eyelets and laces up the front
        front=lambda x,y:np.array([x,y,-3.4+cast(lambda P:bootsdf(P)-.0,np.array([[x,y,-3.4]]),np.array([[0,0,1.]]),16,60)[0]]); ys=np.linspace(9.4,20.2,7); ex=np.linspace(2.05,2.45,7); el=[[front(g*x,y) for x,y in zip(ex,ys)] for g in (1,-1)]; NF=np.array([0,.45,.9])
        for g,L in zip((1,-1),el): st=np.array([p+NF*.10+[g*.25,0,0] for p in L]); W.strip('leather',G(spline3(st+[0,0,-.1],W.n(12))),Gn(np.tile(NF,(W.n(12),1))),1.35,.22,7,BOOT*1.25); [W.torus('metal',G(p+NF*.36+[g*.25,0,0]),Gn(NF),.32,.12,BRASS*.9,k=8) for p in L]
        for i in range(6):
            for g in (0,1): A_=el[g][i]+NF*.42; B_=el[1-g][i+1]+NF*.42; M=(A_+B_)/2+NF*(.45+.16*g); W.tube('cloth',G(spline3(np.array([A_,A_*.75+B_*.25+NF*.3,M,A_*.25+B_*.75+NF*.3,B_]),W.n(9,5))),.24,5,LACE)
        W.tube('cloth',G(spline3(np.array([el[0][0]+NF*.42,(el[0][0]+el[1][0])/2+NF*.6,el[1][0]+NF*.42]),5)),.24,5,LACE); kn=(el[0][6]+el[1][6])/2+NF*.8; W.lathe('cloth',G(kn-NF*.35),Gn(NF),[(0,.5),(.35,.62),(.7,.3),(.75,.02)],8,LACE)
        for g in (1,-1): W.tube('cloth',G(spline3(np.array([kn,kn+[g*1.7,.9,.7],kn+[g*2.7,-.3,.9],kn+[g*1.5,-1.1,.9],kn+[0,-.1,.3]]),W.n(14,7))),.2,5,LACE); W.tube('cloth',G(spline3(np.array([kn,kn+[g*.9,-1.4,.8],kn+[g*1.5,-3.3,.3]]),W.n(7,4))),.19,5,LACE)
        # tongue standing up behind the laces
        T_=np.array([front(0,18.)+[0,0,-.1],front(0,20.8)+[0,.2,.1],[0,23.6,1.7],[0,25.2,2.5]]); T_=spline3(T_,W.n(8,5)); W.strip('leather',G(T_),Gn(np.tile([0,.2,1.],(len(T_),1))),np.linspace(3.8,4.8,len(T_)),.4,7,BOOT*.9)
        # wide folded cuff: rises from the shaft, rolls over and hangs open at the front
        n=W.n(60,20); a=np.linspace(math.radians(30),math.radians(330),n); ce=np.array([0,0,-3.5]); w=np.abs(np.linspace(-1,1,n)); corner=w**5
        prof=[(20.2,4.6,.25),(22.6,4.9,.4),(24.9,5.5,.7),(25.9,6.15,1.1),(25.7,6.75,1.3),(24.0,7.35,1.1),(20.8,8.2,1.0),(17.4,9.2,.95)]; P=[]
        for i,(h,r,k) in enumerate(prof): dr=max(0,(i-3)/4); wv=dr*(.42*np.sin(5*a+s)+.22*np.sin(9*a+2)); hh=h+dr*(-corner*3.8+.7*np.sin(4*a+s))-(.9*(1-w)*(1 if 1<i<5 else 0)); rr=r+wv+corner*dr*1.1; P.append(np.stack([np.sin(a)*rr*(1.06 if s>0 else 1.06),hh,ce[2]+np.cos(a)*rr*.98],1))
        P=np.array(P); OL=np.array([.040,.043,.034]); C=np.array([k for *_,k in prof])[:,None,None]*OL[None,None]*np.clip(1+.5*np.sin(5*a+s),.7,1.25)[None,:,None]; ctr=np.stack([np.zeros((len(prof),n)),P[...,1],np.full((len(prof),n),ce[2])],-1); O=P-ctr; O[:3]*=-1; O[3]=[0,1,0]; uv=np.stack(np.broadcast_arrays(a[None]*1.6,np.linspace(0,1.4,len(prof))[:,None]),-1); W.grid('leather',G(P),uv,C,out=Gn(O)); 
        I=P[3:].copy(); I[1:]-=unit(P[4:]-ctr[4:])*.42; W.grid('leather',G(I[1:]),uv[4:],C[4:]*.4,out=-Gn(O[4:])); rim=np.vstack([P[3:,0],P[-1,1:-1],P[:2:-1,-1]]); W.tube('leather',G(rim),.24,5,OL*.75)
        for e in (0,-1): p=P[-1,e]+[0,-.1,0]; W.lathe('metal',G(p),Gn([0,-1.,0]),[(0,.22),(.1,.34),(.7,.34),(.8,.2)],7,STEEL*.9); W.lathe('cloth',G(p+[0,-.75,0]),Gn([0,-1.,0]),[(0,.2),(.5,.3),(1.6,.42),(1.7,.05)],7,CREAM*.4)

# ================================================================== the gun
def gun(W):
    """energy pistol in an open thigh holster, muzzle down, grip up and back"""
    fx='thigh_L'; o=np.array([18.9,80.2,1.2]); X=unit(np.array([.10,-1,.10])); out=np.array([.62,0,-.78]); Gd=unit(out-X*(out@X)); U=-Gd; Z=np.cross(X,U)     # X barrel, U sights, Z side
    p=lambda x,u,z=0.:o+X*x+U*u+Z*z; ax=np.stack([X,U,Z]); B=lambda m,x,u,z,sz,c,rot=0.,bev=.12:W.box(m,p(x,u,z),(np.stack([X*math.cos(rot)+U*math.sin(rot),-X*math.sin(rot)+U*math.cos(rot),Z])),sz,c,fx,bev); L=lambda m,x,u,z,prof,c,k=18:W.lathe(m,p(x,u,z),X,prof,k,c,fx)
    DK=np.array([.075,.078,.088]); BR=BRASS*1.05
    # barrel, rings, muzzle with a dark bore
    L('metal',7.0,.55,0,[(0,1.5,.8),(.0,1.3,1),(11.6,1.12,1)],DK); L('metal',7.4,.55,0,[(0,1.2),(.05,1.95),(.9,1.95),(1.0,1.4)],BR); L('metal',12.0,.55,0,[(0,1.2),(.05,1.66),(.7,1.66),(.75,1.2)],BR); L('metal',16.4,.55,0,[(0,1.1),(.1,1.5),(2.6,1.5),(2.75,1.38),(2.75,.86,.5),(1.0,.8,.05),(.95,.02,.02)],DK*1.5,20); L('metal',16.6,.55,0,[(0,1.2),(.05,1.68),(.5,1.68),(.55,1.2)],BR); L('metal',18.3,.55,0,[(0,1.2),(.05,1.62),(.4,1.62),(.45,1.2)],BR)
    L('metal',7.4,-1.35,0,[(0,.1),(.02,.62),(7.8,.62),(8.2,.35),(8.2,.02)],DK*1.3,12); B('metal',15.4,2.15,0,(1.5,.9,.34),DK*1.6); B('metal',9.6,-.55,0,(.6,2.2,1.0),BR*.8)
    # glowing chamber in a brass cage
    L('glow',2.8,.3,0,[(0,1.45),(4.0,1.45)],(1,1,1),20); B('metal',4.4,2.25,0,(13.6,.95,1.5),DK*1.25,0,.25); [B('metal',2.6+i*1.5,2.8,0,(.6,.35,1.1),DK*1.8) for i in range(6)]; B('metal',4.6,-1.45,0,(5.6,.8,1.5),DK*1.25,0,.2)
    for x,w,r in ((2.1,.8,1.95),(6.6,.8,1.95)): L('metal',x,.55,0,[(0,1.4),(.06,r),(w-.06,r),(w,1.4)],BR)
    for a in np.radians([0,180]): W.tube('metal',np.array([p(x,.4+1.66*math.sin(a),1.66*math.cos(a)) for x in (2.5,4.8,7.0)]),.2,5,BR*.85,fix=fx)
    # frame, bolts, hammer, sights
    B('metal',-1.3,.35,0,(7.2,3.5,2.5),DK*1.15,0,.35); B('metal',-1.6,-1.55,0,(5.6,1.0,1.7),BR*.85,0,.25); B('metal',-2.5,2.35,0,(4.8,.6,1.5),BR*.9,0,.2)
    for sg in (1,-1):
        for x,u,r in ((-3.6,.8,.62),(.9,.7,.5),(-1.0,-.6,.32)): W.lathe('metal',p(x,u,sg*1.22),Z*sg,[(0,r),(.18,r*.92),(.26,r*.5,.6),(.28,.02,.5)],10,BR,fx)
        W.tube('metal',np.array([p(x,u,sg*1.36) for x,u in ((-3.6,.8),(-2.2,1.5),(-.4,1.3),(.9,.7))]),.16,5,BR*.8,fix=fx)
    W.tube('metal',spline3(np.array([p(-4.7,1.4),p(-5.9,2.3),p(-6.3,3.4),p(-7.2,4.0)]),8),np.linspace(.62,.38,8),7,DK*2.2,fix=fx); B('metal',-7.3,4.05,0,(1.1,.45,1.0),DK*2.4,.5); B('metal',-4.4,2.9,0,(.6,.8,1.3),DK*1.6)
    # trigger inside its guard
    W.tube('metal',spline3(np.array([p(.9,-1.8),p(1.0,-3.4),p(-.5,-4.4),p(-2.6,-4.2),p(-3.7,-2.7)]),12),.27,6,BR,fix=fx); W.tube('metal',spline3(np.array([p(-1.3,-1.7),p(-1.0,-2.6),p(-.5,-3.4)]),6),np.linspace(.32,.18,6),6,STEEL,fix=fx)
    # curved wooden grip with brass butt cap
    c=spline3(np.array([[-3.9,-.6],[-5.2,-2.4],[-6.6,-5.0],[-7.3,-7.9],[-7.2,-10.2]]),W.n(14,8)); t=np.linspace(0,1,len(c)); T=unit(np.gradient(c,axis=0)); k=W.n(16,8); a=np.linspace(0,2*np.pi,k,endpoint=False); wd=np.interp(t,[0,.25,.6,.88,1],[1.75,1.45,1.45,1.75,1.55]); hz=np.interp(t,[0,.3,.8,1],[1.05,1.1,1.25,1.05]); P=np.array([[p(q[0]-d[1]*w*math.cos(b),q[1]+d[0]*w*math.cos(b),h*math.sin(b)) for b in a] for q,d,w,h in zip(c,T,wd,hz)]); cc=np.array([p(*q) for q in c]); gr=.85+.3*np.sin(t[:,None]*26+np.cos(a)[None]*2.2)*.5+.15*np.sin(a)[None]; W.grid('metal2',P,None,WOOD[None,None]*gr[...,None],closed=True,out=np.concatenate([P-cc[:,None],(P-cc[:,None])[:,:1]],1),fix=fx)
    e=c[-1]; W.lathe('metal',p(e[0],e[1]),X*T[-1][0]+U*T[-1][1],[(-.55,1.5),(-.5,1.75),(.1,1.72),(.6,1.2),(.8,.02)],14,BR,fx); [W.lathe('metal',p(c[len(c)//2][0],c[len(c)//2][1],sg*1.2),Z*sg,[(0,.42),(.16,.36),(.2,.02)],8,BR,fx) for sg in (1,-1)]
    # open holster: back plate, two retaining straps, muzzle cup, hanger to the belt, strap round the thigh
    bk=-np.array([1,0,0]); inn=unit(bk-X*(bk@X)); side=np.cross(X,inn); pl=lambda x,d=2.15:o+X*x+U*.4+inn*d; Lp=np.array([pl(x) for x in np.linspace(-5,18.6,9)]); W.strip('leather',Lp,np.tile(-inn,(9,1)),np.interp(np.linspace(0,1,9),[0,.3,1],[4.6,5.6,4.2]),.45,8,BROWN*.8,fix=fx)
    for x,w,r in ((9.2,1.7,2.35),(14.6,1.7,2.2)): a=np.linspace(0,2*np.pi,W.n(22,10),endpoint=False); C=o+X*x+U*.45; D=inn*np.cos(a)[:,None]+side*np.sin(a)[:,None]; W.strip('leather',C+D*(r-.02*np.cos(a)[:,None]),D,w,.36,6,BROWN,True,fix=fx); W.lathe('metal',C-inn*(r+.3),-inn,[(0,.5),(.2,.42),(.26,.02)],9,BR,fx)
    top=o+X*-4.6+U*.4+inn*2.2; f=BD.f_core; belt=snap(f,np.array([[19.,88.4,-.6]]),2.6,14)[0]
    for dz in (-1.7,1.7): W.strip('leather',spline3(np.array([belt+[0,0,dz],(belt+top)/2+[.3,0,dz*.8],top+[0,0,dz*.6],top+[-.1,-3.,dz*.5]]),W.n(9,5)),np.tile([1,.1,0.],(W.n(9,5),1)),1.7,.38,7,BROWN)
    W.torus('metal',(belt+top)/2+[.7,0,0],[1,0,0],1.15,.26,BR,fix=None)
    for y,h in ((66.8,2.6),):
        th=np.linspace(0,2*np.pi,W.n(48,16),endpoint=False); C=np.stack([0*th+9.6,y+1.0*np.sin(th),0*th+1.6],-1); D=np.stack([np.sin(th),0*th,np.cos(th)],-1); r=cast(BD.f_leg,C,D,14,48); L=C+D*(r+1.75)[:,None]; L[:,0]=np.maximum(L[:,0],.9); W.strip('leather',L,D,h,.42,8,BROWN,True,fix=None); k=int(np.argmin(np.abs(th-.7))); buckle(W,L[k]+D[k]*.4,D[k],[0,1,0],2.0,h+1.0,None)

# ================================================================== textures
def tex_normal(h,k):
    gx=np.roll(h,-1,1)-np.roll(h,1,1); gy=np.roll(h,-1,0)-np.roll(h,1,0); n=np.stack([-gx*k,gy*k,np.ones_like(h)],-1); n/=np.linalg.norm(n,axis=-1,keepdims=True); return np.clip((n*.5+.5)*255,0,255).astype('u1')[...,::-1]
def tnoise(n,sc,seed):
    r=np.random.default_rng(seed); o=np.zeros((n,n),'f4')
    for s_,a in sc: g=r.normal(size=(max(2,int(n/s_)),)*2).astype('f4'); g=np.pad(g,2,mode='wrap'); m=int(n/s_); q=cv2.resize(g,(int(n*(m+4)/m),)*2,interpolation=cv2.INTER_CUBIC); k=int(n*2/m); o+=a*q[k:k+n,k:k+n]
    return o/np.std(o)
def tx_leather(n=512):
    from scipy.spatial import cKDTree
    r=np.random.default_rng(4); p=r.uniform(0,1,(2600,2)); p=np.vstack([p+[i,j] for i in(-1,0,1) for j in(-1,0,1)]); y,x=np.mgrid[0:n,0:n]/n; d,_=cKDTree(p).query(np.stack([x.ravel(),y.ravel()],1),k=2,workers=1); cell=np.clip((d[:,1]-d[:,0]).reshape(n,n)*n/9,0,1); big=tnoise(n,[(64,1),(24,.6)],1); wear=np.clip(tnoise(n,[(40,1),(10,.5)],2)-.9,0,2); h=cell*.6+.25*tnoise(n,[(3,1)],3)*.3; c=np.clip(.80+.10*big*.5+.12*(cell-.5)+.22*wear*.6,.4,1.25)*190; return np.clip(np.stack([c*.97,c,c*1.02],-1),0,255).astype('u1'),tex_normal(h,1.3)
def tx_weave(n=256):
    y,x=np.mgrid[0:n,0:n]; k=2*np.pi/8; a=np.sin(x*k)*np.where((y//4)%2,1,-1); b=np.sin(y*k)*np.where((x//4)%2,1,-1); h=np.maximum(np.abs(np.sin(x*np.pi/4))*.6,np.abs(np.sin(y*np.pi/4))*.6)+.15*tnoise(n,[(2,1)],5)*.4; c=np.clip(.86+.10*tnoise(n,[(32,1),(9,.5)],6)*.5+.14*(h-.5),.4,1.2)*205; return np.clip(np.repeat(c[...,None],3,-1),0,255).astype('u1'),tex_normal(h,.9)
def stripes(n,m,count,seed,tears=True):
    """purple stripes running down the cloth; u is once around the leg"""
    y,x=np.mgrid[0:m,0:n].astype('f4'); r=np.random.default_rng(seed); wob=(tnoise(max(n,m),[(180,1)],seed)[:m,:n])*2.2*n/1024; u=((x+wob)/n*count)%1; A=np.array([92,50,88.]); D=np.array([48,25,48.]); M=np.array([120,78,107.]); e=.02
    s=lambda a,b:np.clip((u-a)/e+.5,0,1)*np.clip((b-u)/e+.5,0,1); I=A*np.ones((m,n,3),'f4'); I=I+(D-I)*s(.52,.93)[...,None]; I=I+(M-I)*(s(.46,.52)*.8+s(.93,.985)*.55)[...,None]; I=I+(D*1.25-I)*(s(.20,.235)*.5)[...,None]
    t1=tnoise(max(n,m),[(90,1),(30,.7),(9,.4)],seed+1)[:m,:n]; t2=tnoise(max(n,m),[(2,1)],seed+2)[:m,:n]; I*=(1+.10*t1+.035*t2)[...,None]; I=np.clip(I,0,255)
    if tears:
        for _ in range(6):
            x0,y0=r.uniform(.05,.95)*n,r.uniform(.25,.8)*m; L=r.uniform(40,120)*n/1024; g=r.uniform(.5,1.2)*(1 if r.random()<.5 else -1); p=np.stack([x0+np.linspace(-.5,.5,9)*L*math.cos(g)+r.normal(0,2,9),y0+np.linspace(-.5,.5,9)*L*math.sin(g)],1).astype('i4'); cv2.polylines(I,[p],False,(38,18,38),max(1,int(4*n/1024)),cv2.LINE_AA); cv2.polylines(I,[p-[0,int(4*n/1024)]],False,(176,128,166),max(1,int(1.6*n/1024)),cv2.LINE_AA)
        d=ss(.80,1,y/m)[...,None]; I=I*(1-.28*d)+np.array([60,46,50.])*.28*d; kn=np.exp(-((y/m-.70)/.07)**2)[...,None]; I*=1+.10*kn
    return np.clip(I,0,255).astype('u1')[...,::-1]
def tx_sash(n=512):
    y,x=np.mgrid[0:n,0:n].astype('f4'); u=(x/n*4)%1; I=np.array([116,110,76.])*np.ones((n,n,3)); I=np.where((u<.46)[...,None],np.array([82,80,52.]),I); I=np.where((np.abs(u-.73)<.03)[...,None],np.array([150,142,102.]),I); v=(y/n*4)%1; I*=np.where(v<.12,.82,1)[...,None]; I*=(1+.09*tnoise(n,[(40,1),(10,.6),(2,.35)],8))[...,None]; return np.clip(I,0,255).astype('u1')[...,::-1]
def tx_glow(n=256):
    r=np.random.default_rng(12); I=np.zeros((n,n,3),'f4'); y,x=np.mgrid[0:n,0:n]/n; I[:]=np.array([12,62,150.]); I*=(.75+.5*np.exp(-((y-.5)/.3)**2))[...,None]
    for k in range(5):
        px=(k+.5)/5*n; q=[(px,0)]; 
        while q[-1][1]<n: q.append((q[-1][0]+r.uniform(-18,18),q[-1][1]+r.uniform(12,30)))
        p=np.array(q,'i4')[None]; g=np.zeros((n,n),'f4'); cv2.polylines(g,p,False,1.,3,cv2.LINE_AA); I+=cv2.GaussianBlur(g,(0,0),7)[...,None]*np.array([90,240,420.])*1.3; I+=cv2.GaussianBlur(g,(0,0),1.2)[...,None]*np.array([170,230,255.])*1.1
    return np.clip(I,0,255).astype('u1')[...,::-1]
def dress(q):
    W=Wardrobe(q)
    for f in (trousers,halter,hips,arms,boots,gun): W.zone='arm' if f is arms else 'boot' if f is boots else 'trunk'; f(W)
    return W
def covered(V):
    """body points hidden well inside a garment: these faces are dropped, so skin can never show through the cloth"""
    y=V[:,1]; th=np.arctan2(V[:,0],V[:,2]-.4); a=(BD.f_arm(V)<np.minimum(BD.f_torso(V),BD.f_skinleg(V))+.4)
    top=(y>110.6)&(y<top_edge(th)-2.6)&(y<127); legs=(y>50.5)&(y<89.5); boot=y<18.; rg=a&(V[:,0]<0)&(y<97.5); lg=a&(V[:,0]>0)&(y<113)&(y>86)
    return ((top|legs|boot)&~a)|rg|lg
