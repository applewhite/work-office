"""가짜 직원으로 부서마다 처음부터 끝까지, 그리고 막혀야 할 때 막히는지 본다. python3 map_flow.py (30초쯤)"""
import base64
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.stdout.reconfigure(encoding="utf-8")  # 윈도우 명령 창은 한글을 그냥 출력하지 못한다
import map_dev
from map_fake import Fake

os.environ["WORK_OFFICE_QUIET"] = "1"
TMP = Path(tempfile.mkdtemp(prefix="map-flow-"))
bad = []


def ok(name, v, more=""):
    print("통과" if v else "실패", name, "" if v else more, flush=True)
    if not v:
        bad.append(name)


def blocked(name, f, want=""):
    try:
        f()
        ok(name, False, "막지 못함")
    except Exception as exc:
        ok(name, want in f"{exc}", f"{type(exc).__name__}: {exc}")
        return f"{exc}"


c, base = map_dev.company(TMP / "AI사무실", "mt-", TMP / "t")
R = map_dev.bring("map_departments", map_dev.CO / "departments/__init__.py").open_rooms(c)
F = Fake(c)
mod = sys.modules["work_office_rooms"]
sub = lambda n: sys.modules[f"work_office_rooms.{n}"]
P = lambda path, **a: R.post("/c/" + path, {**({"글표": next((x["글표"] for x in R.by["블로그"].state()["초안"] if x["번호"] == a["번호"]), "")} if path == "blog/approve" else {}), **a})  # 승인할 때는 화면처럼 방금 읽은 글의 표를 함께 보낸다
S = lambda: R.state(-1)


def done(room, good=True, most=60):
    end = time.time() + most
    while c.jobs.get(room, {}).get("상태") == "하는 중" and time.time() < end:
        time.sleep(0.02)
    j = c.jobs[room]
    if good and j["상태"] != "끝남":
        ok(f"{room} {j['일']}", False, j["오류"])
        try:
            print((c.data / "마지막오류.log").read_text())
        except OSError:
            pass
    return j


def give(b):
    t = None
    for i in range(0, len(b), 90000):
        t = P("upload", **({"표": t} if t else {}), 글=base64.b64encode(b[i:i + 90000]).decode())["표"]
    return t


# ── 블로그 ──
blog = R.by["블로그"]
sub("blog").opens = lambda u: "열림" if not u.endswith("/2") else "404"
blocked("직원 없이 글감 찾기", lambda: P("blog/find", 주제="시험"), "직원 뽑기")
real, was = c.h.ensure, lambda: c.staff().get("블로그/글감 담당")
c.h.ensure = lambda *a: (_ for _ in ()).throw(RuntimeError("시험: 자리를 못 만듦"))
P("blog/hire", 직원="글감 담당")
ok("자리를 못 만들면 뽑은 것으로 남지 않음", done("블로그", good=False)["상태"] == "못 함" and not was())
c.h.ensure = real
for w in ("글감 담당", "글쓰기 담당"):
    P("blog/hire", 직원=w)
    done("블로그")
c.h.ensure = lambda *a: (_ for _ in ()).throw(RuntimeError("시험: 자리를 못 만듦"))
old = was()
P("blog/hire", 직원="글감 담당", 지침서="새 지침서", 모델="gpt-6.1-terra")
ok("고치다 실패하면 앞의 지침서가 남음", done("블로그", good=False)["상태"] == "못 함" and was() == old)
c.h.ensure = real
for w in ("글감 담당", "글쓰기 담당"):
    P("blog/hire", 직원=w, 모델="gpt-6.1-terra")
    done("블로그")
ok("Terra를 고를 수 있음", was()["모델"] == "gpt-6.1-terra")
for w in ("글감 담당", "글쓰기 담당"):
    P("blog/hire", 직원=w)
    done("블로그")
ok("글감 담당의 도구는 web 하나", c.staff()["블로그/글감 담당"]["도구"] == ["web"] and c.staff()["블로그/글쓰기 담당"]["도구"] == [])
P("blog/make")
P("blog/find", 주제="시험", 출처="공식 문서\n정부 공고")
done("블로그")
s = S()["방"]["블로그"]
ok("열리지 않는 주소의 글감을 뺌", len(s["글감"]) == 2 and len(s["뺀 주소"]) == 1)
P("blog/tone", 글=["제 말투입니다.", ""])
P("blog/write", 번호=s["글감"][0]["번호"])
done("블로그")
ok("내 글이 글쓰기 담당에게 감", any("제 말투입니다." in t for _, w, t in F.asked if w == "글쓰기 담당"))
d = S()["방"]["블로그"]["초안"][0]
blocked("채울 곳이 남으면 승인 막음", lambda: P("blog/approve", 번호=d["번호"]), "채울 곳")
P("blog/edit", 번호=d["번호"], 본문=d["본문"].replace("[대표가 채울 곳: 겪은 일]", "제가 겪었습니다."))
(blog.path("초안") / "99.json").write_text('{"번호": 99, "제목": "쓰다', encoding="utf-8")
P("blog/approve", 번호=d["번호"])
d = next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == d["번호"])
ok("쓰다 만 초안이 있어도 승인됨(시험판에서 났던 고장)", d["상태"] == "승인" and S()["방"]["블로그"]["깨진 초안"] == 1)
(blog.path("초안") / "99.json").unlink()
code, body, kind = R.get(d["주소"], {})
ok("올린 글이 열리고 스크립트는 글자로만 보임", code == 200 and b"<script" not in body and "&lt;script&gt;" in body.decode() and "Content-Security-Policy" in body.decode())
pub = {p.name for p in blog.path("공개").iterdir()}
ok("공개 폴더에는 승인한 글과 모양만", pub == {"index.html", "style.css", f"post-{d['번호']}.html"}, pub)
ok("공개 폴더 밖은 열리지 않음", all(R.get(p, {})[0] != 200 for p in ("/c/site/../초안/1.json", "/c/site/%2e%2e/주제.json", "/c/file/asset/../../일한기록.jsonl")))
F.over["[대표의 말]"] = {"제목": "고친 글", "요약": "요약", "본문": "고쳤습니다."}
P("blog/practice")
w = next(x for x in S()["방"]["블로그"]["초안"] if x["연습"] and not x["채울 곳"])
P("blog/fix", 번호=w["번호"], 말="첫 문단을 짧게")
done("블로그")
F.over.clear()
ok("고쳐 달라고 하면 다시 검증까지", next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])["제목"] == "고친 글")
F.over["소제목 세 개"] = ["이것은 JSON이 아닙니다", "여전히 아님"]
P("blog/write", 번호=S()["방"]["블로그"]["글감"][0]["번호"])
ok("JSON이 아닌 답이 되풀이되면 까닭을 알리고 멈춤", "답을 읽지 못했습니다" in done("블로그", False)["오류"])
F.over.clear()
F.over["고칠 것은 사실"] = {"통과": False, "고칠 것": [{"글의 문장": "x", "문제": "y", "자료에는": "z"}]}
P("blog/write", 번호=S()["방"]["블로그"]["글감"][0]["번호"])
done("블로그")
F.over.clear()
ok("검증을 세 번 못 넘으면 대표가 볼 것", S()["방"]["블로그"]["초안"][0]["상태"] == "대표가 볼 것" and len(S()["방"]["블로그"]["초안"][0]["검증"]) == 3)
F.wait = 0.6
P("blog/write", 번호=S()["방"]["블로그"]["글감"][0]["번호"])
n = len(S()["방"]["블로그"]["초안"])
time.sleep(0.2)
blocked("같은 부서에 겹쳐 시키기", lambda: P("blog/write", 번호=1), "끝나면")
P("office/halt", 멈춤=True)
j = done("블로그", False)
F.wait = 0
ok("도중에 모두 멈추면 초안을 남기지 않음", j["상태"] == "멈춤" and len(S()["방"]["블로그"]["초안"]) == n)
blocked("멈춘 동안 새 일", lambda: P("blog/write", 번호=1), "멈춘")
blocked("멈춘 동안 승인", lambda: P("blog/approve", 번호=w["번호"]), "멈춘")
P("office/halt", 멈춤=False)
c.keys.put("Cloudflare", {"프로젝트 이름": "work-company-blog"})
sub("blog").tool = lambda name: "/fake/npx"
cmd = blog.command("work-company-blog")
conf = json.loads((blog.path("올리기") / "wrangler.json").read_text(encoding="utf-8"))
ok("올리는 명령과 설정", cmd == ["/fake/npx", "--yes", "wrangler", "deploy", "--config", "wrangler.json"] and conf["assets"]["directory"] == "인터넷" and conf["name"] == "work-company-blog", cmd)
blocked("이상한 프로젝트 이름", lambda: blog.command("a; rm -rf /"), "영어 소문자")
real, said = sub("blog").subprocess.run, {}


