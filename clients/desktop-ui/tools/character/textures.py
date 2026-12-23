"""Turns the supplied master sheets into clean texture layers.
Inputs are 4x upscaled crops made by prepare_sheets.py; outputs go to W."""
import numpy as np, cv2
from PIL import Image
W="/tmp/w/"
AX=1152  # face centre line in head pixels

def pushpull(img, known):
    """Fill unknown pixels from known ones using an image pyramid."""
    img=img.astype('f4'); k=known.astype('f4'); lv=[(img*k[...,None],k)]
    while min(lv[-1][1].shape)>2:
        a,b=lv[-1]; lv.append((cv2.pyrDown(a),cv2.pyrDown(b)))
    a,b=lv[-1]; f=a/np.maximum(b,1e-4)[...,None]
    for a,b in lv[-2::-1]:
        up=cv2.pyrUp(f,dstsize=(b.shape[1],b.shape[0])); w=np.clip(b,0,1)[...,None]
        f=np.where(b[...,None]>1e-3,a/np.maximum(b,1e-3)[...,None],0)*w+up*(1-w)
    return np.where(known[...,None],img,f)

def head():
    A=cv2.imread('/tmp/h33x4.png'); L=A[:,:2300].copy(); R=A[:,2304:4604].copy(); T=cv2.imread(W+'t17.png')
    al=np.asarray(Image.open('/tmp/a/33_lip_closure.webp').convert('RGBA'))[60:700,:575,3]
    al=cv2.resize(al,(2300,2560),interpolation=cv2.INTER_CUBIC)
    yy,xx=np.mgrid[0:2560,0:2300].astype('i2')
    # lower face from sheet 17 (no guide lines there)
    w=(np.clip((yy-1440)/90,0,1)*np.clip((1640-xx)/60,0,1)).astype('f4')[...,None]
    m=(slice(1560,1640),slice(900,1400)); gain=(L[m].mean((0,1))/T[m].mean((0,1))).astype('f4')
    F=L*(1-w)+np.clip(T*gain,0,255)*w; del T,A,w
    b,g,r=[L[...,i].astype('i2') for i in range(3)]; sat=L.max(2).astype('i2')-L.min(2)
    blue=(b>r+14)&(sat>26); strong=(b>r+40)&(sat>50)
    inner=np.zeros(L.shape[:2],'u1'); cv2.fillPoly(inner,[np.array([(775,960),(1080,900),(1600,900),(1660,1080),(1660,1420),(1500,1420),(1200,1400),(775,1420)])],1)
    hair=np.where(inner>0,strong,blue)
    for cx in (868,1435): cv2.circle(inner,(cx,1222),100,2,-1)
    hair&=inner!=2
    # drop neck, collar, tattoo and braids; keep only the long fringe strand low down
    keep=np.ones(L.shape[:2],'u1'); keep[1650:,1150:]=0; keep[1900:]=0
    cv2.fillPoly(keep,[np.array([(560,1890),(690,2112),(780,2300),(890,2560),(1030,2560),(920,2300),(870,2112),(880,1890)])],1)
    cv2.fillPoly(keep,[np.array([(1640,1560),(1900,1500),(1900,2560),(1500,2560),(1500,1800)])],0)
    cv2.fillPoly(keep,[np.array([(1690,1090),(1900,1100),(1900,1560),(1680,1560)])],0)
    hair&=(yy<1800)|((b>r+30)&(sat>60))
    hair=(hair&(keep>0)&(al>60)).astype('u1')
    hair=cv2.morphologyEx(hair,cv2.MORPH_CLOSE,cv2.getStructuringElement(2,(13,13)))
    hair=cv2.morphologyEx(hair,cv2.MORPH_OPEN,cv2.getStructuringElement(2,(5,5)))
    n,lab,st,_=cv2.connectedComponentsWithStats(hair); hair=np.isin(lab,[i for i in range(1,n) if st[i,4]>1500]).astype('u1')
    # fill holes of the main hair mass that are dark shading, not skin
    inv=cv2.morphologyEx(hair,cv2.MORPH_CLOSE,cv2.getStructuringElement(2,(61,61))); dark=(L.max(2)<95)&(yy<900); hair|=((inv>0)&dark&(al>120)).astype('u1')
    soft=np.minimum(cv2.GaussianBlur(hair.astype('f4'),(0,0),2.2),np.clip(al/255.,0,1))
    # skin: replace hair by the mirrored other half, then diffuse
    hd=cv2.dilate(hair,np.ones((47,47),'u1'))>0
    skinpoly=np.zeros_like(hair); cv2.fillPoly(skinpoly,[SKIN.astype(int)],1); ok=(skinpoly>0)&~hd
    flip=lambda a:cv2.warpAffine(a,np.float32([[-1,0,2*AX],[0,1,0]]),(2300,2560))
    Fm=flip(F.astype('f4')); okm=flip(ok.astype('u1'))>0
    a=cv2.GaussianBlur((ok).astype('f4'),(0,0),14); a=np.clip((a-.5)*2,0,1)*ok
    base=pushpull(np.where(ok[...,None],F,Fm),ok|okm)
    mix=F*a[...,None]+np.where(okm[...,None],Fm,base)*(1-a[...,None])
    out=np.where(ok[...,None],mix,base); del mix,base,F,Fm; out=pushpull(out,cv2.erode((skinpoly).astype('u1'),np.ones((9,9)))>0)
    cv2.imwrite(W+'skin.png',np.clip(out,0,255).astype('u1'))
    # hair colour bleeds past its edge so alpha edges stay clean
    H=pushpull(L,cv2.erode(hair,np.ones((5,5)))>0); rgba=np.dstack([np.clip(H,0,255),soft*255]).astype('u1'); cv2.imwrite(W+'hair.png',rgba)
    # mouth inside, from the open-mouth panel
    cv2.imwrite(W+'mouth.png',R[1650:2000,900:1420]);
    return rgba

