"""Checks that head and hands never sink into the pillow or mattress, over the whole lie-down, sleep and get-up.
Needs the dev server on 5199: npx vite --port 5199. Usage: check_contact.py [glb url]"""
import sys
from playwright.sync_api import sync_playwright
glb=sys.argv[1] if len(sys.argv)>1 else '/models/jinx-full.glb'
with sync_playwright() as p:
    b=p.chromium.launch(args=['--use-gl=angle','--use-angle=swiftshader','--enable-unsafe-swiftshader','--ignore-gpu-blocklist']);pg=b.new_page(viewport={'width':300,'height':200});pg.on('pageerror',lambda e:print('E',e))
    pg.goto('http://localhost:5199/tools/character/poses.html');pg.wait_for_function('window.ready');pg.evaluate(f"load('{glb}')")
    J=[dict(posture='sleeping',t=9)]+[dict(posture='sitting',t=4,then='sleeping',tt=round(.4+i*.4,1)) for i in range(11)]+[dict(posture='sleeping',t=8,then='sitting',tt=round(.3+i*.4,1)) for i in range(9)]+[dict(posture='sitting',t=5)]
    worst=9
    for a in J:
        pg.evaluate('a=>shot(a)',a); d=pg.evaluate('depth()')
        bad={k:(v['pillow'],v['mattress']) for k,v in d.items() if min(v['pillow'],v['mattress'])<-1.5 and any(n in k for n in('face','ear','hair','hand','glove'))}; worst=min([worst]+[min(v['pillow'],v['mattress']) for k,v in d.items() if any(n in k for n in('face','ear','hair','hand','glove'))]); print(a.get('then',a['posture']),a.get('tt','settled'),'OK' if not bad else bad)
    print('deepest contact of head or hands: %.1f cm'%worst)
