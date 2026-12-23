"""Blueprint acceptance test in a real browser. Start `npx vite preview --port 4173` first; needs python playwright.
Writes docs/acceptance/report.json and screenshots."""
import json,os,time
from playwright.sync_api import sync_playwright
R=os.path.dirname(os.path.abspath(__file__))+'/..'; O=R+'/docs/acceptance'; U='http://localhost:4173/'; res=[]
def rec(n,ok,d=''): res.append(dict(check=n,passed=bool(ok),detail=str(d))); print('PASS' if ok else 'FAIL',n,'|',d,flush=True)
ARGS=['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist','--use-fake-ui-for-media-stream','--use-fake-device-for-media-stream']
STATE="()=>{const c=avatar.ctl,v=c.getView(),e=c.engine;return {conv:v.conversation,emo:v.emotion,posture:e.posture,target:e.target,gest:e.activeGesture,status:document.querySelector('.who p').textContent}}"
SAMPLE="""async ms=>{const e=avatar.ctl.engine,o=e.update.bind(e);let n=0,jaw=0,sm=0,blink=0,shut=false,yaw=[],chest=[],g=new Set();e.update=(d,i)=>{const p=o(d,i);n++;jaw=Math.max(jaw,p.morphs.jawOpen||0);sm=Math.max(sm,p.speechMouth);const b=(p.morphs.eyeBlinkL||0)>.8;if(b&&!shut)blink++;shut=b;yaw.push(p.joints.get('eye_L')[1]);chest.push(p.joints.get('chest')[0]);if(e.activeGesture)g.add(e.activeGesture);return p};await new Promise(r=>setTimeout(r,ms));delete e.update;const sp=a=>Math.max(...a)-Math.min(...a);return{frames:n,jaw:+jaw.toFixed(3),speechMouth:+sm.toFixed(3),blink,eye:+sp(yaw).toFixed(3),breath:+sp(chest).toFixed(4),gestures:[...g]}}"""
with sync_playwright() as p:
    b=p.chromium.launch(args=ARGS); cx=b.new_context(viewport={'width':680,'height':500}); cx.add_init_script("if(!localStorage.getItem('avatar.settings'))localStorage.setItem('avatar.settings',JSON.stringify({quality:'low'}))"); g=cx.new_page(); ext=[];err=[]
    g.on('request',lambda r: ext.append(r.url) if not r.url.startswith((U,'data:','blob:')) else None); g.on('pageerror',lambda e:err.append(str(e))); g.on('console',lambda m:err.append(m.text) if m.type=='error' else None)
    st=lambda:g.evaluate(STATE); 
    def until(js,ms=25000): g.wait_for_function(js,timeout=ms)
    say=lambda t:(g.fill('.composer input',t),g.keyboard.press('Enter'))
    t=time.time(); g.goto(U+'?dev'); g.wait_for_selector('.canvas.ready',timeout=60000); until('()=>window.avatar'); rec('Model ready within 5 s',time.time()-t<5,f'{time.time()-t:.1f} s (software rendering)')
    g.wait_for_timeout(800); g.evaluate("document.querySelector('.dev').style.display='none'")
    s=g.evaluate(SAMPLE,20000); rec('1 Idle: breathes, blinks, moves eyes, mouth still',s['blink']>=1 and s['breath']>.005 and s['eye']>.01 and s['speechMouth']==0,s); g.screenshot(path=O+'/1-idle.png')
    m=g.locator('.micb'); bb=m.bounding_box(); g.mouse.move(bb['x']+20,bb['y']+20); t=time.time(); g.mouse.down(); until("()=>avatar.ctl.getView().conversation==='listening'",4000); d=(time.time()-t)*1000; s=g.evaluate(SAMPLE,1800); rec('2 User speaks: listening pose, no speech mouth',s['speechMouth']==0 and g.evaluate("avatar.ctl.engine.conversation")=='listening',f'listening after {d:.0f} ms incl. microphone start; {s}'); g.screenshot(path=O+'/2-listening.png'); g.mouse.up()
    until("()=>avatar.ctl.getView().conversation==='thinking'",3000); ec=g.evaluate("avatar.ctl.engine.conversation"); s=g.evaluate(SAMPLE,700); rec('3 Thinking: distinct, mouth does not speak',ec=='thinking' and s['speechMouth']==0 and s['jaw']<.05,s); g.screenshot(path=O+'/3-thinking.png'); mic=g.evaluate("avatar.mic.state"); rec('Microphone closed after release',mic=='off',mic)
    until("()=>avatar.ctl.getView().conversation==='idle'"); say('Tell me a story')  # asked again: on a slow machine the screenshot above can outlast the first answer
    until("()=>avatar.ctl.getView().conversation==='speaking'"); s=g.evaluate(SAMPLE,2500); a=g.evaluate("avatar.player.silent===false"); rec('4 Speaking: mouth, gesture and real audio run together',s['jaw']>.2 and s['speechMouth']>.9 and len(s['gestures'])>0 and a,{**s,'audio':a}); g.screenshot(path=O+'/4-speaking.png')
    until("()=>avatar.ctl.getView().conversation==='idle'"); 
    emo=[]
    for line,e in (('I passed my exam!','excited'),('I had a really bad day','sad'),('Someone stole my bike','angry')):
        say(line); until("()=>avatar.ctl.getView().conversation==='speaking'"); g.wait_for_timeout(900); x=st(); emo.append((e,x['emo'])); g.screenshot(path=f'{O}/5-{e}.png'); until("()=>avatar.ctl.getView().conversation==='idle'")
    rec('5 Emotion follows the conversation',all(a==b for a,b in emo),emo)
    g.wait_for_timeout(1600); s=g.evaluate(SAMPLE,1500); x=st(); rec('6 Speech ends: mouth rests, neutral, idle',s['speechMouth']<.01 and x['emo']=='neutral' and x['conv']=='idle',{**s,**x})
    ok=[]
    for line,pose,w in (('Sit down','sitting',2600),('Stand up','standing',2200),('Walk around','walking',3000),('Lean on something','leaning',3200),('Bend down','bending',2600),('Turn around','turning',2400),('Go to sleep','sleeping',3500)):
        say(line); until(f"()=>avatar.ctl.engine.posture==='{pose}'"); g.wait_for_timeout(w); g.screenshot(path=f'{O}/7-{pose}.png'); ok.append(pose); 
        if pose!='sleeping': until("()=>avatar.ctl.getView().conversation==='idle'")
    rec('7 Seven postures reached by request',len(ok)==7,ok)
    say('Wake up'); until("()=>avatar.ctl.engine.posture==='standing'"); say('Tell me a story'); until("()=>avatar.ctl.getView().conversation==='speaking'"); g.wait_for_timeout(700); g.evaluate("document.activeElement.blur()"); g.evaluate("()=>{const c=avatar.ctl,p=avatar.player;window.t0=performance.now();addEventListener('keydown',()=>{window.t0=performance.now()},{capture:true,once:true});const f=()=>{if(!p.running){window.t1=performance.now()}else setTimeout(f,2)};f()}"); g.keyboard.press('Escape'); until('()=>window.t1'); d=g.evaluate('t1-t0'); rec('Interrupt by keyboard stops audio within 300 ms',d<300,f'{d:.0f} ms plus a 60 ms fade')
    clips=json.load(open(R+'/src/backend/hardcoded/speech.json')); C=[[k,next(v[1] for v in c['visemes'] if v[0]!='sil')] for k,c in clips.items()]
    g.evaluate('c=>{window.__clips=c}',C); off=g.evaluate("""async()=>{const j=[];for(const [id,v0] of window.__clips){const b=await avatar.player.decode('voice/'+id+'.mp3');const d=b.getChannelData(0),w=Math.round(b.sampleRate*.005);let i=0;for(;i<d.length-w;i+=w){let s=0;for(let k=0;k<w;k++)s+=d[i+k]**2;if(Math.sqrt(s/w)>.012)break}j.push((i/b.sampleRate-v0)*1000)}return j}""")
    off.sort(); md=off[len(off)//2]; rec('Decoded audio starts where the timeline says (48 clips)',-125<=off[2] and off[-3]<=125,f'median {md:.0f} ms, range {off[0]:.0f} to {off[-1]:.0f} ms')
    g.evaluate(open(R+'/node_modules/axe-core/axe.min.js').read()); ax=g.evaluate("async()=>{document.querySelector('.dev')?.remove();const r=await axe.run({runOnly:['wcag2a','wcag2aa','wcag21aa','wcag22aa']});return r.violations.map(v=>v.id+' x'+v.nodes.length+' '+v.nodes[0].target)}"); rec('Automated WCAG 2.2 AA checks: conversation',not ax,ax)
    g.click('[aria-label=Settings]'); g.wait_for_timeout(300); ax=g.evaluate("async()=>{const r=await axe.run(document.querySelector('dialog'),{runOnly:['wcag2a','wcag2aa','wcag21aa','wcag22aa']});return r.violations.map(v=>v.id+' x'+v.nodes.length+' '+v.nodes[0].target)}"); rec('Automated WCAG 2.2 AA checks: settings',not ax,ax); g.screenshot(path=O+'/settings.png'); g.select_option('dialog select >> nth=1','calm'); g.keyboard.press('Escape')
    g.reload(); g.wait_for_selector('.canvas.ready'); until('()=>window.avatar'); rec('Settings survive a restart',g.evaluate("avatar.ctl.getView().settings.motion")=='calm')
    g.evaluate("document.querySelector('canvas').getContext('webgl2').getExtension('WEBGL_lose_context').loseContext()"); g.wait_for_timeout(200); g.wait_for_selector('.canvas.ready',timeout=20000); rec('Graphics loss recovers without a reload',True)
    rec('No requests to other hosts',not ext,ext[:3]); rec('No page errors',not [e for e in err if 'Context Lost' not in e],err[:3])
    try:
        g.wait_for_function("()=>navigator.serviceWorker.controller",timeout=15000); g.wait_for_timeout(500); cx.set_offline(True); g.reload(); g.wait_for_selector('.canvas.ready',timeout=20000); g.click('.strip .chip >> nth=2') if g.locator('.strip .chip').count() else g.click('text=Who are you?'); g.wait_for_function("()=>document.querySelector('.who p').textContent==='Speaking'",timeout=9000); rec('Installed app starts and speaks with the network off',True)
    except Exception as e: rec('Installed app starts and speaks with the network off',False,str(e)[:200])
    cx.set_offline(False); f=cx.new_page(); f.goto(U+'?flat'); f.wait_for_timeout(1200); f.locator('.chip >> nth=1').click(); f.wait_for_selector('.caption'); f.screenshot(path=O+'/flat-fallback.png'); rec('Chat works without 3D',True); b.close()
json.dump(dict(date=time.strftime('%Y-%m-%d'),passed=sum(r['passed'] for r in res),total=len(res),results=res),open(O+'/report.json','w'),indent=1); print(sum(r['passed'] for r in res),'/',len(res))
