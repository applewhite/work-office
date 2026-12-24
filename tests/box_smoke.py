"""직원 폴더를 만들다 늦어지거나 끊겨도 [다시 앉히기]가 되는지 본다. Hermes 없이 1초: python3 box_smoke.py"""
import importlib.util,os,sys,tempfile,subprocess
from pathlib import Path
HERE=Path(__file__).resolve().parent;B=next(p for p in (*([Path(os.environ["OFFICE_DIR"])/"hermes_box.py"] if os.environ.get("OFFICE_DIR") else []),HERE.parent/"hermes_box.py",HERE.parent/"company/hermes_box.py") if p.exists())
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
except RuntimeError as e:ok("시간이 넘으면 우리말로 알리고 경로를 보이지 않음","3분" in str(e) and str(t) not in str(e))
(h.profile("c")/"SOUL.md").write_text("a");n=len(calls);h.ensure("c","",d,"m");ok("도중에 끊긴 폴더는 새로 만들지 않고 씀",len(calls)==n and h.ours("c",d))
mk("남");ok("원래 있던 남의 폴더는 우리 것이 아님",not h.ours("남",d))
try:h.ensure("남","",d,"m");ok("남의 폴더에 쓰지 않음",False)
except RuntimeError:ok("남의 폴더에 쓰지 않음",not (h.profile("남")/hb.MARK).exists())
# 시간이 지나면 딸린 프로그램이 출력을 물고 있어도 바로 돌아온다
import os,time
del h.run
w=d/"느림.py";w.write_text("import subprocess,sys,time\nif '다시' in sys.argv: print('안녕하세요');sys.exit()\nsubprocess.Popen([sys.executable,'-c','import time;time.sleep(25)'])\ntime.sleep(25)\n",encoding="utf-8")
h.command=[sys.executable,str(w)];h.env=dict(os.environ,PYTHONUTF8="1");t0=time.time()
try:h.run("x",timeout=2);ok("시간이 지나면 바로 돌아옴",False)
except subprocess.TimeoutExpired:ok("시간이 지나면 바로 돌아옴",time.time()-t0<12)
ok("제때 끝나면 답을 받음",h.run("다시").strip()=="안녕하세요")
seen=[]
def slow(*a,timeout=0):
    seen.append(1)
    if len(seen)==1: raise subprocess.TimeoutExpired("x",1)
    return "session_id: 1\n안녕하세요\n"
h.run=slow;ok("첫 인사가 늦으면 한 번 더 시킴",h.ask("a","인사",tries=2)=="안녕하세요" and len(seen)==2)
# 연결 확인: 열 때는 AI를 부르지 않고, 다른 모델로 확인할 때는 도우미 자리로 묻는다
said=[];h.data=d;h.logged_in=lambda:True;h.link="checking"
def talk(*a,timeout=0):
    if a[0]=="profile": mk(a[2]);return ""
    said.append(a[1]);return "네\n"
h.run=talk
try:h.connect("a",talk=False);ok("열 때는 로그인만 보고 AI를 부르지 않음",h.link=="ok" and not said)
except TypeError:ok("열 때는 로그인만 보고 AI를 부르지 않음",False)
h.connect("a");ok("확인을 누르면 AI에게 물음",h.link=="ok" and said==["a"])
before=(h.profile("a")/"config.yaml").read_text(encoding="utf-8");h.model="gpt-6.1-terra";h.connect("a");ok("다른 모델은 도우미 자리로 확인하고 직원 폴더는 그대로",h.link=="ok" and said[-1]=="office-helper" and "gpt-6.1-terra" in (h.profile("office-helper")/"config.yaml").read_text(encoding="utf-8") and (h.profile("a")/"config.yaml").read_text(encoding="utf-8")==before)
turn=[]
def cold(*a,timeout=0):
    turn.append(1)
    if len(turn)==1: raise RuntimeError("Gateway: unknown profile")
    return "안녕하세요\n"
h.run=cold
try:ok("켜진 Hermes가 새 직원을 아직 모르면 기다렸다 다시 물음",h.ask("a","인사")=="안녕하세요" and len(turn)==2)
except RuntimeError:ok("켜진 Hermes가 새 직원을 아직 모르면 기다렸다 다시 물음",False)
sys.exit(1 if bad else 0)