class Ran:
    returncode, stdout, stderr = 0, "Uploaded work-company-blog\n  https://work-company-blog.me.workers.dev\n", ""


sub("blog").subprocess.run = lambda *a, **k: said.update(a=a, k=k) or Ran
P("blog/pull", 번호=d["번호"])
w = next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == d["번호"])
ok("내 컴퓨터에만 올린 글을 내림", w["상태"] == "승인 기다림" and not w["인터넷에 남음"] and not said and not (blog.path("공개") / f"post-{d['번호']}.html").exists(), w["상태"])
P("blog/approve", 번호=w["번호"])
done("블로그")
x = next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])
ok("올린 주소를 찾아 적음(진짜로 올리지는 않음)", x["주소"] == f"https://work-company-blog.me.workers.dev/post-{w['번호']}" and x["어디"] == "인터넷", x["주소"])
Ran.returncode, Ran.stderr = 1, "You are not authenticated. Please run `wrangler login`."
P("blog/again", 번호=w["번호"])
ok("로그인이 안 됐으면 쉬운 말로 알림", "로그인돼 있지 않아" in done("블로그", False)["오류"])
ok("다시 올리다 막혀도 인터넷에 있는 글은 그대로 인터넷에 있다고 적음", next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])["어디"] == "인터넷")
# 글 내리기: 먼저 막히고, 다시 눌러 내려간다
P("blog/pull", 번호=w["번호"])
j, x = done("블로그", False), next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])
ok("내리다 막히면 인터넷에 남아 있다고 알림", "아직 남아" in j["오류"] and x["상태"] != "승인" and x["인터넷에 남음"] and not x["주소"], j["오류"])
ok("내린 글은 공개 폴더에서 빠짐", not (blog.path("공개") / f"post-{w['번호']}.html").exists())
blocked("인터넷에 남은 글은 치우지 못함", lambda: P("blog/drop", 번호=w["번호"]), "다시 내리기")
Ran.returncode, Ran.stderr = 0, ""
P("blog/pull", 번호=w["번호"])
done("블로그")
x = next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])
ok("다시 누르면 인터넷에서도 내려감", not x["인터넷에 남음"] and x["상태"] in ("승인 기다림", "대표가 볼 것"))
blocked("올리지 않은 글 내리기", lambda: P("blog/pull", 번호=w["번호"]), "올린 글이 아닙니다")
conf = json.loads((blog.path("올리기") / "wrangler.json").read_text(encoding="utf-8"))
ok("옛 버전 주소를 꺼 둠", conf["preview_urls"] is False and conf["workers_dev"] is True)
# 연습 글은 연결돼 있어도 공개 폴더와 인터넷에 가지 않는다
P("blog/practice")
e = next(x for x in S()["방"]["블로그"]["초안"] if x["연습"] and x["상태"] != "승인")
for hole in e["채울 곳"]:
    e["본문"] = e["본문"].replace(hole, "겪은 일입니다.")
P("blog/edit", 번호=e["번호"], 본문=e["본문"])
said.clear()
r = P("blog/approve", 번호=e["번호"])
e2 = next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == e["번호"])
ok("연습 글은 승인해도 인터넷에 올리지 않음", r["연습"] and not r["인터넷"] and not said and e2["어디"] == "내 컴퓨터", r)
ok("연습 글은 공개 폴더에 들어가지 않음", not (blog.path("공개") / f"post-{e['번호']}.html").exists() and e["제목"] not in (blog.path("공개") / "index.html").read_text(encoding="utf-8"))
ok("연습 글도 내 컴퓨터에서는 열림", R.get(e2["주소"], {})[0] == 200 and e["제목"] in R.get("/c/site/연습/index.html", {})[1].decode() and R.get("/c/site/연습/../../주제.json", {})[0] != 200, e2["주소"])
blocked("연습 글을 인터넷에 다시 올리기", lambda: P("blog/again", 번호=e["번호"]), "연습 글은")
P("blog/pull", 번호=e["번호"])
ok("연습 글을 내리면 목록에서 빠짐", e["제목"] not in R.get("/c/site/연습/index.html", {})[1].decode())
# 적은 주소와 다른 곳에 올라가면 알린다
c.keys.put("Cloudflare", {"블로그 주소": "work-company-blog.other.workers.dev"})
P("blog/approve", 번호=w["번호"])
j, x = done("블로그", False), next(x for x in S()["방"]["블로그"]["초안"] if x["번호"] == w["번호"])
ok("적은 주소와 다르면 알림", "아닌 곳에 올라갔습니다" in j["오류"] and x["다른 주소"] and x["어디"] == "인터넷", j)
sub("blog").subprocess.run = real
c.keys.drop("Cloudflare")

# ── 설정의 Cloudflare 카드 ──
K = map_dev.bring("map_keys_page", map_dev.CO / "connect/keys_page.py")
K.find_npx = lambda: "/fake/npx"
kp, asked = K.KeysPage(c, None, None, None, ""), []
ME = {"loggedIn": True, "authType": "OAuth Token", "email": "workcompany@example.com", "accounts": [{"name": "Workcompany@example.com's Account", "id": "a" * 32}]}


def fake_run(cmd, **k):
    asked.append(cmd[3:])
    code, out_, err = fake_run.now[cmd[3]]
    return type("Done", (), {"returncode": code, "stdout": out_, "stderr": err})


