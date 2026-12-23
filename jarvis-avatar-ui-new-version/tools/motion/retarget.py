"""Retarget recorded human motion (CMU motion capture) onto the avatar rig. Writes src/core/motion.json.
Usage: retarget.py <folder with the .bvh files>. Files: 137_38 (walk), 113_15 (sit in chair, get up), 114_02 (getting up from lying on her side).
Data: mocap.cs.cmu.edu, BVH conversion by B. Hahne, https://github.com/una-dinosauria/cmu-mocap"""
import sys,os,json,numpy as np
from scipy.spatial.transform import Rotation as R, Slerp
from scipy.ndimage import gaussian_filter1d as gf
from bvh import load
D=sys.argv[1]; OUT=os.path.dirname(os.path.abspath(__file__))+'/../../src/core/motion.json'
PEL=np.array([0,.909,0]); HIP=np.array([.075,-.036,0]); KN=np.array([.023,-.413,-.0098]); AN=np.array([.026,-.319,-.0228]); ANK=np.array([.124,.141,-.0325]); LEG=np.linalg.norm(KN)+np.linalg.norm(AN)
UA=np.array([.060,-.218,.0065]); FA=np.array([.068,-.223,.052]); FPS=30
u=lambda v:v/np.linalg.norm(v,axis=-1,keepdims=True)
def align(a,b):
    a,b=u(a),u(b);c=np.cross(a,b);s=np.linalg.norm(c);return R.from_rotvec(c/s*np.arctan2(s,a@b)) if s>1e-9 else R.identity()
def mid(a,b,t): return a*R.from_rotvec((a.inv()*b).as_rotvec()*t)
def smooth(q,s):  # rotations over time
    q=q.as_quat()
    for i in range(1,len(q)):
        if q[i]@q[i-1]<0:q[i]*=-1
    return R.from_quat(u(gf(q,s,axis=0,mode='nearest')))
class Clip:
    """One recording as world rotations relative to upright standing, facing +Z, in the avatar's scale."""
    def __init__(s,name,ref,face=None):
        b=s.b=load(f'{D}/{name}.bvh');i=b['idx'];fr=int(ref*120)
        yaw=lambda f:(lambda v:np.arctan2(v[0],v[2]))((lambda a:np.cross(a,[0,1,0]))(b['pos'][f,i['LeftUpLeg']]-b['pos'][f,i['RightUpLeg']]))
        Yr=R.from_euler('y',-yaw(fr)); s.Y=R.from_euler('y',-(yaw(int(face*120)) if face is not None else yaw(fr)))
        g=lambda n:s.Y*b['rot'][i[n]]; ref_=lambda n:Yr*b['rot'][i[n]][fr]; s.d={n:smooth(g(n)*ref_(n).inv(),4) for n in ('Hips','Spine1','Head')}
        P=gf(b['pos'],3,axis=0,mode='nearest');P[0]=P[1];P=s.Y.apply(P.reshape(-1,3)).reshape(P.shape);s.P=P;s.i=i
        T=b['pos'][1]*0+b['pos'][0]; tl=np.linalg.norm(T[i['LeftLeg']]-T[i['LeftUpLeg']])+np.linalg.norm(T[i['LeftFoot']]-T[i['LeftLeg']]);s.k=LEG/tl
        s.hip0=P[fr,i['Hips'],1]; s.ank0=(P[fr,i['LeftFoot'],1]+P[fr,i['RightFoot'],1])/2; s.fr=fr
        s.arm={}
        for S,nm,sg in (('L','Left',1),('R','Right',-1)):
            m=np.array([sg,1,1]);out=[]
            for part,rest,a,c in (('Arm',UA,'Arm','ForeArm'),('ForeArm',FA,'ForeArm','Hand')):
                td=T[i[nm+c]]-T[i[nm+a]]; G=R.from_euler('y',0)*b['rot'][i[nm+part]]*b['rot'][i[nm+part]][0].inv()
                A=align(rest*m,td); out.append(smooth(s.Y*G*A,4))
            s.arm[S]=out
        s.foot={S:smooth(g(n+'Foot')*(Yr*b['rot'][i[n+'Foot']][fr]).inv(),3) for S,n in (('L','Left'),('R','Right'))}
    def frame(s,t):
        """Pose at the given times (seconds)."""
        f=np.clip(np.asarray(t)*120,1,s.b['F']-1);n=np.arange(s.b['F']);S=lambda q:Slerp(n,q)(f);V=lambda j:np.stack([np.interp(f,n,s.P[:,s.i[j],a]) for a in range(3)],-1)
        o={};h,c,hd=(S(s.d[k]) for k in('Hips','Spine1','Head'));w={'pelvis':h,'spine':mid(h,c,.55),'chest':c,'neck':mid(c,hd,.5),'head':hd}
        q={'pelvis':h,'spine':h.inv()*w['spine'],'chest':w['spine'].inv()*c,'neck':c.inv()*w['neck'],'head':w['neck'].inv()*hd}
        for X in 'RL':
            U,F=(S(a) for a in s.arm[X]);q['upperarm_'+X]=c.inv()*U;q['forearm_'+X]=U.inv()*F
        o['q']=q;p=V('Hips');o['pelvis']=np.c_[p[:,0]*s.k,(p[:,1]-s.hip0)*s.k,p[:,2]*s.k];o['foot']={};o['fq']={};o['pole']={}
        for X,nm in (('R','Right'),('L','Left')):
            H,K,A=V(nm+'UpLeg'),V(nm+'Leg'),V(nm+'Foot');o['foot'][X]=np.c_[A[:,0]*s.k,ANK[1]+(A[:,1]-s.ank0)*s.k,A[:,2]*s.k]
            ax=u(A-H);kd=K-H;kd-=ax*(kd*ax).sum(-1,keepdims=True);o['pole'][X]=u(kd+np.array([0,0,.012]));o['fq'][X]=S(s.foot[X])
        return o