J=[(1648,1577),(1608,1692),(1546,1785),(1461,1881),(1361,1954),(1269,2030),(1161,2059),(1061,2031),(954,1946),(854,1869),(777,1792),(723,1708),(690,1640)]
SKIN=np.array(J+[(640,1540),(612,1420),(600,1250),(600,1050),(625,860),(690,690),(800,570),(960,500),(1152,480),(1344,500),(1500,560),(1590,690),(1640,860),(1668,1000),(1690,1110),(1770,1105),(1840,1125),(1872,1180),(1868,1280),(1830,1400),(1790,1500),(1740,1552),(1690,1548),(1665,1490)],float)

def body():
    F=cv2.imread('/tmp/b03x4.png'); M=cv2.imread('/tmp/m_body.png',0); H,Wd=M.shape
    hsv=cv2.cvtColor(F,cv2.COLOR_BGR2HSV); b,g,r=[F[...,i].astype('i2') for i in range(3)]; yy,xx=np.mgrid[0:H,0:Wd].astype('i2')
    blue=((hsv[...,0]>92)&(hsv[...,0]<118)&(hsv[...,1]>115)&(yy>560)&(b>r+30))
    blue[(yy>2040)&(yy<2380)&((xx<260)|(xx>1380))]=False    # blue nails
    blue=cv2.dilate(blue.astype('u1'),np.ones((9,9)))
    for p in ([(440,1290),(545,1290),(545,1490),(440,1490)],[(1050,1290),(1135,1290),(1135,1480),(1050,1480)],[(280,2640),(370,2640),(370,2810),(280,2810)],[(1200,2640),(1330,2640),(1330,2830),(1200,2830)],[(1175,1800),(1330,1800),(1330,2400),(1190,2400)]):
        cv2.fillPoly(blue,[np.array(p)],1)
    m=((M>120)&(blue==0)).astype('u1')
    m[:600]=0; cv2.fillPoly(m,[np.array([(690,560),(910,560),(915,760),(1150,850),(1180,1100),(430,1100),(440,860),(685,760)])],1) # neck + upper chest are always solid
    cv2.fillPoly(m,[np.array([(520,1400),(1080,1400),(1072,1560),(1095,1640),(1140,1730),(1185,1800),(1195,2300),(820,2160),(410,2300),(392,1790),(420,1740),(484,1690),(512,1560)])],1)
    m[(yy>2200)&(xx>775)&(xx<825)]=0; cv2.fillPoly(m,[np.array([(800,2180),(735,2900),(720,3500),(880,3500),(865,2900)])],0)
    m=cv2.morphologyEx(m,cv2.MORPH_OPEN,cv2.getStructuringElement(2,(15,15))); m=cv2.morphologyEx(m,cv2.MORPH_CLOSE,cv2.getStructuringElement(2,(15,15)))
    n,lab,st,_=cv2.connectedComponentsWithStats(m); m=np.isin(lab,[i for i in range(1,n) if st[i,4]>60000]).astype('u1')
    ff=cv2.copyMakeBorder(m,1,1,1,1,cv2.BORDER_CONSTANT,value=0); cv2.floodFill(ff,None,(0,0),2); hole=(ff[1:-1,1:-1]==0)&(yy<2100); m[hole]=1
    m[4120:]=0; cv2.imwrite(W+'bmask.png',m*255)
    # texture: remove fringe strand on neck, centre line, and leftovers by mirroring/diffusion
    known=cv2.erode(m,np.ones((7,7)))>0; known&=~(blue>0)
    hairn=((b>r+18)&(hsv[...,1]>90)&(yy<960)&(xx<760)); known&=~(cv2.dilate(hairn.astype('u1'),np.ones((21,21)))>0); known[:690]=False
    cl=((b>r+6)&(g>r)&(abs(xx-800)<14)&(yy>680)&(yy<1720)); known&=~(cv2.dilate(cl.astype('u1'),np.ones((9,9)))>0); known&=~((abs(xx-800)<7)&(yy>690)&(yy<1700))
    Fm=F[:,::-1]; km=known[:,::-1]&(yy<1000); sw=(~known)&km&(m>0)
    X=np.where(sw[...,None],Fm,F).astype('f4'); K=known|sw
    nk=(yy<800)&(xx>640)&(xx<960)&~((yy>770)&(r<95)); X[nk]=np.array([164,178,212])*(1-.10*np.clip((740-yy[nk])/100,0,1))[:,None]; K=K|nk; X=pushpull(X,K); X[nk]=cv2.GaussianBlur(X.astype('f4'),(0,0),7)[nk]
    cv2.imwrite(W+'bfront.png',np.clip(X,0,255).astype('u1'))
    B=cv2.imread('/tmp/bkx4.png'); MB=cv2.imread('/tmp/m_back.png',0); hsv=cv2.cvtColor(B,cv2.COLOR_BGR2HSV); b,g,r=[B[...,i].astype('i2') for i in range(3)]
    yy,xx=np.mgrid[0:B.shape[0],0:B.shape[1]]
    blue=((b>r+22)&(hsv[...,1]>100))|((hsv[...,0]>12)&(hsv[...,0]<28)&(hsv[...,1]>90)&(r>110)&(yy>650)&(abs(abs(xx-462)-85)<45)&(((yy>720)&(yy<800))|((yy>1080)&(yy<1180))|((yy>1420)&(yy<1510))))
    k=(cv2.erode((MB>200).astype('u1'),np.ones((9,9)))>0)&~(cv2.dilate(blue.astype('u1'),np.ones((13,13)))>0); k[:330]=False; k[1960:,600:]=False; k[(yy>1830)&(yy<2040)&(r>95)]=False
    km=k[:,::-1]; cx=936-B.shape[1]; Bm=np.roll(B[:,::-1],cx,1); km=np.roll(km,cx,1); sw=~k&km
    B2=pushpull(np.where(sw[...,None],Bm,B),k|sw); cv2.imwrite(W+'bback.png',np.clip(B2,0,255).astype('u1'))
    # hair on the back of the head
    hk=(b>r+20)&(MB>150)&(yy<560); cv2.imwrite(W+'hback.png',np.clip(pushpull(B,cv2.erode(hk.astype('u1'),np.ones((7,7)))>0),0,255).astype('u1')[40:560,300:640])

if __name__=='__main__':
    import sys
    if len(sys.argv)>1: {'head':head,'body':body}[sys.argv[1]](); sys.exit()
    r=lambda n,s:cv2.resize(cv2.imread(W+n),s)
    h=cv2.imread(W+'hair.png',-1); a=h[...,3:]/255.; hv=(h[...,:3]*a+np.array([200,0,200])*(1-a)).astype('u1')
    f=cv2.imread(W+'bfront.png'); mm=cv2.imread(W+'bmask.png',0)[...,None]/255.; fv=(f*mm+np.array([200,0,200])*(1-mm)).astype('u1')
    v=np.zeros((1050,2000,3),'u1'); v[:520,:467]=r('skin.png',(467,520)); v[525:1045,:467]=cv2.resize(hv,(467,520)); v[:1050,480:880]=cv2.resize(fv,(400,1050)); v[:1050,890:1290]=r('bfront.png',(400,1050)); v[:1040,1300:1738]=r('bback.png',(438,1040)); v[:380,1745:1993]=r('hback.png',(248,380)); cv2.imwrite(W+'v.png',v)