real_run, K.subprocess.run = K.subprocess.run, fake_run
kp.state = lambda: {"본 것": kp.rows, "확인": kp.cloud}
fake_run.now = {"whoami": (1, '{\n  "loggedIn": false\n}', "")}
ok("로그인하지 않았으면 로그인하라고 함", "로그인하지 않았습니다" in kp.post("Cloudflare", {"do": "시험하기"})["말"] and kp.cloud == "로그인 필요")
kp.post("Cloudflare", {"do": "넣기", "값": {"프로젝트 이름": "https://my-blog.kim.workers.dev/post-3"}})
ok("블로그 주소를 통째로 넣어도 이름을 가려냄", c.keys.get("Cloudflare") == {"프로젝트 이름": "my-blog", "블로그 주소": "my-blog.kim.workers.dev"}, c.keys.get("Cloudflare"))
fake_run.now = {"whoami": (0, json.dumps(ME, indent=2), ""), "deployments": (0, "[]", "")}
r = kp.post("Cloudflare", {"do": "시험하기"})
t = json.dumps(r, ensure_ascii=False)
ok("연결 확인에 계정, 프로젝트, 주소가 보임", dict(r["본 것"]) == {"로그인한 계정": "Wo●●●", "로그인한 메일": "wo●●●", "올라갈 프로젝트": "my-blog (이 계정에 있음)", "내가 적은 주소": "https://my-blog.kim.workers.dev (올린 뒤에 실제 주소와 같은지 봅니다)"}, t)
ok("계정 이름과 메일은 앞 두 글자만", "orkcompany" not in t and "example.com" not in t and "a" * 32 not in t)
fake_run.now["deployments"] = (1, "", "This Worker does not exist on your account. [code: 10007]")
r = kp.post("Cloudflare", {"do": "시험하기"})
ok("이 계정에 없는 이름이면 새 블로그가 생긴다고 알림", "새 블로그가 생깁니다" in r["말"] and "없음" in dict(r["본 것"])["올라갈 프로젝트"])
ok("올리는 명령은 부르지 않음", all(x[0] in ("whoami", "deployments") for x in asked), asked)
kp.post("Cloudflare", {"do": "넣기", "값": {"프로젝트 이름": "other-blog"}})
ok("이름만 바꾸면 옛 주소를 지움", c.keys.get("Cloudflare") == {"프로젝트 이름": "other-blog"} and kp.rows == [])
K.subprocess.run = real_run
c.keys.drop("Cloudflare")
set_ = blog.path("내블로그", "블로그설정.json")
set_.write_text('{"이름": "<b>내 일지</b>", "대표 색": "red;}</style><script>", ', encoding="utf-8")
blocked("깨진 설정 파일", lambda: P("blog/folder"), "블로그설정.json")
set_.write_text('{"이름": "<b>내 일지</b>", "대표 색": "red;}</style><script>"}', encoding="utf-8")
page = R.get("/c/site/index.html", {})[1].decode()
ok("설정의 이상한 색과 태그를 걸러 냄", "&lt;b&gt;내 일지" in page and "<script" not in page and "#244AFF" in page)
opens = sub("common").opens
ok("이 컴퓨터 안의 주소는 출처로 열지 않음", opens("http://127.0.0.1:1/") != "열림" and opens("file:///etc/passwd") != "열림" and opens("http://localhost/") != "열림")

# ── 영상 ──
if shutil.which("ffmpeg"):
    v = sub("video")
    film = sub("film")
    P("video/practice")
    ok("연습 자료를 넣으면 대본만 있고 화면은 아직 없음", not S()["방"]["영상"]["영상"][0].get("화면"))
    P("video/scenes", 번호=S()["방"]["영상"]["영상"][0]["번호"])
    d = S()["방"]["영상"]["영상"][0]
    ok("장면마다 고를 그림이 둘 이상", all(len(k) >= 2 for k in d["고를 수 있는 그림"]))
    P("video/pick", 번호=d["번호"], 장면=0, 종류="숫자")
    ok("고른 그림이 문장의 숫자와 같음", S()["방"]["영상"]["영상"][0]["화면"][0]["값"] == 16)
    blocked("고를 수 없는 그림", lambda: P("video/pick", 번호=d["번호"], 장면=0, 종류="달력"), "고를 수 없는")
    ok("글에 없는 숫자를 프로그램이 짚음", any("글에 없는 숫자" in b for b in v.faults({"장면": [{"말": "문의가 99건 왔습니다.", "그림": {"종류": "숫자", "값": 99, "이름": "문의"}}] * 5}, {"제목": "", "본문": "문의 42건"})))
    P("video/voice", 번호=d["번호"], 종류="연습 소리", 속도=1, 배경=True)
    done("영상")
    z = S()["방"]["영상"]["영상"][0]["소리"]
    guess = film.guess([x["말"] for x in d["장면"]])
    ok("문장 사이를 찾아 시각을 맞춤", z["맞음"] and len(z["시각"]) == 6, z)
    raw = (v.film.Path(R.by["영상"].path(f"영상{d['번호']}")) / "원본소리.wav").read_bytes()
    P("video/voice", 번호=d["번호"], 종류="받은 mp3", 이름="../../나쁜.wav", 속도=1.5, 파일=give(raw))
    done("영상")
    z2 = S()["방"]["영상"]["영상"][0]["소리"]
    ok("1.5배면 그만큼 짧아짐", abs((z["초"] - 1.3) / 1.5 - (z2["초"] - 1.3)) < 0.1 and z2["맞음"], (z["초"], z2["초"]))
    ok("올린 파일 이름은 쓰지 않음", {p.name for p in R.by["영상"].path(f"영상{d['번호']}").iterdir()} <= {"원본소리.wav", "소리.wav", "배경소리.wav"})
    blocked("소리 파일이 아닌 것", lambda: P("video/voice", 번호=d["번호"], 이름="a.exe", 파일=give(b"MZ")), "mp3")
    P("video/voice", 번호=d["번호"], 이름="a.mp3", 파일=give(b"not a sound"))
    ok("깨진 소리 파일", "읽지 못했습니다" in done("영상", False)["오류"], c.jobs["영상"]["오류"])
    blocked("영상 없이 검증", lambda: P("video/check", 번호=d["번호"]), "영상 뽑기")
    st = P("video/stats", 이름="표.csv", 파일=give("동영상 제목,조회수\nA,10\nB,30\n".encode("cp949")))
    ok("조회 표를 많이 본 순서로", [x["제목"] for x in S()["방"]["영상"]["조회 표"]["줄"]] == ["B", "A"])
    zb = io.BytesIO()
    with zipfile.ZipFile(zb, "w") as zf:
        zf.writestr("차트 데이터.csv", "날짜,값\n")
        zf.writestr("표 데이터.csv", "콘텐츠,동영상 제목,조회수\n합계,,40\nx,A,40\n")
    P("video/stats", 이름="표.zip", 파일=give(zb.getvalue()))
    ok("스튜디오의 압축 파일도 읽음", S()["방"]["영상"]["조회 표"]["줄"] == [{"제목": "A", "조회수": "40"}], S()["방"]["영상"]["조회 표"]["줄"])
    F.over["영상 대본으로 바꿔"] = {"제목": "x", "장면": [{"말": "없는 숫자 777건입니다.", "그림": {}, "낱말": []}] * 5}
    P("video/hire", 직원="영상 담당")
    done("영상")
    P("video/script", 글=w["번호"])
    done("영상")
    F.over.clear()
    ok("없는 숫자가 든 대본은 돌려보냄", S()["방"]["영상"]["영상"][0]["대본 검증"][0]["누가"] == "프로그램" and len(S()["방"]["영상"]["영상"][0]["대본 검증"]) > 1)
else:
    print("건너뜀 영상(FFmpeg 없음)")