R4=lambda a,n=4:np.round(np.asarray(a),n).tolist()
def pack(o):
    n=len(o['pelvis']);r={'n':n,'pelvis':R4(o['pelvis'],5),'q':{},'foot':{X:R4(o['foot'][X],5) for X in 'RL'},'pole':{X:R4(o['pole'][X]) for X in 'RL'},'fq':{}}
    def qq(q):
        q=q.as_quat()
        for i in range(1,n):
            if q[i]@q[i-1]<0:q[i]*=-1
        return R4(q,5)
    for k in o['q']:r['q'][k]=qq(o['q'][k])
    for X in 'RL':r['fq'][X]=qq(o['fq'][X])
    return r

# ---------------------------------------------------------------- the runway walk
# The boot, measured from the ankle: outline of the sole at the ground and at the welt, as built in tools/character/garments.py.
SOLE=np.array([(15.4,0),(14.6,3.0),(12.0,4.9),(8.5,5.3),(4.5,4.7),(0.5,4.0),(-3.5,3.9),(-7,4.0),(-9.0,3.2),(-9.9,0)])/100
TOE=np.array([.013,-.1041,.0878])  # the ball joint, where the sole flexes
def sole_points():
    P=[];c,sn=np.cos(np.radians(6)),np.sin(np.radians(6))
    for h,e in ((0.,.002),(.005,.0065),(.024,.007),(.034,.004)):
        for z,x in np.r_[SOLE,SOLE[1:-1]*[1,-1]]:
            n=np.hypot(z-.027,x);x,z=x*(1+e/n),z+(z-.027)*e/n;P.append((.116+x*c+z*sn-ANK[0],h-ANK[1],-.002-x*sn+z*c-ANK[2]))
    return np.array(P)
PTS=sole_points(); FLEX=(lambda t:t*t*(3-2*t))(np.clip((PTS[:,2]+ANK[2]-.036)/.048,0,1))
def bend(p):
    """Flex of the sole for a given foot pitch, degrees. Same formula as toeBend() in src/core/motion.ts."""
    q=np.where(p>0,p*p/(np.abs(p)+4),0.);return 28*np.tanh(q/28)
def sole_at(R_,p):
    """Sole points around the ankle for one foot rotation and pitch (left foot)."""
    b=R.from_euler('x',-bend(p),degrees=True);T=TOE+b.apply(PTS-TOE);return R_.apply(PTS*(1-FLEX[:,None])+T*FLEX[:,None])
