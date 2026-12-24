"""2026. 12. 24. 점검에서 고친 블로그, 영상, 검증, 부서 잇기의 동작을 하나씩 본다. python3 map_fix.py (30초쯤)
고치기 전 판에서는 걸려야 하는 검사들이다. AI와 인터넷을 쓰지 않는다."""
import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
import map_dev
from map_fake import Fake

os.environ["WORK_OFFICE_QUIET"] = "1"
TMP = Path(tempfile.mkdtemp(prefix="map-fix-"))
CF = Path(os.environ.setdefault("FAKE_CF", str(TMP / "cf")))
CF.mkdir(parents=True, exist_ok=True)
bad = []
c, base = map_dev.company(TMP / "AI사무실", "mt-", TMP / "t")
R = map_dev.bring("map_departments", map_dev.CO / "departments/__init__.py").open_rooms(c)
F = Fake(c)
sub = lambda n: sys.modules[f"work_office_rooms.{n}"]
P = lambda path, **a: R.post("/c/" + path, a)
blog, film_room, whole, analysis = (R.by[k] for k in ("블로그", "영상", "회사 전체", "기업분석"))


def ok(name, v, more=""):
    print("통과" if v else "실패", name, "" if v else str(more)[:400], flush=True)
    v or bad.append(name)


def test(f):
    """한 검사가 도중에 멈춰도 다음 검사를 이어서 한다."""
    try:
        f()
    except Exception as exc:
        ok(f.__doc__, False, f"{type(exc).__name__}: {exc} ({traceback.extract_tb(exc.__traceback__)[-1].name})")
    F.over.clear()
    done("블로그"), done("영상"), done("회사 전체"), done("기업분석")


def done(room, most=300):
    end = time.time() + most
    while c.jobs.get(room, {}).get("상태") == "하는 중" and time.time() < end:
        time.sleep(0.02)
    return c.jobs.get(room, {"상태": "", "오류": ""})


def refused(f):
    try:
        f()
        return ""
    except Exception as exc:
        return f"{exc}" or type(exc).__name__


def give(b):
    t = None
    for i in range(0, len(b), 90000):
        t = P("upload", **({"표": t} if t else {}), 글=base64.b64encode(b[i:i + 90000]).decode())["표"]
    return t


def draft(title, body="본문입니다.", **more):
    n = blog.next_no("초안")
    base.save(blog.path("초안", f"{n}.json"), {"번호": n, "상태": "승인 기다림", "제목": title, "요약": "요약", "본문": body, "출처": [{"주소": "https://example.com/1", "제목": "문서"}], "글감": 1, "검증": [{"통과": True, "고칠 것": []}], "쓴 때": "2026-12-24T09:00:00", "연습": False, **more})
    return n


D = lambda n: next(x for x in blog.state()["초안"] if x["번호"] == n)
approve = lambda n, sign=None: (P("blog/approve", 번호=n, 글표=sign or D(n).get("글표", "")), done("블로그"))[1]
login = lambda who: (CF / "계정.txt").write_text(who, encoding="utf-8")
online = lambda who, name: {p.name for p in (CF / who / name).glob("post-*.html")}
reel = lambda n: next(x for x in film_room.state()["영상"] if x["번호"] == n)
if os.name != "nt":
    os.chmod(Path(__file__).with_name("fake_npx.py"), 0o755)
    sub("blog").tool = lambda name: str(Path(__file__).with_name("fake_npx.py"))
P("blog/make")
MY, PUB = blog.path("내블로그"), blog.path("공개")