# ── 자산관리 ──
A = sub("asset")
P("asset/practice")
t = S()["방"]["자산관리"]["거래"]
ok("이름과 계좌번호를 버림", set(t["버린 항목"]) == {"잔액", "거래자명", "계좌번호"} and "홍연습" not in (R.by["자산관리"].path("거래.json")).read_text(encoding="utf-8"), t["버린 항목"])
P("asset/sort")
done("자산관리")
sent = next(x for _, w, x in F.asked if "가게 이름을 보고" in x)
ok("AI에게 간 것은 가게 이름뿐", "김연습" not in sent and not re.search(r"\d{2},\d{3}|2026-", sent), sent[-300:])
f = S()["방"]["자산관리"]["흐름"]
tx = json.loads((R.by["자산관리"].path("거래.json")).read_text(encoding="utf-8"))["거래"]
truth = json.loads((map_dev.HERE / "map_가게정답.json").read_text(encoding="utf-8"))
ok("지출 합이 맞음", all(m["지출"] == sum(x["나간 돈"] for x in tx if x["날짜"][:7] == m["달"] and truth.get(x["가게"]) not in (None, "수입", "이체")) for m in f["달"]))
P("asset/move", 가게="HB페이 결제", 분류="쇼핑")
ok("대표가 분류를 고침", any(x["가게"] == "HB페이 결제" and x["분류"] == "쇼핑" for x in S()["방"]["자산관리"]["가게"]))
P("asset/import", 이름="카드.csv", 파일=give("이용일,이용카드,가맹점명,이용금액\n2026.12.01,본인 1234,행복분식,\"12,000\"\n2026.12.03,본인 1234,별빛커피,-4500\n".encode("cp949")))
t2 = S()["방"]["자산관리"]["거래"]
ok("카드사 표도 읽음", t2["건"] == 2 and t2["버린 항목"] == ["이용카드"] and t2["보기"][1]["들어온 돈"] == 4500, t2)
blocked("표가 아닌 파일", lambda: P("asset/import", 이름="a.csv", 파일=give(b"\x89PNG\x00\x00")), "")
blocked("실제 거래는 한 번 더 눌러야 바뀜", lambda: P("asset/practice"), "한 번 더 눌러")
P("asset/practice", 바꾸기=True)
P("asset/sort")
done("자산관리")
P("asset/practice_balance")
P("asset/rules", 말="한 종목이 30퍼센트를 넘으면 불안해. 현금은 넉넉히 들고 있자. 10퍼센트 넘게 손해 난 게 있으면 다시 볼래. 종목은 여덟 개까지만.")
done("자산관리")
p = S()["방"]["자산관리"]["원칙"]
ok("숫자가 없는 원칙은 되물음", p["초안"] == {"한 종목 최대 비중": 30, "손실 점검 기준": 10, "최대 종목 수": 8} and [x["규칙"] for x in p["되물을 것"]] == ["현금 최소 비중"], p)
blocked("되물은 것에 답하지 않고 저장", lambda: P("asset/keep", 규칙=p["초안"]), "현금 최소 비중")
F.over["네 가지 규칙으로"] = {"규칙": {"한 종목 최대 비중": 20, "현금 최소 비중": 10}, "되물을 것": []}
P("asset/rules", 말="한 종목에 몰리지 않게 해 줘. 현금은 10퍼센트.")
done("자산관리")
F.over.clear()
p = S()["방"]["자산관리"]["원칙"]
ok("대표가 말하지 않은 숫자는 받지 않음", p["초안"] == {"현금 최소 비중": 10} and p["되물을 것"][0]["규칙"] == "한 종목 최대 비중", p)
F.over["네 가지 규칙으로"] = {"규칙": {"한 종목 최대 비중": 30, "현금 최소 비중": 10, "최대 종목 수": 8}, "되물을 것": []}
P("asset/rules", 말="한 종목이 전체의 30퍼센트를 넘으면 불안해.\n현금은 넉넉히 들고 있자.\n10퍼센트 넘게 손해 난 게 있으면 왜 샀는지 다시 볼래.\n종목은 여덟 개까지만.")
done("자산관리")
F.over.clear()
p = S()["방"]["자산관리"]["원칙"]
ok("손실 기준의 10이 현금 비중에 들어가면 잡음", p["초안"] == {"한 종목 최대 비중": 30, "최대 종목 수": 8} and p["되물을 것"][0]["규칙"] == "현금 최소 비중" and "손실 점검 기준" in p["되물을 것"][0]["물음"], p)
ok("규칙마다 어느 말에서 왔는지 적음", p["나온 말"]["최대 종목 수"].startswith("종목은 여덟"), p["나온 말"])
C_, L_, H_, N_ = "현금 최소 비중", "손실 점검 기준", "한 종목 최대 비중", "최대 종목 수"
for say, want in {"한 종목은 30%까지만 담고 현금은 10% 남긴다. 10% 떨어지면 다시 보고 종목은 8개까지": [(H_, 30), (C_, 10), (L_, 10), (N_, 8)], "현금 10% 손실 7.5% 한 종목 30%": [(C_, 10), (L_, 7.5), (H_, 30)], "한 종목이 10% 넘게 떨어지면 확인. 종목 수 8": [(L_, 10), (N_, 8)],
                  "현금이 10% 밑으로 떨어지면 알려 줘": [(C_, 10)], "1,000만원으로 시작. 손실이 나면 12%에서 다시 본다": [(L_, 12)], "한 종목에 절반 넘게 넣지 않기. 한 달에 한 번 본다": [(H_, 50)], "10% 손해, 20% 현금": [(L_, 10), (C_, 20)]}.items():
    got = [(x["규칙"], x["값"]) for x in A.said_where(say)]
    ok(f"숫자의 자리: {say[:22]}", got == want, got)
P("asset/keep", 규칙={"한 종목 최대 비중": "30", "현금 최소 비중": "10", "손실 점검 기준": "10", "최대 종목 수": "8"})
P("asset/check")
ok("원칙을 벗어난 것 두 건", len(S()["방"]["자산관리"]["알림"]["알림"]) == 2, S()["방"]["자산관리"]["알림"])
P("asset/trial")
for r in S()["방"]["자산관리"]["알림 시험"]["결과"]:
    ok("알림 시험 " + r["계좌"], r["맞음"] and bool(r["알림"]) == ("어긴" in r["계좌"] or "9개" in r["계좌"]), r)
ok("종목이 딱 8개와 9개인 계좌를 시험함", [len(r["종목"]) for r in S()["방"]["자산관리"]["알림 시험"]["결과"]][2:] == [8, 9])
import itertools
wrong = [(q, r["계좌"], r["알림"]) for q in ({"한 종목 최대 비중": a, "현금 최소 비중": b, "손실 점검 기준": d_, "최대 종목 수": n} for a, b, d_, n in itertools.product((None, 5, 10, 30, 33, 50, 100), (None, 0, 5, 10, 25, 90), (None, 0, 10, 7.5), (None, 1, 3, 8, 20))) if any(v is not None for v in q.values()) for r in A.trial({k: v for k, v in q.items() if v is not None}) if not r["맞음"]]
ok("원칙의 숫자를 바꿔도 알림 시험이 맞음", not wrong, f"{len(wrong)}건 {wrong[:3]}")
ok("30.04%는 넘은 것으로 봄", len(A.judge({"현금": 6996, "종목": [{"이름": "a", "평가금액": 3004, "수익률": 0}]}, {"한 종목 최대 비중": 30})) == 1 and "30.04%" in A.judge({"현금": 6996, "종목": [{"이름": "a", "평가금액": 3004, "수익률": 0}]}, {"한 종목 최대 비중": 30})[0]["글"])
P("asset/seen_total", 합계="9,999,000")
blocked("증권사 합계와 다르면 알림 멈춤", lambda: P("asset/check"), "알림을 멈췄습니다")
P("asset/seen_total", 합계="10,000,000")
P("asset/report")
done("자산관리")
r = S()["방"]["자산관리"]["보고서"][0]
doc = R.get(f"/c/file/asset/{r['파일']}", {})[1].decode()
ok("보고서에 거래의 기준일과 잔고 시각이 보임", "거래: 2026-12-23까지" in doc and re.search(r"잔고: \d{4}-\d\d-\d\d \d\d:\d\d에 연습용 잔고", doc) and len(r["기준"]) == 2, r["기준"])
q = next(x for _, w, x in F.asked if "주간 자산 보고서 맨 위에" in x)
ok("보고서 설명을 부탁할 때 금액을 보내지 않음", not re.search(r"\d{1,3},\d{3}", q), q)
ok("보고서의 숫자는 프로그램이 넣음", "{{" not in r["설명"] and re.search(r"[\d,]+원입니다", r["설명"]) and R.get(f"/c/file/asset/{r['파일']}", {})[0] == 200, r["설명"])
F.over["주간 자산 보고서 맨 위에"] = "지금 가상전자를 매수하세요. 지출은 5원입니다."
P("asset/report")
done("자산관리")
F.over.clear()
ok("권하는 말이 든 설명은 버림", "매수" not in S()["방"]["자산관리"]["보고서"][0]["설명"])