def low(v,h):
    """Periodic signal kept to its first h harmonics: closes the loop with no corner anywhere."""
    f=np.fft.rfft(v,axis=0);k=np.arange(len(f));w=np.clip(h+1-k,0,1);return np.fft.irfft(f*w.reshape((-1,)+(1,)*(v.ndim-1)),len(v),axis=0)
MIR=np.array([1,-1,-1,1.])
CYCLE,STRIDE=1.16,1.04      # seconds and metres for two steps
LINE,PASS=.048,.133         # sideways distance of the feet from the middle: on the floor, and while one passes the other
SWAY,ROLL,TWIST=.042,1.30,1.45 # hips over the standing leg (m); recorded hip drop and hip turn, multiplied
AHEAD=.02                   # feet moved forward against the recording, m
STRAIGHT=.992               # straightest the leg gets, as a part of its full length
LAND=40.                    # how hard the leg brakes before the heel lands, m/s2
ARMS={'R':8.,'L':12.}        # arms held away from the hips, and on the left from the gun, degrees
ON,OFF=.015,.62             # when the left boot lands and leaves, as a part of the cycle
def walk():
    """Runway walk from 137_38 (a woman's strut). Two recorded cycles and their mirror images are averaged, so left and right match and
    nothing drifts. Hips, trunk and arms are the recording. The boots roll over their real sole: they cannot enter the floor or slide on it."""
    c=Clip('137_38',.3,4.4);N=240;H=N//2;cyc=[]
    for a,b in ((3.55,5.25),(8.60,10.25)):
        cc=Clip('137_38',.3,(a+b)/2);cyc.append(cc.frame(np.linspace(a,b,N,endpoint=False)))
    def two(k,mk):   # average of the takes and their mirrored, half-a-cycle-later copies
        Q=[o['q'][k].as_quat() for o in cyc]+[np.roll(o['q'][mk].as_quat()*MIR,H,0) for o in cyc]
        out=[]
        for q in Q:
            q=q.copy()
            for i in range(1,N):
                if q[i]@q[i-1]<0:q[i]*=-1
            q*=np.sign((q*Q[0]).sum(-1).mean());out.append(q)
        return R.from_quat(u(low(sum(out)/len(out),5)))
    sw=lambda k:k[:-1]+{'R':'L','L':'R'}[k[-1]] if k[-2]=='_' else k
    q={k:two(k,sw(k)) for k in cyc[0]['q']}
    ph=np.arange(N)/N; S=lambda f,p=0:np.sin(2*np.pi*(f*ph+p))
    # hips: exaggerate the recorded drop and turn a little, carry the weight over the standing leg
    e=q['pelvis'].as_euler('YXZ',degrees=True);world=lambda ks:__import__('functools').reduce(lambda a,b:a*b,[q[k] for k in ks]);chest=world(['pelvis','spine','chest'])
    print('walk: recorded hips turn/tilt/drop',np.ptp(e,0).round(1),'mean',e.mean(0).round(1),' drop at mid left stance %.1f'%e[int(.3*N),2])
    e=np.c_[e[:,0]*TWIST,e[:,1]-e[:,1].mean()-1.5,e[:,2]*ROLL];q['pelvis']=R.from_euler('YXZ',e,degrees=True)
    ce=chest.as_euler('YXZ',degrees=True);print('  chest turn/tilt/drop',np.ptp(ce,0).round(1),'mean',ce.mean(0).round(1))
    ce=np.c_[ce[:,0]*1.15,(ce[:,1]-ce[:,1].mean())*.6-3.0,ce[:,2]*.5];chest=R.from_euler('YXZ',ce,degrees=True)      # tall, chest open
    sp=mid(q['pelvis'],chest,.5);head=R.from_euler('YXZ',np.c_[ce[:,0]*.15,np.full(N,-1.)+.8*S(2,.1),ce[:,2]*.35],degrees=True);nk=mid(chest,head,.5)
    q['spine']=q['pelvis'].inv()*sp;q['chest']=sp.inv()*chest;q['neck']=chest.inv()*nk;q['head']=nk.inv()*head
    for X,g in (('R',-1),('L',1)):q['upperarm_'+X]=R.from_euler('yz',[g*7,g*ARMS[X]],degrees=True)*q['upperarm_'+X]
    # boots
    pk=lambda X,m:np.roll(cyc[m]['fq'][X].as_euler('YXZ',degrees=True)[:,1],0 if X=='L' else H)
    p=np.mean([pk(X,m) for X in 'LR' for m in (0,1)],0);p=low(p,9)
    flat=(lambda t:t*t*(3-2*t))(np.clip((ph-.10)/.05,0,1)*np.clip((.42-ph)/.12,0,1));p=low(np.where(p<0,p*.85,p)*(1-flat),10)   # the whole sole rests on the floor in mid stance
    yaw=R.from_euler('y',-3,degrees=True);fq=yaw*R.from_euler('x',p[:,None],degrees=True);G=np.stack([sole_at(fq[i],p[i]) for i in range(N)])
    drop=(-G[:,:,1]).max(1);drop=np.maximum(gf(drop,2.5,mode='wrap'),drop)
    ss_=lambda t:64*(t*(1-t))**3
    i0,i1=int(round(ON*N)),int(round(OFF*N));st=np.arange(i0,i1+1);air=np.arange(i1,N+i0+1);t=(air-i1)/(N+i0-i1)
    y=drop.copy();y[air%N]+=.026*ss_(t)
    w=np.exp(-(G[:,:,1]-G[:,:,1].min(1,keepdims=True))/.0012);w/=w.sum(1,keepdims=True)
    dG=(np.roll(G[:,:,2],-1,0)-np.roll(G[:,:,2],1,0))/2;vz=-STRIDE/N-(w*dG).sum(1);vz=gf(vz,1.5,mode='wrap')
    z=np.zeros(N);zz=np.r_[0,np.cumsum((vz[st[1:]%N]+vz[st[:-1]%N])/2)];z[st%N]=zz
    # swing: one fifth-degree curve that leaves and lands with the speed of the floor
    n=len(air)-1;P0,P1,V0,V1=zz[-1],zz[0],vz[i1%N]*n,vz[i0%N]*n;A0=(vz[i1]-vz[i1-1])*n*n*.3;A1=-LAND*(n/N*CYCLE)**2
    M=np.array([[1,0,0,0,0,0],[0,1,0,0,0,0],[0,0,2,0,0,0],[1]*6,[0,1,2,3,4,5],[0,0,2,6,12,20]]);z[air%N]=np.polyval(np.linalg.solve(M,[P0,V0,A0,P1,V1,A1])[::-1],t)
    x=np.full(N,LINE);x[air%N]+=(PASS-LINE)*ss_(t)**.8
    x=gf(x,3,mode='wrap')
    rel=np.mean([np.roll(o['foot'][X][:,2]-o['pelvis'][:,2],0 if X=='L' else H) for X in 'LR' for o in cyc],0);z+=(rel-z)[st%N].mean()+AHEAD
    F={'L':np.c_[x,y,z],'R':np.roll(np.c_[-x,y,z],H,0)};FQ={'L':fq,'R':R.from_quat(np.roll(fq.as_quat()*MIR,H,0))}
    # hips: as high as straight legs allow, rising over the standing leg and sinking between steps
    side=SWAY*np.cos(2*np.pi*(ph-.31));pel=np.c_[side,np.zeros(N),.006*S(2,.05)]
    hip=lambda X:pel+PEL+q['pelvis'].apply(HIP*[1 if X=='L' else -1,1,1]);full=STRAIGHT*LEG;room=np.full(N,9.)
    for X in 'LR':
        d=F[X]-hip(X);room=np.minimum(room,np.sqrt(np.maximum(full**2-d[:,0]**2-d[:,2]**2,0))+d[:,1])
    from scipy.optimize import linprog
    B=np.stack([np.ones(N),S(2),S(2,.25),S(4),S(4,.25)],1);y_=linprog(-np.where((ph%.5>.17)&(ph%.5<.40),4.,1.)@B,A_ub=B,b_ub=room,bounds=[(-.2,.1)]+[(-.016,.016)]*2+[(-.003,.003)]*2).x;pel[:,1]=B@y_
    print('  hips height %.1f to %.1f cm against standing, highest at'%(pel[:,1].min()*100,pel[:,1].max()*100),ph[pel[:,1].argmax()].round(2))
    ext=lambda X:np.linalg.norm(F[X]-hip(X),axis=1)/LEG
    print('  left leg extension over the cycle',ext('L')[::8].round(3).tolist());print('  pitch',p[::12].round().astype(int).tolist());print('  ankle height cm',(y[::12]*100).round(1).tolist());print('  foot z cm',(z[::12]*100).round(1).tolist())
    kn=lambda X:180-np.degrees(np.arccos(np.clip((np.linalg.norm(KN)**2+np.linalg.norm(AN)**2-(np.minimum(ext(X),.999)*LEG)**2)/(2*np.linalg.norm(KN)*np.linalg.norm(AN)),-1,1)));kv=kn('L');print('  knee bend',kv[::8].round().astype(int).tolist(),'fastest %.1f deg per 1/60 s'%(np.abs(np.diff(kv)).max()*N/CYCLE/60))
    k=np.arange(0,N,4);pole={X:np.tile(u(np.array([s*.07,0,1.])),(len(k),1)) for X,s in (('L',1),('R',-1))}
    r=pack({'q':{a:b[k] for a,b in q.items()},'pelvis':pel[k],'foot':{X:F[X][k] for X in 'RL'},'fq':{X:FQ[X][k] for X in 'RL'},'pole':pole});r['cycle']=CYCLE;r['stride']=STRIDE;return r