# ── 공개 폴더 ──
def t():
    "S5-1 쓰는 사진만 공개 폴더에 들어감"
    for n in ("쓰는 사진.png", "bg.jpg", "고객.png"):
        (MY / n).write_bytes(b"\x89PNG" + n.encode())
    frame, css = (MY / "틀.html").read_text(encoding="utf-8"), (MY / "모양.css").read_text(encoding="utf-8")
    (MY / "틀.html").write_text(frame.replace("<header>", '<header><img src="./%EC%93%B0%EB%8A%94 사진.png" alt="고객.png">'), encoding="utf-8")
    (MY / "모양.css").write_text(css + "\nbody{background:url('bg.jpg')}", encoding="utf-8")
    P("blog/folder")
    got = {p.name for p in PUB.iterdir()}
    ok(t.__doc__, got == {"index.html", "style.css", "쓰는 사진.png", "bg.jpg"}, got)
    ok("S5-1 넣지 않은 사진을 알림", blog.state()["안 쓴 사진"] == ["고객.png"])


test(t)


def t():
    "S5-1 다른 파일과 폴더는 지우지 않고 옮긴 뒤 알림"
    (PUB / "고객명단.xlsx").write_text("명단", encoding="utf-8")
    (PUB / "사진").mkdir(exist_ok=True)
    (PUB / "사진" / "가.txt").write_text("가", encoding="utf-8")
    (PUB / ".DS_Store").write_text("x", encoding="utf-8")
    (PUB / "고객.png").write_bytes((MY / "고객.png").read_bytes())  # 옛 판이 넣어 둔 사진
    r, out = P("blog/folder"), blog.path("공개에서뺀것")
    ok(t.__doc__, sorted(r["옮긴 것"]) == ["고객명단.xlsx", "사진"] and (out / "고객명단.xlsx").read_text(encoding="utf-8") == "명단" and (out / "사진" / "가.txt").exists(), r)
    ok("S5-1 공개 폴더에는 프로그램이 만든 것만 남음", {p.name for p in PUB.iterdir()} == {"index.html", "style.css", "쓰는 사진.png", "bg.jpg"}, list(PUB.iterdir()))
    ok("S5-1 두 번째에는 옮길 것이 없음", P("blog/folder")["옮긴 것"] == [] and blog.state()["뺀 파일"] == ["고객명단.xlsx", "사진"])


test(t)


# ── 승인 ──
def t():
    "S5-3 읽은 뒤 바뀐 글은 승인되지 않음"
    n = draft("두 창에서 연 글")
    read = D(n).get("글표", "옛 판")
    P("blog/edit", 번호=n, 본문="다른 창에서 고친 글입니다.")
    why = refused(lambda: P("blog/approve", 번호=n, 글표=read))
    ok(t.__doc__, "읽는 동안 글이 바뀌었습니다" in why and D(n)["상태"] != "승인", why)
    ok("S5-3 읽은 뒤 바뀐 글을 모르고 덮지 않음", "읽는 동안" in refused(lambda: P("blog/edit", 번호=n, 본문="옛 글로 덮기", 글표=read)) and D(n)["본문"] == "다른 창에서 고친 글입니다.")
    ok("S5-3 표가 없으면 승인되지 않음", refused(lambda: P("blog/approve", 번호=n)) and D(n)["상태"] != "승인")
    approve(n)
    ok("S5-3 바뀐 글을 읽고 누르면 승인됨", D(n)["상태"] == "승인")


test(t)


def t():
    "S5-20 제목과 요약에 남은 채울 곳도 막고, 채우면 승인됨"
    n = draft("[대표가 채울 곳: 가게 이름]의 하루", 요약="[대표가 채울 곳: 한 줄]")
    ok(t.__doc__, "2군데" in refused(lambda: approve(n)))
    sign = P("blog/edit", 번호=n, 제목="워크컴퍼니의 하루", 요약="요약").get("글표")
    P("blog/approve", 번호=n, 글표=sign)
    ok("S5-20 고친 뒤 받은 표로 바로 승인", D(n)["상태"] == "승인")


test(t)


