"""직원 폴더를 만들다 늦어지거나 끊겨도 [다시 앉히기]가 되는지 본다. Hermes 없이 1초: python3 box_smoke.py"""
import importlib.util,sys,tempfile,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent;B=next(p for p in (HERE.parent/"hermes_box.py",HERE.parent/"company/hermes_box.py") if p.exists())
spec=importlib.util.spec_from_file_location("hb",B);hb=importlib.util.module_from_spec(spec);spec.loader.exec_module(hb)
t=Path(tempfile.mkdtemp());d=t/"AI사무실";calls=[]
h=hb.Hermes(t,["x"],{},t)
def mk(pid,full=True):
    p=h.profile(pid);p.mkdir(parents=True); full and (p/"SOUL.md").write_text("a")
def run(mode):
    def f(*a,timeout=0):
        calls.append(a[2]); pid=a[2]
        if h.profile(pid).exists(): raise RuntimeError("already exists")
        if mode=="늦음": mk(pid); raise subprocess.TimeoutExpired("x",1)
        if mode=="못만듦": raise RuntimeError("no")
        if mode=="도중": mk(pid,False); raise subprocess.TimeoutExpired("x",1)
        mk(pid)
    return f
bad=[];sys.stdout.reconfigure(encoding="utf-8")
def ok(n,v):print("통과" if v else "실패",n);v or bad.append(n)
h.run=run("늦음");h.ensure("a","",d,"m");ok("늦게 답해도 앉힘",(h.profile("a")/hb.MARK).exists() and not h.note("a",d).exists() and h.ours("a",d))
h.run=run("못만듦")
try:h.ensure("b","",d,"m");ok("못 만들면 알림",False)
except RuntimeError:ok("못 만들면 알림",True)
h.run=run("됨");h.ensure("b","",d,"m");ok("다시 누르면 됨",(h.profile("b")/hb.MARK).exists())
h.run=run("도중")
try:h.ensure("c","",d,"m")
except subprocess.TimeoutExpired:pass
(h.profile("c")/"SOUL.md").write_text("a");n=len(calls);h.ensure("c","",d,"m");ok("도중에 끊긴 폴더는 새로 만들지 않고 씀",len(calls)==n and h.ours("c",d))
mk("남");ok("원래 있던 남의 폴더는 우리 것이 아님",not h.ours("남",d))
try:h.ensure("남","",d,"m");ok("남의 폴더에 쓰지 않음",False)
except RuntimeError:ok("남의 폴더에 쓰지 않음",not (h.profile("남")/hb.MARK).exists())
sys.exit(1 if bad else 0)
