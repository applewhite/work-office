"""사무실 팀의 진짜 서버에 회사 지도를 얹어 본다: python3 map_office.py [--keep]
직원은 office_fake.py가 흉내 낸다. 고객 응대 네 직원의 지침서에 규칙이 정말 붙는지, 회사 지도의 주소가 그 서버에서 열리는지 본다."""
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")  # 윈도우 명령 창은 한글을 그냥 출력하지 못한다

HERE = Path(__file__).resolve().parent
bad = []


def ok(what, v, more=""):
    print("통과" if v else "실패", what, "" if v else str(more)[:500], flush=True)
    v or bad.append(what)


tmp = Path(tempfile.mkdtemp(prefix="co_office_"))
p = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "office_fake.py"), str(tmp), "8978"], stdout=subprocess.PIPE, stderr=open(tmp / "err.log", "w"), text=True)
try:
    port = int(p.stdout.readline().split()[1])

    def ask(path, data=None):
        q = urllib.request.Request(f"http://127.0.0.1:{port}{urllib.parse.quote(path, safe='/?=&')}", None if data is None else json.dumps(data).encode(), {"X-Office": "1", "Content-Type": "application/json"} if data is not None else {})
        try:
            r = urllib.request.urlopen(q, timeout=30)
        except urllib.error.HTTPError as e:
            r = e
        b = r.read()
        return r.status, json.loads(b) if "json" in r.headers["Content-Type"] else b
    if "--keep" in sys.argv:
        print(f"http://127.0.0.1:{port}/company", flush=True)
        time.sleep(600)
    ok("회사 지도 화면과 그 옆 파일이 열림", all(ask(x)[0] == 200 for x in ("/company", "/company/company.js", "/company/company_map.js", "/company/company.css", "/c/state", "/c/replay", "/look")))
    for path in ("blog", "video", "asset", "analysis"):
        c, r = ask(f"/c/{path}/practice", {})
        ok(f"연습 자료 넣기 {path}", c == 200, r)
    st = lambda: ask("/c/state")[1]
    ok("고객 응대의 모습을 읽음", isinstance(st()["고객 응대"].get("메일"), list) and st()["고객 응대"]["메일"], st()["고객 응대"])
    say = "받을 날은 약속하지 않고 대표에게 물어본다."
    c, r = ask("/c/office/rule", {"부서": "고객 응대", "직원": "답장 담당", "규칙": say})
    ok("뽑지 않은 직원에게는 붙이지 않고 까닭을 말함", c == 400 and "먼저 뽑아" in r["error"] and not st()["방"]["회사 전체"]["더한 규칙"], r)
    guides = ask("/setup?office=work")[1]["guides"]
    for seat in ("접수", "견적", "답장", "검증"):
        ask("/hire", {"office": "work", "seat": seat, "name": f"{seat}이", "owner": "김대표", "guide": guides[seat], "model": "gpt-6-luna", "form": ["상품", "수량"], "tools": ["read", "memo"], "main_kind": "견적 문의"})
    home = tmp / "AI사무실" / "워크컴퍼니" / "직원"
    souls = lambda: [x for x in (tmp / "hermes").rglob("SOUL.md")]

    def until(f, sec=15):
        t = time.time()
        while time.time() - t < sec and not f():
            time.sleep(0.15)
        return f()
    ready = lambda seat: next((e["type"] for e in reversed(ask("/record?office=work")[1]) if e.get("seat") == seat and not e.get("n") and e["type"] in ("hire", "edit", "ready", "trouble")), "") == "ready"
    for seat in ("접수", "견적", "답장", "검증"):
        until(lambda: ready(seat))
        before = json.loads((home / seat / "직원카드.json").read_text(encoding="utf-8"))
        c, r = ask("/c/office/rule", {"부서": "고객 응대", "직원": f"{seat} 담당", "규칙": f"{seat}: {say}"})
        until(lambda: ready(seat))
        g = (home / seat / "업무지침서.md").read_text(encoding="utf-8")
        ok(f"{seat} 담당의 지침서 끝에 규칙이 붙음", c == 200 and r["바로 적용"] and g.rstrip().endswith(f"[대표가 더한 규칙]\n- {seat}: {say}") and guides[seat].strip() in g, r)
        ok(f"{seat} 담당이 읽는 SOUL.md에도 들어감", any(f"{seat}: {say}" in x.read_text(encoding="utf-8") for x in souls()), souls())
        ok(f"{seat} 담당의 이름과 도구는 그대로", json.loads((home / seat / "직원카드.json").read_text(encoding="utf-8")) == before)
    c, r = ask("/c/office/rule", {"부서": "고객 응대", "직원": "답장 담당", "규칙": f"답장: {say}"})
    ok("같은 규칙은 두 번 붙이지 않음", c == 400 and "이미" in r["error"], r)
    ask("/c/office/rule", {"부서": "고객 응대", "직원": "답장 담당", "규칙": "둘째 규칙."})
    ok("둘째 규칙은 같은 제목 아래에", (home / "답장" / "업무지침서.md").read_text(encoding="utf-8").count("[대표가 더한 규칙]") == 1)
    c, r = ask("/c/office/rule", {"부서": "고객 응대", "직원": "답장 담당", "사무실": "내 사무실", "규칙": say})
    ok("내 사무실은 따로 봄", c == 400 and "내 사무실" in r["error"], r)
    c, r = ask("/c/office/rule", {"부서": "블로그", "직원": "없는 담당", "규칙": say})
    ok("없는 직원은 막음", c == 400, r)
    c, r = ask("/c/office/rule", {"부서": "블로그", "직원": "글쓰기 담당", "규칙": say})
    ok("아직 뽑지 않은 부서 직원은 뽑을 때 붙는 지침서에 들어감", c == 200 and not r["바로 적용"] and say in next(x["지침서"] for x in st()["자리"]["블로그"] if x["직원"] == "글쓰기 담당"), r)
    c, r = ask("/c/office/brief", {})
    ok("아침 브리핑", c == 200 and len(st()["방"]["회사 전체"]["브리핑"][0]["부서"]) >= 5, r)
finally:
    p.terminate()
    p.wait()
    err = (tmp / "err.log").read_text(encoding="utf-8")
    if "Traceback" in err:
        print(err[-1500:])
    shutil.rmtree(tmp, ignore_errors=True)
print("모두 통과" if not bad else f"실패 {len(bad)}건: {bad}")
sys.exit(bool(bad))
