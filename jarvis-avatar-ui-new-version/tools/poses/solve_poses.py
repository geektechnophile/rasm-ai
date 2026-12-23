"""Solve arm joint angles from hand targets. Coordinates: metres in the rest pose, x>0 = away from the body on the arm's own side.
Each entry: palm-centre position, palm normal, finger direction, optional elbow hint. Writes src/core/armPoses.json (right arm, degrees, Euler XYZ)."""
import json,os,numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation as Ro
R=os.path.dirname(os.path.abspath(__file__))+'/../..'
CH=np.array([0,1.132,0]); SH=np.array([-.042,.181,-0.0146]); UA=np.array([-.085,-.029,-0.0211]); FA=np.array([-.060,-.218,0.0065]); WR=np.array([-.068,-.223,0.052]); 
dn=WR/np.linalg.norm(WR)*np.array([.55,1,1.15]); dn/=np.linalg.norm(dn); pal=np.array([1.,0,0]); pal-=dn*(dn@pal); pal/=np.linalg.norm(pal); th=np.cross(pal,dn); th*=np.sign(th[2]); a=np.radians(24); PN=pal*np.cos(a)+th*np.sin(a)
E=lambda v:Ro.from_euler('XYZ',v,degrees=True)   # intrinsic XYZ == three.js 'XYZ'
def fk(q):
    s,u,f,w=q[0],q[1:4],q[4:6],q[6:9]
    r=E([0,0,-s]); p=CH+SH; p=p+r.apply(UA); r=r*E(u); el=p+r.apply(FA); r=r*E([f[0],f[1],0]); wr=el+r.apply(WR); r=r*E(w); return wr+r.apply(dn*.050),r.apply(PN),r.apply(dn),el
LO=np.array([-3,-190,-95,-100, -145,-75, -60,-35,-38]); HI=np.array([24,50,95,20, 0,75, 60,35,38])
T={
'rest':((.235,.785,.045),(-1,0,-.1),(0,-1,.15),(.20,1.055,-.03)),
'restGun':((.292,.792,.055),(-1,.05,-.1),(-.06,-1,.18),(.235,1.055,-.03)),
'wave':((.31,1.50,.13),(0,0,1),(.12,1,0),(.27,1.20,.06)),
'open':((.27,1.09,.25),(-.2,.8,.45),(.35,.15,.9),(.22,1.04,.0)),
'heart':((-.03,1.225,.150),(0,0,-1),(-.93,.35,0),(.24,1.08,.08)),
'hip':((.185,1.0,.045),(-1,.1,-.1),(-.25,-.55,.8),(.36,1.09,-.08)),
'chin':((.02,1.345,.155),(-.1,.25,-1),(-.25,1,-.1),(.13,1.07,.12)),
'mouth':((.015,1.355,.175),(0,0,-1),(-.7,.72,0),(.18,1.14,.14)),
'pointViewer':((.17,1.25,.40),(-.25,-1,0),(-.05,.05,1),None),
'pointUp':((.25,1.45,.17),(-.1,0,1),(.02,1,.05),(.24,1.13,.08)),
'pointSide':((.44,1.27,.17),(0,-.5,.85),(.95,.15,.25),None),
'stop':((.16,1.30,.35),(0,0,1),(.05,1,.1),None),
'fist':((.20,1.23,.23),(-.9,0,-.3),(-.1,.92,.35),(.25,1.05,.03)),
'high':((.29,1.60,.08),(-.1,0,1),(.15,1,0),(.27,1.42,.03)),
'wide':((.42,1.33,.17),(-.8,0,.6),(.35,.8,.45),None),
'shrug':((.35,1.13,.18),(-.05,1,.25),(.75,.1,.6),(.25,1.05,.0)),
'pinch':((.13,1.31,.27),(-.6,0,.8),(-.25,.85,.45),None),
'ear':((.165,1.465,.045),(-.25,.0,1),(-.15,1,0),(.29,1.22,.06)),
'chop':((.13,1.17,.32),(-1,0,0),(-.05,.15,1),None),
'beat':((.21,1.13,.27),(-.7,.5,.2),(-.1,.25,1),(.21,1.05,.0)),
'thigh':((.125,.985,.235),(0,-1,-.05),(-.12,-.1,1),(.23,1.06,.02)),
'crate':((.33,1.07,.17),(-.1,-1,0),(-.1,-.05,1),(.31,1.10,-.06)),
'reach':((.17,.97,.36),(-1,0,0),(0,-.62,.78),None),
'stretch':((.12,1.76,-.02),(-.3,0,1),(-.1,1,0),None),
'cross':((-.11,1.14,.165),(.1,.1,-1),(-1,.25,0),(.21,1.07,.05)),
}
out={}
for n,(p,pn,fd,el) in T.items():
    m=np.array([-1,1,1.]); p=np.array(p)*m; pn=np.array(pn)*m; fd=np.array(fd)*m; pn/=np.linalg.norm(pn); fd/=np.linalg.norm(fd); eh=None if el is None else np.array(el)*m; hi=p[1]>1.4
    def cost(q):
        P,N,D,Ee=fk(q); c=[(P-p)*14,(N-pn)*.42,(D-fd)*.42,q[1:4]*.0012,q[5:6]*.003,q[6:9]*.004,[(q[0]-(16 if hi else 0))*.02]]
        if eh is not None: c.append((Ee-eh)*2.5)
        return np.concatenate(c)
    best=None; rng=np.random.default_rng(3)
    for k in range(24):
        x0=np.clip(rng.uniform(LO,HI)*.6,LO+1,HI-1); r=least_squares(cost,x0,bounds=(LO,HI)); 
        if best is None or r.cost<best.cost: best=r
    P,N,D,_=fk(best.x); q=[round(float(v),1) for v in best.x]; out[n]={'shoulder':[0,0,-q[0]],'upperarm':q[1:4],'forearm':[q[4],q[5],0],'wrist':q[6:9]}
    print(f'{n:12s} pos err {np.linalg.norm(P-p)*100:4.1f} cm  palm {np.degrees(np.arccos(np.clip(N@pn,-1,1))):4.0f} deg  finger {np.degrees(np.arccos(np.clip(D@fd,-1,1))):4.0f} deg',q)
json.dump(out,open(R+'/src/core/armPoses.json','w'),indent=0)