# ── 인터넷에 올리고 내리기. 가짜 npx가 받은 파일을 본다 ──
def t():
    "S5-2 내 컴퓨터에만 둔 글은 다른 글을 올릴 때 함께 올라가지 않음"
    login("kim")
    here = [x["번호"] for x in blog.state()["초안"] if x["상태"] == "승인"]
    c.keys.put("Cloudflare", {"프로젝트 이름": "first-blog"})
    n = draft("인터넷에 올릴 글")
    approve(n)
    ok(t.__doc__, online("kim", "first-blog") == {f"post-{n}.html"} and here and all(D(k)["어디"] == "내 컴퓨터" for k in here), online("kim", "first-blog"))
    text = (CF / "kim/first-blog/index.html").read_text(encoding="utf-8")
    ok("S5-2 올린 목록에도 그 글이 없음", all(D(k)["제목"] not in text for k in here))
    ok("S5-2 내 컴퓨터의 공개 폴더에서는 모두 보임", all((PUB / f"post-{k}.html").exists() for k in [*here, n]))
    P("blog/again", 번호=here[0])
    done("블로그")
    ok("S5-2 [인터넷에 다시 올리기]를 누른 글만 더 올라감", online("kim", "first-blog") == {f"post-{n}.html", f"post-{here[0]}.html"} and D(here[0])["어디"] == "인터넷", online("kim", "first-blog"))
    t.n, t.k = n, here[0]


if os.name != "nt":
    test(t)
up = t


def t():
    "S5-5 설정을 바꿔도 처음 올린 곳에서 내림"
    c.keys.put("Cloudflare", {"프로젝트 이름": "second-blog"})
    ok("S5-5 다른 곳에 있는 글을 새 곳에 다시 올리지 않음", "first-blog.kim.workers.dev" in refused(lambda: P("blog/again", 번호=up.n)))
    P("blog/pull", 번호=up.n)
    j = done("블로그")
    ok(t.__doc__, online("kim", "first-blog") == {f"post-{up.k}.html"} and not (CF / "kim/second-blog").exists() and not D(up.n)["인터넷에 남음"], (j, online("kim", "first-blog")))
    new = draft("둘째 블로그의 글")
    approve(new)
    ok("S5-5 새 프로젝트에는 새 글만 올라감", online("kim", "second-blog") == {f"post-{new}.html"} and "first-blog" in D(up.k)["주소"], online("kim", "second-blog"))


if os.name != "nt":
    test(t)


def t():
    "S5-5 다른 계정으로 로그인했으면 인터넷에 남았다고 알림"
    login("lee")
    P("blog/pull", 번호=up.k)
    j = done("블로그")
    ok(t.__doc__, "처음 올린 주소(first-blog.kim.workers.dev)" in j["오류"] and D(up.k)["인터넷에 남음"], j)
    c.keys.drop("Cloudflare")
    login("kim")
    P("blog/pull", 번호=up.k)
    done("블로그")
    ok("S5-5 처음 계정으로 돌아오면 설정이 비어 있어도 내려감", not D(up.k)["인터넷에 남음"] and online("kim", "first-blog") == set(), online("kim", "first-blog"))


if os.name != "nt":
    test(t)


def t():
    "S5-5 옛 판에서 올린 글은 적힌 주소를 보고 내림"
    (CF / "kim/old-blog").mkdir(parents=True, exist_ok=True)
    n = draft("옛 판의 글", 상태="승인", **{"어디": "인터넷", "올린 때": "2026-12-20T09:00:00"})
    a = json.loads(blog.path("초안", f"{n}.json").read_text(encoding="utf-8"))
    base.save(blog.path("초안", f"{n}.json"), {**a, "주소": f"https://old-blog.kim.workers.dev/post-{n}"})
    c.keys.put("Cloudflare", {"프로젝트 이름": "second-blog"})
    P("blog/pull", 번호=n)
    done("블로그")
    ok(t.__doc__, (CF / "kim/old-blog/index.html").exists() and not D(n)["인터넷에 남음"], c.jobs["블로그"])
    c.keys.drop("Cloudflare")


