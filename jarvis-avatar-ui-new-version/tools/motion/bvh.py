import numpy as np
from scipy.spatial.transform import Rotation as R
def load(p):
    L=open(p).read().split('\n'); names=[];par=[];off=[];ch=[];st=[];i=0
    while not L[i].startswith('MOTION'):
        w=L[i].split()
        if not w: i+=1;continue
        if w[0] in('ROOT','JOINT') or w[0]=='End': names.append(w[1] if w[0]!='End' else names[-1]+'_end');par.append(st[-1] if st else -1);off.append(None);ch.append([])
        elif w[0]=='{': st.append(len(names)-1)
        elif w[0]=='}': st.pop()
        elif w[0]=='OFFSET': off[st[-1]]=[float(x) for x in w[1:]]
        elif w[0]=='CHANNELS': ch[st[-1]]=w[2:]
        i+=1
    n=int(L[i+1].split()[1]);dt=float(L[i+2].split()[2]);D=np.array([[float(x) for x in l.split()] for l in L[i+3:i+3+n]])
    F=len(D);rot=[None]*len(names);pos=np.zeros((F,len(names),3));k=0;loc=[]
    for j,nm in enumerate(names):
        t=np.tile(np.array(off[j]),(F,1)).astype(float);q=R.identity(F)
        if ch[j]:
            c=D[:,k:k+len(ch[j])];k+=len(ch[j]);r=[(x[0],m) for m,x in enumerate(ch[j]) if 'rot' in x];pp=[m for m,x in enumerate(ch[j]) if 'pos' in x]
            if pp: t=t+c[:,pp]
            q=R.from_euler(''.join(a for a,_ in r),c[:,[m for _,m in r]],degrees=True)
        loc.append(q)
        if par[j]<0: rot[j]=q;pos[:,j]=t
        else: rot[j]=rot[par[j]]*q;pos[:,j]=pos[:,par[j]]+rot[par[j]].apply(t)
    return dict(names=names,par=par,off=np.array(off),rot=rot,pos=pos,dt=dt,F=F,idx={n:i for i,n in enumerate(names)})
