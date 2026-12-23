"""Head layers from sheets 33 and 17: clean skin (hair + guide lines removed), hair cut-out, mouth parts."""
import numpy as np, cv2, sys
from PIL import Image
W="/tmp/w/"
A=cv2.imread('/tmp/h33x4.png'); L=A[:,:2300].copy(); R=A[:,2304:4604].copy()     # closed | open mouth
S17=cv2.imread('/tmp/h17x4.png')
# --- align sheet 17 -> sheet 33 on the face
def g(i): return cv2.cvtColor(i,cv2.COLOR_BGR2GRAY)
orb=cv2.SIFT_create(6000)
k1,d1=orb.detectAndCompute(cv2.resize(g(S17),None,fx=.4,fy=.4),None); k2,d2=orb.detectAndCompute(cv2.resize(g(L),None,fx=.6,fy=.6),None)
m=[a for a,b in cv2.BFMatcher().knnMatch(d1,d2,k=2) if a.distance<.75*b.distance]
p=np.float32([k1[a.queryIdx].pt for a in m])/.4; q=np.float32([k2[a.trainIdx].pt for a in m])/.6
M,inl=cv2.estimateAffinePartial2D(p,q,ransacReprojThreshold=14); print('align',len(m),inl.sum(),M)
T=cv2.warpAffine(S17,M,(L.shape[1],L.shape[0]),flags=cv2.INTER_AREA)
cv2.imwrite(W+'t17.png',T)
hsv=cv2.cvtColor(L,cv2.COLOR_BGR2HSV); b,gg,r=[L[...,i].astype(int) for i in range(3)]
hair=((b>r+28)&(b>gg+2)&(hsv[...,1]>95)).astype('u1')
# exclude irises
for (cx,cy) in ((868,1222),(1435,1222)): cv2.circle(hair,(cx,cy),95,0,-1)
hair=cv2.morphologyEx(hair,cv2.MORPH_OPEN,np.ones((5,5),'u1')); hair=cv2.morphologyEx(hair,cv2.MORPH_CLOSE,np.ones((17,17),'u1'))
cv2.imwrite(W+'hairmask.png',hair*255)
x=np.hstack([cv2.resize(L,(690,768)),cv2.resize(T,(690,768)),cv2.cvtColor(cv2.resize(hair*255,(690,768)),cv2.COLOR_GRAY2BGR)]); cv2.imwrite(W+'v.png',x)
c=T[1500:2150,700:1650]; cv2.imwrite(W+'lips.png',cv2.resize(c,None,fx=1.3,fy=1.3))