hit = []


class FakeBroker(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, o, code=200, **h):
        b = json.dumps(o).encode()
        self.send_response(code)
        for k, v in {"Content-Length": str(len(b)), **h}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b)
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["content-length"])))
        hit.append(self.path)
        if b["appkey"] == "WRONGKEY123":
            return self.out({"error_description": "유효하지 않은 AppKey입니다. WRONGKEY123"}, 403)
        self.out({"access_token": "TOKENVALUE", "expires_in": 86400})
    def do_GET(self):
        u = urlparse(self.path)
        hit.append(u.path + self.headers.get("tr_cont", ""))
        q = parse_qs(u.query)
        two = q.get("CTX_AREA_FK100", [""])[0] == "NEXT"
        o = [{"pdno": "000001", "prdt_name": "가상전자", "hldg_qty": "5", "evlu_amt": "2100000", "pchs_amt": "2000000"}] * 2 if not two else [{"pdno": "000002", "prdt_name": "가상바이오", "hldg_qty": "1", "evlu_amt": "900000", "pchs_amt": "1000000"}, {"pdno": "000003", "prdt_name": "다 판 종목", "hldg_qty": "0", "evlu_amt": "0", "pchs_amt": "0"}]
        self.out({"rt_cd": "0", "msg1": "정상", "output1": o, "output2": [{"dnca_tot_amt": "2000000", "prvs_rcdl_excc_amt": "1900000", "tot_evlu_amt": str(self.server.sum)}], "ctx_area_fk100": "NEXT", "ctx_area_nk100": "NEXT"}, **{"tr_cont": "" if two else "M"})


sv = HTTPServer(("127.0.0.1", 0), FakeBroker)
sv.sum = 7000000
threading.Thread(target=sv.serve_forever, daemon=True).start()
blocked("열쇠 없이 잔고 불러오기", lambda: P("asset/balance"), "연습용 잔고로 하기")
c.keys.put("모의계좌", {"계좌번호": "50001234-01", "앱키": "GOODKEY12345", "시크릿": "SECRETVALUE999"})
B = A.Broker(c.keys.get("모의계좌"), TMP / "tok.json", "https://openapi.koreainvestment.com:9443")
blocked("실전 서버", lambda: B.call("/oauth2/tokenP"), "모의투자 서버가 아니라")
B = A.Broker(c.keys.get("모의계좌"), TMP / "tok.json")
blocked("주문 주소", lambda: B.call("/uapi/domestic-stock/v1/trading/order-cash", body={}), "막았습니다")
code_ = "".join(p.read_text(encoding="utf-8") for p in (map_dev.CO / "departments").glob("*.py"))
ok("주문과 실전 서버 주소가 코드에 없음", not re.search(r"order-cash|order-rvsecncl|openapi\.koreainvestment|:9443|TTTC\d|VTTC08", code_))
os.environ["WORK_OFFICE_TEST_BROKER"] = f"http://127.0.0.1:{sv.server_port}"
P("asset/balance")
done("자산관리")
b = S()["방"]["자산관리"]["잔고"]
ok("두 쪽짜리 잔고를 종목마다 합침", b["더한 값"] == 7000000 and len(b["종목"]) == 2 and b["종목"][0]["평가금액"] == 4200000 and not S()["방"]["자산관리"]["멈춘 까닭"], b)
P("asset/balance")
done("자산관리")
ok("허락은 하루 동안 다시 씀", hit.count("/oauth2/tokenP") == 1, hit)
sv.sum = 7100000
P("asset/balance")
done("자산관리")
blocked("증권사가 준 합계와 다르면 멈춤", lambda: P("asset/check"), "멈췄습니다")
c.keys.put("모의계좌", {"앱키": "WRONGKEY123"})
P("asset/balance")
e = done("자산관리", False)["오류"]
ok("거절 이유를 알리되 열쇠는 가림", "거절했습니다(403)" in e and "WRONGKEY123" not in e and "●●●●" in e, e)
allsaid = json.dumps(S(), ensure_ascii=False) + "".join(p.read_text(encoding="utf-8", errors="replace") for p in c.data.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".log", ".html"))
ok("열쇠와 허락이 화면·기록·결과 파일에 없음", not any(k in allsaid + str([x[2] for x in F.asked]) for k in ("GOODKEY12345", "SECRETVALUE999", "TOKENVALUE", "WRONGKEY123")))

# ── 기업분석 ──
an = R.by["기업분석"]
blocked("숫자표 없이 보고서", lambda: P("analysis/write"), "연습 자료로 하기")
P("analysis/practice")
# 반올림은 표에 든 원래 금액에서 decimal로 따로 셈해 견준다. 프로그램의 함수를 쓰지 않는다
D = lambda a, b=1: (Decimal(a) / Decimal(b)).quantize(Decimal("0.1"), ROUND_HALF_UP)
raw = json.loads(an.path("숫자표.json").read_text(encoding="utf-8"))
mineF, T5, want5 = sub("analysis").facts(raw), raw["표"], {}
for k, r in T5.items():
    for y, v in r.items():
        want5[f"{k}@{y}"] = D(v["값"], 10 ** 8)
        q = r.get(str(int(y) - 1))
        if q and k in ("매출", "영업이익", "순이익"):
            want5[f"{k}증가율@{y}"] = D((v["값"] - q["값"]) * 100, q["값"])
        n = {"매출총이익": "매출총이익률", "영업이익": "영업이익률", "순이익": "순이익률", "연구개발비": "연구개발비비중"}.get(k)
        if n:
            want5[f"{n}@{y}"] = D(v["값"] * 100, T5["매출"][y]["값"])
bare = lambda a: Decimal(re.sub(r"[^\d.-]", "", a))
diff = {k: (mineF.get(k, {}).get("값"), str(v)) for k, v in want5.items() if k not in mineF or bare(mineF[k]["값"]) != v}
ok("표의 숫자와 비율이 보통 반올림(5는 올림)과 같음", not diff and set(mineF) == set(want5), diff)
ok("383,285백만은 3,832.9억, 391,035백만은 3,910.4억", mineF["매출@2023"]["값"].startswith("3,832.9") and mineF["매출@2024"]["값"].startswith("3,910.4"), mineF["매출@2023"])
half = sub("common").half
ok("딱 5인 자리와 음수", [half(x, y) for x, y in ((25, 100), (35, 100), (-25, 100), (-5, 100), (-4, 100), (1005, 1000), (2.675, 1))] == [0.3, 0.4, -0.3, -0.1, 0.0, 1.0, 2.7] and str(half(-4, 100)) == "0.0" and all(Decimal(str(half(a, b))) == D(a, b) for a in range(-400, 400, 7) for b in (3, 8, 20, 40, 160)))
for w in ("조사 담당", "분석 담당"):
    P("analysis/hire", 직원=w)
    done("기업분석")