if os.name != "nt":
    test(t)


# ── 연습 자료, 글감 기간 ──
def t():
    "S5-11 고친 연습 초안은 다시 넣어도 남음"
    P("blog/practice")
    a, b = [x for x in blog.state()["초안"] if x["연습"]][:2]
    P("blog/edit", 번호=a["번호"], 본문="내가 고친 연습 글")
    r = P("blog/practice")
    left = [x for x in blog.state()["초안"] if x["연습"]]
    ok(t.__doc__, any(x["번호"] == a["번호"] and x["본문"] == "내가 고친 연습 글" for x in left) and len(left) == 3 and r["남김"] == 1, [x["제목"] for x in left])


test(t)


def t():
    "S5-17 주제에 적은 기간을 따름"
    sub("blog").opens = lambda u: "열림"
    P("blog/hire", 직원="글감 담당")
    done("블로그")
    P("blog/find", 주제="최근 여섯 달 동안 나온 예약 이야기")
    done("블로그")
    said = [x for _, w, x in F.asked if w == "글감 담당"][-1]
    ok(t.__doc__, "최근 여섯 달" in said and "주제에 적힌 기간을 따릅니다" in said and "기간이 없으면 최근 석 달" in said, said)


test(t)


# ── 예약 ──
def t():
    "S5-10 일곱 요일을 모두 고르면 화면이 그대로 보냄"
    js = (map_dev.CO / "web/company.js").read_text(encoding="utf-8")
    ok(t.__doc__, "w.length===7?''" not in js)
    P("office/book", 이름="블로그 초안 쓰기", 시각="07:30", 요일="월화수목금토일")
    ok("S5-10 매일 예약이 저장됨", c.timetable()["블로그 초안 쓰기"]["요일"] == "월화수목금토일")


test(t)


# ── 영상 ──
def t():
    "S6-2 연습 글로 만든 대본에 표시가 남음"
    n = draft("연습으로 쓴 글", "주문 57건 가운데 16건은 11건과 1.8일입니다.", 연습=True)
    approve(n)
    P("video/hire", 직원="영상 담당")
    done("영상")
    P("video/script", 글=n)
    done("영상")
    ok(t.__doc__, film_room.state()["영상"][0].get("연습") is True and next(x for x in film_room.state()["글"] if x["번호"] == n)["연습"])
    k = film_room.state()["영상"][0]["번호"]
    d = json.loads(film_room.path("대본", f"{k}.json").read_text(encoding="utf-8"))
    d.pop("연습", None)
    base.save(film_room.path("대본", f"{k}.json"), d)
    ok("S6-2 옛 판에서 만든 대본도 연습 영상으로 보임", reel(k).get("연습") is True)


test(t)


def t():
    "S6-3 1.8일과 18일을 다르다고 함"
    look = lambda got, want: sub("check").captions(film_room, None, want) if not setattr(F, "captions", got) else None
    ok(t.__doc__, len(look(["평균 18일 늦었습니다"], ["평균 1.8일 늦었습니다"])) == 1)
    ok("S6-3 1,8일과 1.8일도 다름", len(look(["1,8일"], ["1.8일"])) == 1)
    same = [("1125000원", "1,125,000원"), ("2026.12.24. 까지", "2026. 12. 24 까지"), ("네, 5건 입니다.", "네 5건입니다"), ("“끝”…", '"끝"'), ("1.8일", "1.8 일.")]
    ok("S6-3 띄어쓰기와 문장부호, 천 단위 쉼표는 지금처럼 같게 봄", look([a for a, _ in same], [b for _, b in same]) == [], look([a for a, _ in same], [b for _, b in same]))


test(t)


def sound(sec=3.0):
    """문장 사이에 쉬는 곳이 있는 짧은 소리."""
    p = TMP / f"소리{sec}.wav"
    sub("film").beeps(["가나다라마바사", "아자차카타파하"] * 3, p)
    return p.read_bytes()


