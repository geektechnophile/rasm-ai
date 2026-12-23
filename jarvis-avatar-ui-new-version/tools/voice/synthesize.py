"""Render the hardcoded replies to audio with measured phoneme timings (offline, Piper).
pip install piper-tts onnx imageio-ffmpeg ; python3 synthesize.py /path/en_US-hifi_tts_92-medium.onnx"""
import json,sys,os,subprocess,re,unicodedata,warnings; warnings.filterwarnings('ignore')
import numpy as np, imageio_ffmpeg
from piper_tts import PiperVoice
from piper_tts.config import SynthesisConfig
R=os.path.dirname(os.path.abspath(__file__))+'/../..'; OUT=R+'/public/voice'; FF=imageio_ffmpeg.get_ffmpeg_exe()
V={}
def put(v,s):
    for c in s.split(): V[c]=v
put('MBP','p b m'); put('FV','f v'); put('TH','θ ð'); put('DD','t d n l ɾ ʔ'); put('SS','s z'); put('SH','ʃ ʒ tʃ dʒ'); put('KK','k g ɡ ŋ h x ɫ'); put('RR','ɹ r ɚ ɝ ɜ')
put('EE','i ɪ j eɪ ᵻ iː ʲ'); put('EH','ɛ e æ ə ɐ ʌ'); put('AA','a ɑ aɪ aʊ ɒ'); put('OH','o ɔ oʊ ɔɪ'); put('UU','u ʊ w')
missing=set()
def vis(p):
    q=''.join(c for c in p if c not in 'ˈˌː̩̃'); 
    if not q or q in '^$_ ,.!?;:-—"\'' : return 'sil'
    if q in V: return V[q]
    if q[0] in V: return V[q[0]]
    missing.add(p); return 'sil'
voice=PiperVoice.load(sys.argv[1],include_alignments=True); replies=json.load(open(R+'/src/backend/hardcoded/replies.json')); man={}; bad=[]
for r in replies:
    for i,s in enumerate(r['sentences']):
        e=s['emotion']; k=s['intensity']; ls={'excited':1-.10*k,'laughing':.95,'angry':.97,'sad':1+.18*k}.get(e,1.0)
        au=[];ph=[];t=0;sr=22050
        for c in voice.synthesize(s['text'],SynthesisConfig(length_scale=ls,noise_scale=.7),include_alignments=True):
            sr=c.sample_rate; a=c.audio_int16_array; assert c.phoneme_alignments,'voice has no alignments'
            u=t
            for p in c.phoneme_alignments: ph.append((p.phoneme,u/sr,(u+p.num_samples)/sr)); u+=p.num_samples
            au.append(a); t+=len(a); gap=int(sr*.16); au.append(np.zeros(gap,'i2')); t+=gap
        a=np.concatenate(au); id_=f"{r['id']}-{i+1}"
        # word timing from the spaces in the phoneme stream
        W=[];cur=None
        for p,x,y in ph:
            if p==' ' or p in '^$.,!?;:' : 
                if cur: W.append(cur); cur=None
                continue
            cur=[cur[0],y] if cur else [x,y]
        if cur: W.append(cur)
        words=re.findall(r"[A-Za-z']+",s['text']); exact=len(W)==len(words)
        if not exact:   # espeak joins some words: share the voiced span by letters
            bad.append((id_,len(W),len(words))); a0,b0=W[0][0],W[-1][1]; L=np.cumsum([0]+[len(w)+1 for w in words]); W=[[a0+(b0-a0)*L[j]/L[-1],a0+(b0-a0)*L[j+1]/L[-1]] for j in range(len(words))]
        vs=[]
        for p,x,y in ph:
            v=vis(p)
            if y-x<=0: continue
            if vs and vs[-1][0]==v: vs[-1][2]=round(y,3)
            else: vs.append([v,round(x,3),round(y,3)])
        raw=f'/tmp/{id_}.wav'; import wave
        with wave.open(raw,'wb') as w: w.setnchannels(1);w.setsampwidth(2);w.setframerate(sr);w.writeframes(a.tobytes())
        subprocess.run([FF,'-y','-loglevel','error','-i',raw,'-c:a','libmp3lame','-b:a','56k','-write_xing','1',f'{OUT}/{id_}.mp3'],check=True); 
        E=np.sqrt(np.array([np.mean((a[j:j+441].astype('f4')/32768)**2) for j in range(0,len(a),441)])); os.remove(raw)
        man[id_]={'duration':round(len(a)/sr,3),'visemes':vs,'words':[[w,round(x,3),round(y,3)] for w,(x,y) in zip(words,W)],'wordTiming':'measured' if exact else 'estimated'}
json.dump(man,open(R+'/src/backend/hardcoded/speech.json','w'),separators=(',',':'),ensure_ascii=False)
print(len(man),'clips',round(sum(m['duration'] for m in man.values()),1),'s; unmapped',missing,'; estimated word timing',bad)