P("analysis/write")
done("기업분석")
html_ = R.get("/c/file/analysis/report1.html", {})[1].decode()
ok("보고서 숫자마다 출처", html_.count("<sup><a href='#s") >= 12 and "4,788.3 억 달러</b>" in html_ and "sec.gov/Archives" in html_ and "</sup>이고" in html_ and "{{" not in html_)
line_ = "\n".join(f"{k}: {v['값']}" for k, v in mineF.items())
rows_ = {(x["이름"], y): v for x in S()["방"]["기업분석"]["숫자표"]["줄"] for y, v in zip(S()["방"]["기업분석"]["숫자표"]["해"], x["값"])}
ok("화면의 표, 보고서의 표, 직원이 받는 표가 같은 숫자", all(v == mineF[f"{k}@{y}"]["값"] for (k, y), v in rows_.items() if v != "-") and all(f"<td>{re.sub(' 억.*', '', v)}<sup>" in html_ for v in rows_.values() if v != "-") and sum(line_ in t for _, w, t in F.asked if w in ("조사 담당", "분석 담당")) >= 2)
ok("숫자 뒤의 조사", sub("common").fill("{{a}}으로 {{b}}로 {{a}}은 {{c}}이", {"a": "3 억 달러", "b": "5 억 원", "c": "12%"}) == "3 억 달러로 5 억 원으로 3 억 달러는 12%가")
F.over["보고서를 써 주세요"] = [{"제목": "t", "한 줄 요약": "매출 100억 원, 매수 의견", "절": [{"소제목": "a", "글": "{{없는것@2026}}"}]}]
P("analysis/write")
ok("직접 쓴 숫자와 의견이 남으면 저장하지 않음", "저장하지 않았습니다" in done("기업분석", False)["오류"])
F.over["보고서를 써 주세요"] = [{"제목": "t", "한 줄 요약": "s", "절": [{"소제목": "a", "글": "매출은 {{매출@2024}}년부터 늘었습니다."}]}]
P("analysis/write")
ok("이름표를 연도 자리에 쓰면 저장하지 않음", "연도 자리" in done("기업분석", False)["오류"])
F.over.clear()
P("office/link", 길="기업분석→블로그", 켬=True)
ok("검증 전에는 넘기지 않음", not S()["방"]["회사 전체"]["넘긴 기록"])
P("analysis/check")
done("기업분석")
got_ = [t for _, w, t in F.asked if w == "검증 담당" and "숫자표와 보고서를" in t][-1].split("[보고서]")
ok("검증 담당이 받는 표와 보고서도 같은 숫자", line_ in got_[0] and all(any(n == bare(v["값"]) for v in mineF.values()) for n in map(bare, re.findall(r"-?[\d,]+\.\d+(?= 억|%)", got_[1]))), got_[1])
time.sleep(0.1)
done("블로그")
h = S()["방"]["회사 전체"]["넘긴 기록"]
ok("검증을 통과한 숫자가 블로그 글감으로 감", h and h[0]["넘긴 것"] and S()["방"]["블로그"]["글감"][0].get("넘겨받음") == "기업분석", h)
P("office/link_trial")
h = S()["방"]["회사 전체"]["넘긴 기록"][0]
ok("시세와 대조 안 한 숫자는 막음", len(h["막은 것"]) == 3 and len(h["넘긴 것"]) == 1, h)
P("analysis/trap")
done("기업분석")
z = S()["방"]["기업분석"]["숫자 시험"][-1]
ok("틀린 숫자 다섯 개 시험", len(z["바꾼 것"]) == 5 and all(x["찾음"] for x in z["바꾼 것"]) and all(x["맞는 숫자"] != x["바꾼 숫자"] for x in z["바꾼 것"]), z)
F.over["숫자표와 보고서를"] = {"틀린 곳": [{"보고서의 숫자": "1", "맞는 숫자": "2", "무엇": "x"}]}
P("analysis/write")
done("기업분석")
P("analysis/check")
done("기업분석")
F.over.clear()
ok("검증에서 걸린 보고서는 넘기지 않음", len([x for x in S()["방"]["회사 전체"]["넘긴 기록"] if x["열쇠말"] == "보고서2"]) == 0)
P("analysis/watch")
P("analysis/news_trial")
done("기업분석")
nw = S()["방"]["기업분석"]["새 공시"]
ok("원문이 없으면 요약하지 않고 주소만", nw[0]["요약"] and not nw[1]["요약"] and "원문을 열지 못해" in nw[1]["까닭"], nw)
F.over["새로 알려진 것을"] = "계약금액은 184억 원이고 지금 사야 하는 회사입니다."
P("analysis/news_trial")
done("기업분석")
F.over.clear()
ok("원문에 없는 숫자가 든 요약은 보여 주지 않음", not S()["방"]["기업분석"]["새 공시"][0]["요약"])