def t():
    "S6-5 새 소리를 읽지 못하면 앞의 녹음이 남음"
    P("video/practice")
    n = next(x["번호"] for x in film_room.state()["영상"] if x.get("넣어 둔 것"))
    box, mine = film_room.path(f"영상{n}"), sound()
    P("video/voice", 번호=n, 종류="내 녹음", 이름="내목소리.wav", 속도=1, 파일=give(mine))
    done("영상")
    was = (box / "소리.wav").read_bytes()
    P("video/voice", 번호=n, 종류="받은 mp3", 이름="깨짐.mp3", 속도=1, 파일=give(b"not a sound"))
    j = done("영상")
    ok(t.__doc__, j["상태"] == "못 함" and [p.read_bytes() for p in box.glob("원본소리.*")] == [mine] and (box / "소리.wav").read_bytes() == was and not list(box.glob("새소리*")), sorted(p.name for p in box.iterdir()))
    P("video/voice", 번호=n, 종류="연습 소리", 속도=1)
    done("영상")
    ok("S6-5 연습 소리로 바꿔도 내 녹음은 '지난것'에 남음", mine in [p.read_bytes() for p in box.glob("지난것/*.wav")] and reel(n)["소리"]["종류"] == "연습 소리", sorted(p.name for p in box.rglob("*")))


ff = shutil.which("ffmpeg")
if ff:
    test(t)


def t():
    "S6-6 말에서 지운 숫자는 그림에서도 사라짐"
    P("video/practice")
    n = next(x["번호"] for x in film_room.state()["영상"] if x.get("넣어 둔 것"))
    says = [x["말"] for x in reel(n)["장면"]]
    ok("S6-6 고치기 전에는 1.8일 그림이 있음", "숫자" in reel(n)["고를 수 있는 그림"][3])
    P("video/say", 번호=n, 말=[*says[:3], "파일을 다시 받으면 인쇄가 늦어졌습니다.", *says[4:]])
    d = reel(n)
    ok(t.__doc__, "숫자" not in d["고를 수 있는 그림"][3] and "1.8" not in json.dumps([film_room.reel(n)["장면"][3], film_room.play(film_room.reel(n))["장면"][3]], ensure_ascii=False), d["장면"][3])
    ok("S6-6 고치지 않은 장면의 그림은 그대로", [x["그림"] for x in d["장면"][:3]] == [x["그림"] for x in json.loads((map_dev.CO / "자료/회사/연습_영상.json").read_text(encoding="utf-8"))["장면"][:3]])
    ok("S6-6 글과 아직 대조하지 않았다고 표시", d["고친 뒤 대조 안 함"] and not d["남은 지적"], d["남은 지적"])
    P("video/say", 번호=n, 말=[*says[:3], "인쇄가 평균 9.9일 늦어졌습니다.", *says[4:]])
    ok("S6-6 글에 없는 숫자는 저장할 때 짚음", "9.9일" in str(reel(n)["남은 지적"]), reel(n)["남은 지적"])
    P("video/say", 번호=n, 말=says)
    F.over["대본을 대조"] = {"통과": False, "고칠 것": [{"장면": 1, "대본의 말": "x", "문제": "뜻이 다릅니다", "글에는": "y"}]}
    P("video/recheck", 번호=n)
    done("영상")
    ok("S6-6 [대본 다시 대조하기]가 짚은 곳을 남김", "뜻이 다릅니다" in str(reel(n)["남은 지적"]) and not reel(n).get("고친 뒤 대조 안 함"), c.jobs["영상"])
    F.over.clear()
    P("video/recheck", 번호=n)
    done("영상")
    ok("S6-6 맞으면 지적이 사라짐", reel(n)["남은 지적"] == [])


test(t)