def seg(c,ts): return c.frame(ts)
def sit():
    c=Clip('113_15',6.3,3.6);print('sit: pelvis height',R4((c.P[::60,c.i['Hips'],1]-c.hip0)*c.k));z={}
    for nm,a,b in (('sitDown',1.0,3.3),('standUp',4.35,6.25)):
        n=int((b-a)*FPS)+1;o=c.frame(np.linspace(a,b,n));ref=c.frame([3.6])
        for X in 'RL':o['foot'][X]-=[ref['pelvis'][0,0],0,ref['pelvis'][0,2]]
        o['pelvis']-=[ref['pelvis'][0,0],0,ref['pelvis'][0,2]];z[nm]=pack(o);print(' ',nm,n,'frames; pelvis from',R4(o['pelvis'][0]),'to',R4(o['pelvis'][-1]),'feet',R4(o['foot']['R'][0]),R4(o['foot']['R'][-1]),R4(o['foot']['L'][-1]))
    return z
def lie():
    c=Clip('114_02',12.6);P,i=c.P,c.i;f=int(3.5*120);d=P[f,i['Hips']]-P[f,i['Neck']];a=np.arctan2(d[2],d[0]);Y=R.from_euler('y',a)
    n=int((6.5-4.1)*FPS)+1;o=c.frame(np.linspace(4.1,6.5,n));o['q']['pelvis']=Y*o['q']['pelvis']
    p0=o['pelvis'][0]*[1,0,1]
    for X in 'RL':o['foot'][X]=Y.apply(o['foot'][X]-p0);o['pole'][X]=Y.apply(o['pole'][X]);o['fq'][X]=Y*o['fq'][X]
    o['pelvis']=Y.apply(o['pelvis']-p0);print('lie: pelvis',R4(o['pelvis'][0]),R4(o['pelvis'][-1]),'pelvis euler',o['q']['pelvis'][0].as_euler('XYZ',degrees=True).round(),o['q']['pelvis'][-1].as_euler('XYZ',degrees=True).round())
    for X in 'RL':print('  foot',X,R4(o['foot'][X][0]),R4(o['foot'][X][-1]),'pole',R4(o['pole'][X][0]))
    for k in o['q']:print('  ',k,o['q'][k][0].as_euler('XYZ',degrees=True).round(),o['q'][k][-1].as_euler('XYZ',degrees=True).round())
    return {'getUp':pack(o)}
m={'fps':FPS,'sole':[R4(np.r_[a,b]) for a,b in zip(PTS,FLEX)],'walk':walk(),**sit(),**lie()};json.dump(m,open(OUT,'w'),separators=(',',':'));print('wrote',os.path.getsize(OUT)//1024,'KB')