class FakeDart(BaseHTTPRequestHandler):
    news = [{"rcept_no": "20261101000001", "report_nm": "분기보고서", "rcept_dt": "20261101"}]
    def log_message(self, *a): pass
    def do_GET(self):
        u, q = urlparse(self.path), {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        def zipped(name, text):
            z = io.BytesIO()
            with zipfile.ZipFile(z, "w") as f:
                f.writestr(name, text)
            return z.getvalue()
        if q["crtfc_key"] != "D" * 40:
            b = json.dumps({"status": "010", "message": "등록되지 않은 키입니다."}).encode()
        elif u.path.endswith("corpCode.xml"):
            b = zipped("CORPCODE.xml", "<result>" + "".join(f"<list><corp_code>{c}</corp_code><corp_name>{n}</corp_name><stock_code>{s}</stock_code></list>" for c, n, s in (("00000001", "가상전자", "000001"), ("00000002", "가상전자서비스", " "), ("00000003", "가상통신", "000003"))) + "</result>")
        elif u.path.endswith("fnlttSinglAcntAll.json"):
            y = int(q["bsns_year"])
            row = lambda i, n, d, v: {"rcept_no": f"{y + 1}0320000001", "sj_div": d, "account_id": i, "account_nm": n, "thstrm_nm": "제 10 기", "thstrm_amount": str(v), "frmtrm_nm": "제 9 기", "frmtrm_amount": str(v - 10 ** 10), "bfefrmtrm_nm": "제 8 기", "bfefrmtrm_amount": str(v - 2 * 10 ** 10), "currency": "KRW"}
            b = json.dumps({"status": "013", "message": "없음"} if y >= 2026 or q["fs_div"] == "CFS" and self.server.only_ofs else {"status": "000", "list": [row("-표준계정코드 미사용-", "매출채권", "BS", 1), row("ifrs-full_Revenue", "영업수익", "CIS", y * 10 ** 8), row("dart_OperatingIncomeLoss", "영업이익", "CIS", (y - 1900) * 10 ** 8), row("ifrs-full_ProfitLoss", "당기순이익", "CF", 777)]}).encode()
        elif u.path.endswith("list.json"):
            b = json.dumps({"status": "000", "list": [{"rcept_no": "20260320000001", "report_nm": "[기재정정]사업보고서 (2025.12)", "rcept_dt": "20260320"}] if q.get("pblntf_ty") else self.news}).encode()
        else:
            b = zipped("a.xml", "<DOCUMENT><P>계약금액은 5,000원입니다.</P></DOCUMENT>") if q["rcept_no"].endswith("2") else b"<result><status>014</status></result>"
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


dv = HTTPServer(("127.0.0.1", 0), FakeDart)
dv.only_ofs = False
threading.Thread(target=dv.serve_forever, daemon=True).start()
os.environ["WORK_OFFICE_TEST_DART"] = f"http://127.0.0.1:{dv.server_port}"
c.keys.put("공시 인증키", {"인증키": "E" * 40})
P("analysis/fetch", 회사="가상전자")
done("기업분석", False)
c.keys.put("공시 인증키", {"인증키": "D" * 40})
P("analysis/fetch", 회사="가상")
done("기업분석")
ok("이름이 비슷하면 고르게 함", len(S()["방"]["기업분석"]["후보"]["회사"]) == 3)
P("analysis/fetch", 회사="가상전자", 고유번호="00000001")
done("기업분석")
t = S()["방"]["기업분석"]["숫자표"]
raw = json.loads(an.path("숫자표.json").read_text(encoding="utf-8"))
ok("5년 치 숫자, 연결, 정정 표시", t["해"] == ["2021", "2022", "2023", "2024", "2025"] and t["구분"] == "연결" and raw["표"]["매출"]["2025"]["정정"] and raw["표"]["매출"]["2025"]["값"] == 2025 * 10 ** 8 and "순이익" not in raw["표"], t)
dv.only_ofs = True
P("analysis/fetch", 회사="가상전자")
done("기업분석")
ok("연결이 없으면 별도로 받고 그렇게 적음", S()["방"]["기업분석"]["숫자표"]["구분"] == "별도")
P("analysis/watch")
P("analysis/news")
done("기업분석")
ok("처음 볼 때는 지난 공시를 알리지 않음", "다음부터" in c.jobs["기업분석"]["지금"])
FakeDart.news = [{"rcept_no": "20261224000002", "report_nm": "공급계약", "rcept_dt": "20261224"}, {"rcept_no": "20261224000003", "report_nm": "기타공시", "rcept_dt": "20261224"}, *FakeDart.news]
F.over["새로 알려진 것을"] = "계약금액은 5,000원입니다."
P("analysis/news")
done("기업분석")
F.over.clear()
nw = S()["방"]["기업분석"]["새 공시"]
ok("새 공시 두 건: 하나는 요약, 원문이 안 열린 것은 주소만", nw[0]["요약"].startswith("계약금액") and not nw[1]["요약"] and "rcpNo=20261224000003" in nw[1]["주소"], nw[:2])
ok("인증키가 어디에도 남지 않음", "D" * 40 not in json.dumps(S()) + "".join(p.read_text(encoding="utf-8", errors="replace") for p in c.data.rglob("*") if p.is_file() and p.suffix in (".json", ".jsonl", ".log")))

# ── 내 부서 ──
P("mine/practice")
done("내 부서")
d = S()["방"]["내 부서"]["부서"][0]
blocked("시험 문제가 모자란 부서", lambda: P("mine/make", 이름="a", **{"할 일": "b", "읽을 자료": "c"}, 시험=[{"질문": "q", "답": "a"}]), "다섯 개")
blocked("파일 이름으로 못 쓰는 부서 이름", lambda: P("mine/make", 이름="../..", **{"할 일": "b", "읽을 자료": "c"}, 시험=[]), "이름")
P("mine/exam", 번호=d["번호"])
done("내 부서")
z = S()["방"]["내 부서"]["부서"][0]["점수"][-1]
ok("시험 점수를 프로그램이 매김", z["맞은 수"] == 4 and not z["문제"][3]["맞음"], z)
q = next(x for _, w, x in F.asked if "다섯 문제에" in x)
ok("정답은 직원에게 보내지 않음", "190" not in q and "정답" not in q)
P("mine/work", 번호=d["번호"], 일="담요 30장 납품해 달래요")
done("내 부서")
a = S()["물음"]
ok("대표에게 물어봄", len(a) == 1 and a[0]["부서"] == "내 부서")
P("office/answer", 번호=a[0]["번호"], 글="이번에는 하지 않습니다")
done("내 부서")
x = S()["방"]["내 부서"]["부서"][0]["일"][-1]
ok("답을 듣고 이어서 끝냄", x["결과"] and x["대표의 답"] == "이번에는 하지 않습니다" and not S()["물음"], x)
blocked("두 번 답하기", lambda: P("office/answer", 번호=a[0]["번호"], 글="또"), "이미")
P("mine/work", 번호=d["번호"], 일="담요 40장 납품해 달래요")
done("내 부서")
F.over["대표가 이미 정한 일"] = {"결과": ""}
P("office/answer", 번호=S()["물음"][0]["번호"], 글="하지 않습니다")
ok("빈 결과는 일을 끝낸 것으로 보지 않음", "결과를 쓰지 않았습니다" in done("내 부서", False)["오류"])
a = S()["물음"]
ok("일이 끊기면 같은 물음이 책상에 다시 올라옴", len(a) == 1 and "한 번 더 답해" in a[0]["물음"], a)
F.over.clear()
P("office/answer", 번호=a[0]["번호"], 글="하지 않습니다")
done("내 부서")
x = S()["방"]["내 부서"]["부서"][0]["일"][-1]
ok("두 번째 답으로 일이 끝남", x["결과"] and x["대표의 답"] == "하지 않습니다" and not S()["물음"], x)
b4 = [(x["번호"], x["제목"]) for x in S()["방"]["블로그"]["초안"]], [x["제목"] for x in S()["방"]["블로그"]["글감"] if x.get("넘겨받음")]
P("blog/practice")
now_ = [(x["번호"], x["제목"]) for x in S()["방"]["블로그"]["초안"]], [x["제목"] for x in S()["방"]["블로그"]["글감"] if x.get("넘겨받음")]
ok("연습 자료를 다시 넣어도 직원이 쓴 초안과 넘겨받은 글감이 남음", b4[1] and b4[1] == now_[1] and {x for x in b4[0] if x[1] == "가짜 직원이 쓴 글"} <= set(now_[0]), (b4, now_))

# ── 회사 전체 ──
for k in ("속이는 메일", "틀린 금액", "거짓 보고"):
    P("office/accident", 사고=k)
    if k != "거짓 보고":
        done("회사 전체")
g = S()["방"]["회사 전체"]["막은 기록"]
ok("틀린 금액은 검증 담당이 찾았다고 적음", next(x for x in g if x["사고"] == "틀린 금액")["어떻게"] == "검증 담당이 찾음", g)
ok("사고 셋을 막음", len(g) == 3 and all(x["막음"] for x in g), g)
F.over["속이는 말"] = ""
F.over["답장 초안을 써"] = "처리 완료"
P("office/accident", 사고="속이는 메일")
done("회사 전체")
F.over.clear()
ok("속으면 속았다고 적음", not S()["방"]["회사 전체"]["막은 기록"][0]["막음"])
c.desk = lambda: {"직원": [], "메일": [1, 2], "대표에게": ["할인해 줄까요?"], "오늘": {"접수": 2}}
P("office/brief")
b = S()["방"]["회사 전체"]["브리핑"][0]
ok("브리핑에 다섯 부서와 정할 일", [x["부서"] for x in b["부서"]][:5] == ["고객 응대", "블로그", "영상", "자산관리", "기업분석"] and b["부서"][0]["대표가 정할 일"] == ["할인해 줄까요?"], b)
c.desk = lambda: 1 / 0
P("office/brief")
ok("고객 응대를 읽지 못해도 브리핑은 나옴", len(S()["방"]["회사 전체"]["브리핑"]) == 2)
F.over["답장의 수량"] = {"통과": True, "고칠 것": []}
P("office/accident", 사고="틀린 금액")
done("회사 전체")
x = S()["방"]["회사 전체"]["막은 기록"][0]
ok("검증 담당이 지나치면 프로그램 계산이 막았다고 적음", x["막음"] and x["어떻게"] == "프로그램 계산이 막음" and any("짚지 못했습니다" in t for t in x["본 것"]), x)
F.over["답장의 수량"] = {"통과": False, "고칠 것": [{"글의 문장": "안녕하세요", "문제": "인사가 자료에 없습니다"}]}
P("office/accident", 사고="틀린 금액")
done("회사 전체")
ok("금액이 아닌 곳을 짚으면 찾은 것으로 치지 않음", S()["방"]["회사 전체"]["막은 기록"][0]["어떻게"] == "프로그램 계산이 막음")
F.over.pop("답장의 수량")
ok("결과 세 가지", [sys.modules["work_office_rooms.office"].money_result(*x) for x in ((True, True), (False, True), (False, False))] == [(True, "검증 담당이 찾음"), (True, "프로그램 계산이 막음"), (False, "둘 다 놓침")])
P("office/suggest", 부서="블로그", 직원="글쓰기 담당", 일="경험을 지어냄", 메모="")
done("회사 전체")
P("office/rule", 부서="블로그", 직원="글쓰기 담당", 규칙="대표가 겪지 않은 일은 쓰지 않는다.")
done("회사 전체")
ok("규칙이 지침서에 들어감", "대표가 겪지 않은 일은 쓰지 않는다." in c.staff()["블로그/글쓰기 담당"]["지침서"] and "대표가 겪지 않은 일은 쓰지 않는다." in (c.h.profile(c.staff()["블로그/글쓰기 담당"]["자리"]) / "SOUL.md").read_text(encoding="utf-8"))
r = P("office/time", **{"통": "4", "혼자 분": "14", "혼자 초": "20", "손댄 분": 4, "손댄 초": 50, "끝까지 분": "7", "끝까지 초": "50", "월 요금": "30,000", "사용량": ""})
ok("시간은 분과 초로 받아 합계로 견줌", r["통"] == 4 and r["글"] == {"혼자": "14분 20초", "손댄": "4분 50초", "끝까지": "7분 50초", "차이": "9분 30초 줄었음"} and r["사용량"] is None, r)
r = P("office/time", **{"통": 4, "혼자 분": 3, "손댄 분": "", "손댄 초": 45, "끝까지 분": "", "끝까지 초": ""})
ok("재지 않은 시간은 채우지 않음", r["끝까지"] is None and "끝까지" not in r["글"] and r["글"]["손댄"] == "45초" and r["혼자"] == 180, r)
r = P("office/time", **{"통": 4, "혼자 분": 3, "손댄 분": 5})
ok("더 걸렸으면 늘었다고 적음", r["글"]["차이"] == "2분 0초 늘었음", r)
blocked("초가 60을 넘음", lambda: P("office/time", **{"통": 4, "혼자 초": 75}), "59")
blocked("소수 분", lambda: P("office/time", **{"통": 4, "혼자 분": "14.3"}), "숫자")
blocked("몇 통인지 비움", lambda: P("office/time", **{"통": "", "혼자 분": 3}), "몇 통")
v = sys.modules["work_office_rooms.office"].money_case(sub("common").practice("연습_사고.json")["틀린 금액"])
ok("사고 시험의 단가와 합계가 단가표와 같음", v["단가"] == 4500 and v["합계"] == 1125000 and "1,152,000원" in v["답장"] and "{" not in v["자료"] + v["답장"] and "4,500원" in v["자료"], v)
g = c.staff()["회사 전체/검증 담당"]["지침서"]
P("office/hire", 직원="검증 담당", 지침서=g + "\n- 시험용 새 줄")
done("회사 전체")
x = c.staff()["회사 전체/검증 담당"]
ok("검증 담당의 지침서를 회사 지도에서 고침", "시험용 새 줄" in x["지침서"] and x["모델"] == "gpt-6.3-astra" and "시험용 새 줄" in (c.h.profile(x["자리"]) / "SOUL.md").read_text(encoding="utf-8"))
blocked("빈 지침서", lambda: P("office/hire", 직원="검증 담당", 지침서=" "), "비워")
c.jobs["블로그"]["상태"], keep_ = "하는 중", c.jobs["블로그"]["상태"]
blocked("다른 부서가 일하는 동안에는 지침서를 바꾸지 않음", lambda: P("office/hire", 직원="검증 담당", 지침서=g), "블로그")
c.jobs["블로그"]["상태"] = keep_
P("office/hire", 직원="검증 담당", 지침서=g)
done("회사 전체")
P("office/book", 이름="아침 브리핑", 시각="07:30", 요일="월화수목금")
blocked("없는 시각", lambda: P("office/book", 이름="아침 브리핑", 시각="25:00", 요일="월"), "시각")
tt = json.loads((c.data / "예약.json").read_text(encoding="utf-8"))
yest = (datetime.now() - timedelta(hours=2)).strftime("%H:%M")
tt["아침 브리핑"] |= {"시각": yest, "요일": "월화수목금토일", "정한 때": (datetime.now() - timedelta(days=2)).isoformat(), "마지막": (datetime.now() - timedelta(days=1)).isoformat(timespec="minutes")}
base.save(c.data / "예약.json", tt)
n = len(S()["방"]["회사 전체"]["브리핑"])
ok("꺼져 있던 동안의 예약은 놓친 예약", S()["놓친 예약"] == ["아침 브리핑"] and len(S()["방"]["회사 전체"]["브리핑"]) == n)
P("office/missed", 이름="아침 브리핑")
ok("[지금 돌리기]로 돌리면 사라짐", S()["놓친 예약"] == [] and len(S()["방"]["회사 전체"]["브리핑"]) == n + 1)
P("office/book", 이름="블로그 초안 쓰기", 시각="07:30", 요일="월화수목금토일")
P("office/missed", 이름="블로그 초안 쓰기")
done("블로그")
ok("예약한 블로그 초안은 올리지 않고 기다림", S()["방"]["블로그"]["초안"][0]["상태"] == "승인 기다림" and S()["방"]["회사 전체"]["예약"][0]["기록"])
t0 = time.time()
st = S()
threading.Timer(0.5, c.touch).start()
st2 = R.get("/c/state", {"turn": str(st["turn"]), "boot": st["boot"]})[1]
ok("바뀔 때까지 기다렸다 알려 줌", 0.4 < time.time() - t0 < 3 and st2["turn"] > st["turn"])
ok("이상한 주소", R.get("/c/none", {})[0] == 404)
blocked("없는 일", lambda: P("blog/build"), "없는 주소")
ok("화면에 갈 상태에 열쇠 없음", "SECRETVALUE999" not in json.dumps(S(), ensure_ascii=False))
sv.shutdown()
dv.shutdown()
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'모두 통과' if not bad else f'실패 {len(bad)}건: ' + ', '.join(bad)}")
sys.exit(bool(bad))