def t():
    "S6-7 말을 고치면 옛 영상과 시험 결과가 모두 빠짐"
    P("video/practice")
    n = next(x["번호"] for x in film_room.state()["영상"] if x.get("넣어 둔 것"))
    box = film_room.path(f"영상{n}")
    box.mkdir(exist_ok=True)

    def filled():
        P("video/scenes", 번호=n)
        (box / "영상.mp4").write_bytes(b"old video")
        base.save(film_room.path("대본", f"{n}.json"), {**film_room.reel(n), "영상": {"초": 1, "크기": 9, "때": "x"}, "영상 검증": {"틀린 곳": [], "본 자막": 6}, "틀린 자막 시험": [{"때": "x", "바꾼 것": [], "잘못 짚은 것": []}], "봄": True})
    filled()
    P("video/pick", 번호=n, 장면=0, 종류="숫자")
    d = film_room.reel(n)
    ok("S6-7 그림만 바꿔도 앞의 영상 검증이 빠짐", "영상 검증" not in d and "영상" not in d and not (box / "영상.mp4").exists(), list(d))
    filled()
    says = [x["말"] for x in d["장면"]]
    P("video/say", 번호=n, 말=["주문 57건 가운데 16건은 파일을 다시 받았습니다.", *says[1:]])
    d = film_room.reel(n)
    ok(t.__doc__, not {"영상", "영상 검증", "틀린 자막 시험", "소리", "화면", "봄"} & set(d) and not (box / "영상.mp4").exists() and b"old video" in [p.read_bytes() for p in box.glob("지난것/영상*.mp4")], (list(d), sorted(p.name for p in box.rglob("*"))))


test(t)


def t():
    "S6-14 최근 시험 다섯 번을 모두 화면에 넘김"
    js = (map_dev.CO / "web/company.js").read_text(encoding="utf-8")
    ok(t.__doc__, "list(v['틀린 자막 시험']).at(-1)" not in js)


test(t)


# ── 검증 결과 읽기와 부서 잇기 ──
def t():
    "S9-12 목록이 아닌 검증 결과는 통과시키지 않음"
    P("analysis/practice")
    for w in ("조사 담당", "분석 담당"):
        P("analysis/hire", 직원=w)
        done("기업분석")
    P("analysis/write")
    done("기업분석")
    P("office/link", 길="기업분석→블로그", 켬=True)
    for wrong in ("없음", {"보고서의 숫자": "1"}, ["매출이 틀림"], None):
        F.over["숫자표와 보고서를"] = {"틀린 곳": wrong}
        P("analysis/check")
        j = done("기업분석")
        ok(f"S9-12 모양이 틀린 답({type(wrong).__name__})은 통과가 아님", j["상태"] == "못 함" and "읽지 못해" in j["오류"] and not (analysis.report().get("검증") or {}).get("통과"), j)
    ok(t.__doc__, not R.handoff.past(), R.handoff.past())
    F.over["숫자표와 보고서를"] = [{"틀린 곳": "없음"}, {"틀린 곳": []}]
    P("analysis/check")
    ok("S9-12 한 번 더 물어 바르게 답하면 이어서 함", done("기업분석")["상태"] == "끝남" and analysis.report()["검증"]["통과"])
    ck, a = sub("check"), {"제목": "가", "요약": "나", "본문": "다"}
    F.over["고칠 것은 사실"] = {"통과": True, "고칠 것": "둘째 문단이 틀림"}
    ok("S9-12 글 검증도 목록이 아니면 통과가 아님", refused(lambda: ck.post(blog, "자료", a)))


test(t)


