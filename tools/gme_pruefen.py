#!/usr/bin/env python3
"""Prüft eine mit --use-patcher-sl gepackte GME byteweise gegen das Original.

  python tools/gme_pruefen.py 01_input/BUCH.gme 06_output/BUCH_fr_sl_vNN.gme

Muss mit "GESAMT PASS" enden. Dauer: bis ca. 1,5 min.
"""
import sys,struct,subprocess,json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
a,b=(Path(x).read_bytes() for x in sys.argv[1:3]); u=lambda d,o:struct.unpack_from("<I",d,o)[0]; ok=True
def chk(n,c,x=""):
    global ok; ok&=bool(c); print("PASS" if c else "FAIL",n,x)
chk("Dateigröße gleich",len(a)==len(b),f"{len(a)} / {len(b)}")
chk("Prüfsumme gültig",sum(b[:-4])&0xffffffff==u(b,len(b)-4)); chk("Prüfsumme Original gültig",sum(a[:-4])&0xffffffff==u(a,len(a)-4))
def count(d):
    t1,t2=u(d,4),u(d,0x60); first=u(d,t1); return ((t2 if t1<t2<first else first)-t1)//8
def table(d,o):
    t=u(d,o)   # beide Tabellen haben gleich viele Einträge
    return t,([struct.unpack_from("<II",d,t+8*i) for i in range(count(d))] if 0<t<len(d) else [])
T1,E1=table(a,4); T2,E2=table(a,0x60); chk("Tabelle 1 gleich",table(b,4)==(T1,E1),len(E1)); chk("Tabelle 2 gleich",table(b,0x60)==(T2,E2),len(E2))
seg=sorted(set(E1+E2)); print("verschiedene Audiobereiche",len(seg))
m=bytearray(len(a)); 
for o,l in seg: m[o:o+l]=b"\1"*l
d=[i for i in range(0,len(a),4096) if a[i:i+4096]!=b[i:i+4096]]; out=[i+j for i in d for j in range(min(4096,len(a)-i)) if a[i+j]!=b[i+j] and not m[i+j]]
out=[i for i in out if i<len(a)-4]; chk("Außerhalb der Audiobereiche nur Sprachfeld geändert",all(0x20<=i<0x60 for i in out),f"{len(out)} Bytes {[hex(i) for i in out[:12]]}")
x=a[0x1c:0x20]; key=None
o,l=E1[0] if E1 else seg[0]; key=next(k for k in range(256) if bytes(c if c in(0,0xff,k,k^0xff) else c^k for c in a[o:o+4])==b"OggS")
tr=bytes(c if c in(0,0xff,key,key^0xff) else c^key for c in range(256)); ch=[s for s in seg if a[s[0]:sum(s)]!=b[s[0]:sum(s)]]
print("Key",hex(key),"geänderte Spuren",len(ch),"unverändert",len(seg)-len(ch))
def dec(s):
    raw=b[s[0]:sum(s)].translate(tr); r=subprocess.run(["ffmpeg","-v","error","-i","pipe:0","-f","s16le","-ac","1","-ar","8000","pipe:1"],input=raw,capture_output=True); return s,raw[:4]==b"OggS",len(r.stdout)/16000,r.stderr.decode(errors="replace")[:120],r.returncode
with ThreadPoolExecutor(3) as ex: R=list(ex.map(dec,ch))
bad=[r for r in R if not r[1] or r[2]<.05 or r[4]]; err=[r for r in R if r[3]]; chk("geänderte OGGs dekodierbar",not bad,bad[:5]); print("ffmpeg-Hinweise:",len(err),err[:3]); print("GESAMT","PASS" if ok else "FAIL"); sys.exit(not ok)