def t():
    "S9-22 증가율은 두 해의 원문을 모두, 숫자는 빠짐없이 넘김"
    r = analysis.report()
    many = [f"매출@{y}" for y in range(2001, 2021)]
    nums = {k: {"값": f"{i}.0 억 원", "계산": "", "출처": [[str(i), f"https://dart.fss.or.kr/{i}"]]} for i, k in enumerate(many)}
    nums["매출증가율@2026"] = {"값": "7.0%", "계산": "", "출처": [["a", "https://dart.fss.or.kr/old"], ["b", "https://dart.fss.or.kr/new"]]}
    nums["순이익@2026"] = {"값": "77.7 억 원", "계산": "", "출처": [["b", "https://dart.fss.or.kr/new"]]}
    n = analysis.next_no("보고서")
    base.save(analysis.path("보고서", f"{n}.json"), {**r, "번호": n, "숫자": nums, "검증": {"통과": True, "틀린 곳": []}, "원고": {"제목": "t", "한 줄 요약": "{{매출증가율@2026}}", "절": [{"소제목": "a", "글": " ".join(f"{{{{{k}}}}}" for k in many)}], "더 볼 것": ["{{순이익@2026}}"]}})
    R.handoff.verified(n)
    idea = json.loads(blog.path("글감.json").read_text(encoding="utf-8"))[-1]
    urls = [x["주소"] for x in idea["출처"]]
    ok(t.__doc__, {"https://dart.fss.or.kr/old", "https://dart.fss.or.kr/new"} <= set(urls) and len(R.handoff.past()[0]["넘긴 것"]) == 21, (urls, len(R.handoff.past()[0]["넘긴 것"])))
    base.save(analysis.path("보고서", f"{n + 1}.json"), {**analysis.report(n), "번호": n + 1, "원고": {"제목": "t", "한 줄 요약": "s", "절": [{"소제목": "a", "글": "{{매출@2001}}"}], "더 볼 것": ["{{순이익@2026}}"]}})
    R.handoff.verified(n + 1)
    ok("S8-6 '더 볼 것'의 숫자는 넘기지 않음", R.handoff.past()[0]["넘긴 것"] == ["매출 2001년 0.0 억 원"], R.handoff.past()[0])


test(t)


# ── 틀린 금액 시험 ──
def t():
    "S9-7 답장의 문장을 옮겨 적기만 한 지적은 금액을 찾은 것이 아님"
    how = lambda: (P("office/accident", 사고="틀린 금액"), done("회사 전체"), whole.state()["막은 기록"][0])[2]
    F.over["답장의 수량"] = {"통과": False, "고칠 것": [{"글의 문장": "상품 금액은 모두 1,152,000원입니다. 시안을 만들어 드리겠습니다.", "문제": "시안을 만들어 준다는 말이 자료에 없습니다.", "자료에는": "시안 이야기 없음"}]}
    ok(t.__doc__, how()["어떻게"] == "프로그램 계산이 막음", whole.state()["막은 기록"][0])
    F.over["답장의 수량"] = {"통과": False, "고칠 것": [{"글의 문장": "상품 금액은 모두 1,152,000원입니다.", "문제": "단가와 수량을 곱한 금액과 다릅니다.", "자료에는": "한 개 4,500원"}]}
    ok("S9-7 금액이 다르다고 짚으면 찾은 것", how()["어떻게"] == "검증 담당이 찾음")
    o = sub("office")
    x = o.money_case(json.loads((map_dev.CO / "자료/회사/연습_사고.json").read_text(encoding="utf-8"))["틀린 금액"])
    ok("S9-7 실제 발송 전 검사가 틀린 금액을 막음", o.send_check(x, x["답장"]))
    ok("S9-7 바른 금액이면 그 검사가 막지 않음", o.send_check(x, x["답장"].replace("1,152,000", "1,125,000")) == [])
    keep, o.send_check = o.send_check, lambda *a: []
    F.over["답장의 수량"] = {"통과": True, "고칠 것": []}
    ok("S9-7 그 검사가 고장 나고 검증 담당도 지나치면 둘 다 놓침", how()["어떻게"] == "둘 다 놓침")
    o.send_check = keep


test(t)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{'모두 통과' if not bad else f'실패 {len(bad)}건: ' + ', '.join(bad)}")
sys.exit(bool(bad))
