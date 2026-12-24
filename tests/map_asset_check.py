"""자산관리, 기업분석, 내 부서, 기록 화면에서 12월 24일 2차 점검 때 고친 것만 본다. AI도 인터넷도 부르지 않는다. python3 map_asset_check.py (10초쯤)"""
import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.stdout.reconfigure(encoding="utf-8")
import map_dev
from map_fake import Fake

os.environ["WORK_OFFICE_QUIET"] = "1"
TMP, bad = Path(tempfile.mkdtemp(prefix="map-asset-")), []


def case(name):
    """검사 하나가 멈춰도 다음 검사를 본다. 고치기 전 판에서 무엇이 걸리는지 세려고."""
    def run(f):
        try:
            r = f()
            v, more = r if isinstance(r, tuple) else (r, "")
        except Exception as exc:
            v, more = False, f"{type(exc).__name__}: {exc}"
        if v and name.startswith("준비 "):
            return
        print("통과" if v else "실패", name, "" if v else str(more)[:400], flush=True)
        if not v:
            bad.append(name)
    return run


c, base = map_dev.company(TMP / "AI사무실", "ma-", TMP / "t")
R = map_dev.bring("map_departments", map_dev.CO / "departments/__init__.py").open_rooms(c)
F = Fake(c)
sub = lambda n: sys.modules[f"work_office_rooms.{n}"]
A, N, C, W = sub("asset"), sub("analysis"), sub("common"), sub("office")
asset, ana, mine = R.by["자산관리"], R.by["기업분석"], R.by["내 부서"]
P = lambda path, **a: R.post("/c/" + path, a)
S = lambda room: R.state(-1)["방"][room]


def T(path, **a):
    """준비. 준비가 안 되면 그것도 실패로 센다."""
    case(f"준비 {path}")(lambda: (P(path, **a), True)[1])


told = []
c.tell = lambda room, who, text: told.append((room, text))


def done(room, most=30):
    end = time.time() + most
    while c.jobs.get(room, {}).get("상태") == "하는 중" and time.time() < end:
        time.sleep(0.02)
    return c.jobs[room]


def no(f, want=""):
    try:
        f()
    except Exception as exc:
        return want in f"{exc}", f"{exc}"
    return False, "막지 않음"


def acct(*stocks, cash=0, **more):
    """종목은 (평가금액, 매입금액)"""
    return {"이름": "모의계좌", "현금": cash, "종목": [{"이름": f"가{i}", "평가금액": v, "매입금액": b, "수익률": C.half((v - b) * 100, b)} for i, (v, b) in enumerate(stocks)], **more}


says = lambda b, **r: [x["글"] for x in A.judge(b, {k.replace("_", " "): v for k, v in r.items()})]

# ── 경계값: S7-6, S7-22 ──
case("손실 정확히 10%는 알리지 않음")(lambda: not says(acct((90_000, 100_000)), 손실_점검_기준=10.0))
case("손실 10.04%는 알리고 -10.04%로 보임")(lambda: (lambda g: (len(g) == 1 and "-10.04%" in g[0], g))(says(acct((89_960, 100_000)), 손실_점검_기준=10.0)))
case("손실 10.00001%도 10%와 다르게 보임")(lambda: (lambda g: (len(g) == 1 and "-10.00001%" in g[0], g))(says(acct((8_999_999, 10_000_000)), 손실_점검_기준=10.0)))
case("비중 정확히 30.0%는 알리지 않음")(lambda: not says(acct((3_000_000, 1), cash=7_000_000), 한_종목_최대_비중=30.0))
case("비중 30.04%는 알리고 30.04%로 보임")(lambda: (lambda g: (len(g) == 1 and "30.04%" in g[0], g))(says(acct((3_004_000, 1), cash=6_996_000), 한_종목_최대_비중=30.0)))
case("한도보다 1원 많으면 30.0%라고 적지 않음")(lambda: (lambda g: (len(g) == 1 and "30.00001%" in g[0], g))(says(acct((3_000_001, 1), cash=6_999_999), 한_종목_최대_비중=30.0)))
case("현금이 1원 모자라면 10.0%라고 적지 않음")(lambda: (lambda g: (len(g) == 1 and "9.99999%" in g[0], g))(says(acct((9_000_001, 1), cash=999_999), 현금_최소_비중=10.0)))
case("소수로 정한 한도 33.3%에 딱 맞으면 알리지 않음")(lambda: not says(acct((333, 1), cash=667), 한_종목_최대_비중=33.3))
case("매입금액이 없는 옛 잔고와 연습용 잔고도 판정함")(lambda: (lambda g: (g == ["가상바이오 수익률이 -14.8%입니다. 다시 보기로 한 기준은 -10%입니다."], g))(says({k: v for k, v in C.practice("연습_잔고.json").items() if k != "설명"}, 손실_점검_기준=10.0)))
case("연습용 잔고의 비중 글은 그대로")(lambda: (lambda g: (g == ["가상전자 비중이 42.0%입니다. 한도는 30%입니다."], g))(says(C.practice("연습_잔고.json"), 한_종목_최대_비중=30.0)))


class Stock(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, j):
        b = json.dumps(j).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.out({"access_token": "TOK", "expires_in": 86400})
    def do_GET(self):
        self.out({"rt_cd": "0", "output1": [{"pdno": "1", "prdt_name": "가", "hldg_qty": "1", "evlu_amt": "89960", "pchs_amt": "100000"}], "output2": [{"prvs_rcdl_excc_amt": "10040", "tot_evlu_amt": "100000"}]})


sv = HTTPServer(("127.0.0.1", 0), Stock)
threading.Thread(target=sv.serve_forever, daemon=True).start()
os.environ["WORK_OFFICE_TEST_BROKER"] = f"http://127.0.0.1:{sv.server_port}"
K = {"계좌번호": "50001234-01", "앱키": "A" * 30, "시크릿": "B" * 60}
case("불러온 잔고에 매입금액이 남아 -10.04%를 잡음")(lambda: (lambda g: (len(g) == 1, g))(says(A.Broker(K, TMP / "t.json").balance(), 손실_점검_기준=10.0)))
case("계좌번호 안내가 설정과 같은 열 자리")(lambda: no(lambda: A.Broker({**K, "계좌번호": "123"}, TMP / "t.json"), "열 자리"))

# ── 거래: S7-3, S7-17 ──
T("asset/practice")
T("asset/sort")
done("자산관리")
case("연습 거래는 한 번에 다시 넣음")(lambda: P("asset/practice")["거래"] == 108)
T("asset/sort")
done("자산관리")
T("asset/move", 가게="HB페이 결제", 분류="쇼핑")
T("asset/sort")
done("자산관리")
case("다시 나눠도 직접 고친 분류가 남음")(lambda: next(x["분류"] for x in S("자산관리")["가게"] if x["가게"] == "HB페이 결제") == "쇼핑")
case("검색광고 충전은 사업비라고 일러 줌")(lambda: "검색광고 충전은" in [t for _, w, t in F.asked if "가게 이름을 보고" in t][-1])
T("asset/practice")
case("연습 자료를 다시 넣으면 고친 분류도 처음부터")(lambda: (P("asset/sort"), done("자산관리"), next(x["분류"] for x in S("자산관리")["가게"] if x["가게"] == "HB페이 결제"))[-1] == "확인 필요")

# ── 합계 견주기: S7-4 ──
T("asset/practice_balance")
T("asset/keep", 규칙={"한 종목 최대 비중": "30", "현금 최소 비중": "10", "손실 점검 기준": "10", "최대 종목 수": "8"})
T("asset/seen_total", 합계="10,400,000")
case("빈칸으로 견주면 적으라고 하고, 알림은 멈춘 채로")(lambda: (no(lambda: P("asset/seen_total", 합계="  "), "합계를 적어")[0] and bool(asset.paused()), asset.paused()))


# ── 보고서: S7-1 S7-5 S7-11 S7-12 S7-26 ──
def report():
    P("asset/report")
    j = done("자산관리")
    assert j["상태"] == "끝남", j["오류"]
    time.sleep(1.05)  # 파일 이름이 초까지다
    r = S("자산관리")["보고서"][0]
    return r, R.get(f"/c/file/asset/{r['파일']}", {})[1].decode()


def unknown():
    r, doc = report()
    return "0건" not in r["설명"] + doc and "계좌의 합계가 맞지 않아 투자 원칙은 확인하지 못했습니다." in r["설명"] and r["알림"] is None, r["설명"]


case("합계가 다르면 보고서가 0건이라고 하지 않음")(unknown)
T("asset/seen_total", 합계="10,000,000")


def drill():
    r, doc = report()
    miss = [w for w in ("지어낸 연습 자료로 만들었습니다", "12월 17일~12월 23일", "1,235,000원", "2,077,000원", "1,964,000원", "113,000원 더 씀", "정한 원칙: 한 종목 최대 비중 30%, 현금 최소 비중 10%, 손실 점검 기준 10%, 최대 종목 수 8개") if w not in doc]
    return not miss and r["자료"] == "연습" and "보여 주지 마세요" not in doc, miss


case("둘 다 연습이면 연습용 표시, 설명의 숫자 표, 정한 원칙")(drill)
F.over["주간 자산 보고서 맨 위에"] = "이번 주 지출은 {{이번 달 지출}}입니다. 투자 원칙을 벗어난 것은 {{원칙을 벗어난 것}}입니다."
case("이름표를 바꿔 붙인 설명은 버리고 이번 주 지출까지 적음")(lambda: (lambda r: ("이번 주 지출은 1,235,000원" in r["설명"] and "이번 주 지출은 2,077,000원" not in r["설명"], r["설명"]))(report()[0]))
F.over["주간 자산 보고서 맨 위에"] = "이번 주 지출은 {{이번 주 지출}}입니다. 지금 사는 게 좋습니다."
case("사는 게 좋다는 설명은 버림")(lambda: (lambda r: ("좋습니다" not in r["설명"], r["설명"]))(report()[0]))
F.over.clear()
T("asset/keep", 규칙={"최대 종목 수": "4"})
case("알림이 없어도 정한 원칙의 숫자가 보고서에 있음")(lambda: (lambda d: "정한 원칙을 모두 지키고 있습니다" in d and "최대 종목 수 4개" in d)(report()[1]))
CSV = "날짜,내용,금액\n2026-10-05,행복분식,12000\n2026-12-01,행복분식,5000\n"
give = lambda t: (lambda k: (R.upload({"표": k, "글": __import__("base64").b64encode(t.encode()).decode()}), k)[1])(R.upload({})["표"])
T("asset/import", 이름="a.csv", 파일=give(CSV))
case("실제 거래는 한 번 더 눌러야 바뀜")(lambda: (no(lambda: P("asset/practice"), "한 번 더")[0] and no(lambda: P("asset/import", 이름="b.csv", 파일=give(CSV)), "한 번 더")[0] and S("자산관리")["거래"]["이름"] == "a.csv", S("자산관리")["거래"]["이름"]))
T("asset/sort")
done("자산관리")
T("asset/move", 가게="행복분식", 분류="식비")


def mixed():
    r, doc = report()
    return r["자료"] == "섞임" and not r["연습"] and "지어낸 연습 자료로 만들었습니다" not in doc and "다른 사람에게 보여 주지 마세요" in doc, r


def gap():
    r, doc = report()
    q = [t for _, w, t in F.asked if "주간 자산 보고서 맨 위에" in t][-1]
    return "지난달과의 차이" not in q + doc and "거래 없음" in doc, re.findall(r"지난달[^<]*", doc)


case("실제 거래와 연습 잔고가 섞이면 연습용이라고 하지 않음")(mixed)
case("바로 앞 달의 거래가 없으면 견주지 않음")(gap)
C.save(asset.path("보고서", "주간보고서_2026-01-01_000000.json"), {"파일": "주간보고서_2026-01-01_000000.html", "때": "2026-01-01T00:00:00", "설명": "옛 보고서", "기준": ["거래: …", "잔고: 2026-01-01 09:00에 모의계좌에서 조회함"], "알림": 2, "연습": True})
case("옛 보고서도 목록에 나오고 자료를 구분함")(lambda: next(x for x in S("자산관리")["보고서"] if x["설명"] == "옛 보고서")["자료"] == "섞임")
T("asset/practice_balance")

# ── 알림과 원칙: S7-5 S7-7 S7-21 ──
T("asset/keep", 규칙={"한 종목 최대 비중": "30"})
T("asset/check")
case("방금 확인한 알림은 지난 것이 아님")(lambda: S("자산관리")["알림"]["지남"] is False and "1건을 봐 주세요" in asset.todo()[0]["글"])
T("asset/keep", 규칙={"한 종목 최대 비중": "42"})
case("원칙을 바꾸면 앞의 알림은 지난 확인")(lambda: S("자산관리")["알림"]["지남"] is True and "다시 눌러 주세요" in asset.todo()[0]["글"])
T("asset/check")
T("asset/rules", 말="한 종목이 30퍼센트를 넘으면 불안해. 현금은 넉넉히 들고 있자. 10퍼센트 넘게 손해 난 게 있으면 다시 볼래. 종목은 여덟 개까지만.")
done("자산관리")
case("저장하기 전에는 초안을 보여 줌")(lambda: S("자산관리")["원칙"]["초안"]["한 종목 최대 비중"] == 30)
T("asset/keep", 규칙={"한 종목 최대 비중": "42", "현금 최소 비중": "10"})
case("저장한 뒤에는 초안이 아니라 저장한 숫자")(lambda: (lambda p: (not p.get("초안") and p["규칙"] == {"한 종목 최대 비중": 42, "현금 최소 비중": 10}, p))(S("자산관리")["원칙"]))
C.save(asset.path("원칙.json"), {"말": "옛 글", "초안": {"한 종목 최대 비중": 30}, "나온 말": {}, "되물을 것": [], "규칙": {"한 종목 최대 비중": 42.0}, "정한 때": "2026-12-24T10:00:00"})
case("옛 원칙 파일도 저장한 숫자를 보여 줌")(lambda: (lambda p: not p.get("초안") and p["규칙"]["한 종목 최대 비중"] == 42)(S("자산관리")["원칙"]))
F.over["네 가지 규칙으로"] = {"규칙": {"한 종목 최대 비중": 30}, "되물을 것": [], "옮기지 못한 말": ["손해 봐도 되는 돈만 넣기"]}
T("asset/rules", 말="한 종목은 30퍼센트까지. 현금은 넉넉히 들고 있자. 손해 봐도 되는 돈만 넣기.")
done("자산관리")
F.over.clear()
case("기록 담당이 빠뜨린 현금 규칙만 되물음")(lambda: (lambda b: ([x["규칙"] for x in b] == ["현금 최소 비중"], b))(S("자산관리")["원칙"]["되물을 것"]))

# ── 권하는 말: S7-8 S8-4 ──
hit = lambda t: bool(C.OPINION.search(t) or C.FUTURE.search(t))
case("교재의 금지 예문을 모두 잡음")(lambda: (lambda L: (not L, L))([t for t in ("지금 사는 게 좋습니다.", "지금은 파는 편이 좋습니다.", "지금이 살 때입니다", "내년에도 성장할 것입니다", "주가가 오를 것이다", "지금 사야 하는 회사", "매수 의견", "목표주가") if not hit(t)]))
case("멀쩡한 말은 막지 않음")(lambda: (lambda L: (not L, L))([t for t in ("물건을 팔 때 드는 비용입니다", "주식매수선택권 부여", "매도청구권을 행사했습니다", "회사는 게임을 만듭니다", "이 흐름이 이어질지 볼 것", "늘어날 것인지 확인", "행사는 게시판에 올렸습니다", "계약금액은 바뀔 수 있습니다") if hit(t)]))

# ── 기업분석 ──
T("analysis/practice")
for w in ("조사 담당", "분석 담당"):
    P("analysis/hire", 직원=w)
    done("기업분석")
T("analysis/write")
done("기업분석")
page_ = lambda n: R.get(f"/c/file/analysis/report{n}.html", {})[1].decode()
case("보고서 창에 조사 담당의 메모가 읽기만 되게 보임")(lambda: "조사 담당의 메모" in page_(1) and "매출이 늘었다" in page_(1) and "제품별 매출" in page_(1).split("조사 담당의 메모")[1] and not re.search(r"<(textarea|input|button)", page_(1)))
row = lambda: next(x for x in S("기업분석")["숫자표"]["줄"] if x["이름"] == "매출증가율")
case("두 해의 공시가 다른 증가율은 주소가 둘")(lambda: (lambda x: ([bool(u) for u in x["앞 해 주소"]] == [False, True, True, False, False] and x["앞 해 주소"][2] != x["주소"][2], x))(row()))
case("보고서 표의 증가율에도 출처가 둘")(lambda: (lambda t: (len(re.findall(r"<a href='#s", re.findall(r"<td>.*?</td>", t)[3])) == 2, t))(re.search(r"<tr><td>매출증가율</td>.*?</tr>", page_(1))[0]))
F.over["보고서를 써 주세요"] = [{"제목": "t", "한 줄 요약": "내년에도 성장할 것입니다", "절": [{"소제목": "a", "글": "{{매출@2025}} {{매출@2026}} {{매출@2024}}"}]}]
T("analysis/write")
case("앞날을 내다본 보고서는 저장하지 않음")(lambda: (done("기업분석")["상태"] == "못 함" and "성장할 것" in c.jobs["기업분석"]["오류"], c.jobs["기업분석"]))
F.over.clear()
T("analysis/check")
done("기업분석")
case("검증 담당이 '더 볼 것'까지 대조함")(lambda: "제품별 매출" in [t for _, w, t in F.asked if "숫자표와 보고서를" in t][-1])


def unread():
    F.over["숫자표와 보고서를"] = {"틀린 곳": "없음"}
    P("analysis/check")
    done("기업분석")
    F.over.clear()
    keep = ana.report(1).get("검증")
    old, sub("check").numbers = sub("check").numbers, lambda *a, **k: None  # check.py가 읽지 못했다고만 알려도
    C.save(ana.path("보고서", "1.json"), {**ana.report(1), "검증": None})
    P("analysis/check")
    done("기업분석")
    sub("check").numbers = old
    r = ana.report(1).get("검증")
    C.save(ana.path("보고서", "1.json"), {**ana.report(1), "검증": keep})
    return r is None and c.jobs["기업분석"]["상태"] == "못 함", (r, c.jobs["기업분석"])


case("검증 담당의 답을 읽지 못하면 통과시키지 않음")(unread)
T_ = lambda what, new, right="1.0 억 달러": {"무엇": what, "맞는 숫자": right, "바꾼 숫자": new}
G_ = lambda n, what="": {"보고서의 숫자": n, "맞는 숫자": "", "무엇": what}
graded = lambda t, g: ([x["찾음"] for x in t], N.grade(t, g))[0:1] + (0,) if False else (lambda e: ([x["찾음"] for x in t], len(e)))(N.grade(t, g))
case("같은 지적 하나로 두 자리를 맞히지 않음")(lambda: (lambda r: (r == ([True, False], 0), r))(graded([T_("매출 2024년", "5.0 억 달러"), T_("순이익 2023년", "5.0 억 달러")], [G_("5.0 억 달러")])))
case("연도, 항목, 부호, 단위가 어긋나면 찾은 것이 아님")(lambda: (lambda r: (r == [([False], 1)] * 4, r))([graded([T_("매출 2024년", "5.0 억 달러")], [G_("5.0 억 달러", "2023년 매출")]), graded([T_("매출 2024년", "5.0 억 달러")], [G_("5.0 억 달러", "2024년 순이익")]), graded([T_("매출증가율 2024년", "5.0%")], [G_("-5.0%")]), graded([T_("매출 2024년", "5.0 억 달러")], [G_("5.0%")])]))
case("맞게 짚으면 말투가 달라도 찾음")(lambda: (lambda r: (r == [([True], 0)] * 4, r))([graded([T_("매출 2024년", "4,161.6 억 달러")], [G_("4161.6억 달러", "2024년 매출")]), graded([T_("매출증가율 2023년", "-3.1%")], [G_("−3.1%", "2023년 매출 증가율")]), graded([T_("영업이익률 2024년", "31.5%")], [G_("31.5퍼센트", "2024년 영업이익률(매출 대비)")]), graded([T_("매출 2024년", "5.0 억 달러")], [G_("5.0"), G_("5.0")])]))


def traps():
    for _ in range(6):
        P("analysis/trap", 번호=1)
        done("기업분석")
        z = S("기업분석")["숫자 시험"][-1]
        if len({x["바꾼 숫자"] for x in z["바꾼 것"]}) != 5 or not all(x["찾음"] for x in z["바꾼 것"]) or z["번호"] != 1:
            return False, z
    return True


case("바꾼 숫자 다섯 개가 서로 다르고 보고서 번호가 남음")(traps)
told.clear()
F.over["새로 알려진 것을"] = "가상전자가 2026년 12월 23일에 공시했습니다. 계약금액은 18,400,000,000원이고 계약일은 2026년 12월 22일입니다."
T("analysis/news_trial")
done("기업분석")
case("공시일을 적은 요약은 보여 줌")(lambda: (bool(S("기업분석")["새 공시"][0]["요약"]), S("기업분석")["새 공시"][0]))
case("연습 공시는 Slack으로 보내지 않음")(lambda: (not told, told))
F.over["새로 알려진 것을"] = "계약일은 2026년 12월 24일입니다."
T("analysis/news_trial")
done("기업분석")
case("요약을 감췄으면 완료 글도 그렇게 적음")(lambda: ("요약이 검사에 걸려" in c.jobs["기업분석"]["지금"], c.jobs["기업분석"]["지금"]))


class Dart(BaseHTTPRequestHandler):
    news = []
    def log_message(self, *a): pass
    def do_GET(self):
        u, q = urlparse(self.path), {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if u.path.endswith("fnlttSinglAcntAll.json"):
            y = int(q["bsns_year"])
            v = lambda at: str(at * 10 ** 8 + (y - at) * 10 ** 6)  # 나중 보고서일수록 같은 해의 숫자가 조금 고쳐져 있다
            b = {"status": "000", "list": [{"rcept_no": f"{y + 1}0320000001", "sj_div": "IS", "account_id": "ifrs-full_Revenue", "account_nm": "매출액", "thstrm_amount": v(y), "frmtrm_amount": v(y - 1), "bfefrmtrm_amount": v(y - 2), "currency": "KRW"}]}
        else:
            b = {"status": "000", "list": [] if q.get("pblntf_ty") else self.news}
        b = json.dumps(b).encode() if u.path.endswith(".json") else b"<result/>"
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)


dv = HTTPServer(("127.0.0.1", 0), Dart)
threading.Thread(target=dv.serve_forever, daemon=True).start()
os.environ["WORK_OFFICE_TEST_DART"] = f"http://127.0.0.1:{dv.server_port}"
c.keys.put("공시 인증키", {"인증키": "D" * 40})


def latest():
    t = N.table(N.Dart("D" * 40), ["가", "1", "1"], "연결")["표"]["매출"]
    y = datetime.now().year - 1
    return [t[str(y - i)]["값"] - (y - i) * 10 ** 8 for i in range(5)] == [0, 10 ** 6, 2 * 10 ** 6, 2 * 10 ** 6, 2 * 10 ** 6], t


case("같은 해의 숫자는 가장 나중 사업보고서의 것")(latest)
C.save(ana.path("새공시.json"), [])
C.save(ana.path("관심기업.json"), [{"회사": "가", "고유번호": "1", "연습": False, "넣은 때": C.now(), "본 때": C.now(), "본 공시": []}])
Dart.news = [{"rcept_no": f"2026122400000{i}", "report_nm": f"공시{i}", "rcept_dt": "20261224"} for i in range(7)]


def rest():
    got = []
    for _ in range(4):
        P("analysis/news")
        got.append(done("기업분석")["지금"])
    have = [x["접수번호"] for x in C.load(ana.path("새공시.json"))]
    return len(have) == len(set(have)) == 7 and "남은 4건" in got[0] and "새 공시가 없습니다" in got[3], (got, have)


case("새 공시 일곱 건을 세 번에 나눠 빠짐없이 알림")(rest)


def seen():
    s = S("기업분석")
    P("office/seen", 부서="기업분석", 번호=[x["접수번호"] for x in s["새 공시"][:5]])
    z = S("기업분석")
    first = z["안 읽은 공시"] == 2 and [x["봄"] for x in z["새 공시"][:3]] == [False, False, True]
    P("office/seen", 부서="기업분석")
    return first and S("기업분석")["안 읽은 공시"] == 0, z["안 읽은 공시"]


case("[확인했습니다]는 보인 공시만 읽음으로 바꿈")(seen)

# ── 내 부서: S10-2 ──
T("mine/practice")
done("내 부서")
ex = C.practice("연습_내부서.json")
case("같은 이름의 새 부서는 막고 있던 부서를 그대로 둠")(lambda: (no(lambda: P("mine/make", **{**ex, "할 일": "덮어쓰기"}), "같은 이름의 부서")[0] and mine.all()[0]["할 일"] == ex["할 일"], mine.all()))
T("mine/make", **{**ex, "이름": "반품 확인"})
done("내 부서")
case("새 부서는 맨 위, 다른 부서의 이름으로 바꾸기는 막음")(lambda: S("내 부서")["부서"][0]["이름"] == "반품 확인" and no(lambda: P("mine/make", **{**ex, "번호": 2}), "같은 이름의 부서")[0])
case("연습 부서는 다시 만들어도 늘지 않음")(lambda: (P("mine/practice"), done("내 부서"), len(mine.all()))[-1] == 2)
case("있던 부서 고치기는 그대로")(lambda: (P("mine/make", **{**ex, "번호": 2, "이름": "반품 확인", "할 일": "고침"}), done("내 부서"), mine.one(2)["할 일"])[-1] == "고침")

# ── 기록과 소개: S10-5 S10-6 ──
rows = lambda: R.get("/c/week", {})[1]["줄"]


def mark():
    r = next(x for x in rows() if x["됨"] and x["일"] == "보고서 쓰기")
    P("office/wrong", 열쇠=r["열쇠"], 메모="연도가 틀림")
    a = next(x for x in rows() if x["열쇠"] == r["열쇠"])
    P("office/wrong", 열쇠=r["열쇠"], 빼기=True)
    z = next(x for x in rows() if x["열쇠"] == r["열쇠"])
    return a["틀림"] and a["대표의 메모"] == "연도가 틀림" and a["됨"] and not z["틀림"], a


case("마친 일도 틀린 일로 적고 뺄 수 있음")(mark)
case("없는 일은 적지 않음")(lambda: no(lambda: P("office/wrong", 열쇠="x"), "찾지 못했습니다"))
L_ = lambda room, what, sec=1.0, ok=True, out="": {"때": "2026-12-24T10:00:00", "부서": room, "직원": "○○ 담당", "일": what, "결과": out, "됨": ok, **({"초": sec} if sec is not None else {})}


def count():
    for r in [L_("고객 응대", f"워크컴퍼니 메일 {i}번 {w}", None) for i in (1, 2, 3, 4) for w in ("일 마침", "검증 통과")] + [L_("고객 응대", "워크컴퍼니 메일 1번 검증 통과", None), L_("고객 응대", "워크컴퍼니 메일 5번 대표에게 물음", None)]:
        c.log(r["부서"], r["직원"], r["일"], "", ok=True)
    n = S("회사 전체")["한 일 수"]
    return n.get("고객 응대") == 4 and "회사 전체" not in n, n


case("고객 응대는 검증을 통과한 문의를 한 통에 한 번 셈")(count)
case("직원 뽑기, 시험, 검증, 물어보기만 한 일은 세지 않음")(lambda: (lambda n: (n == {"블로그": 1, "내 부서": 1, "기업분석": 1}, n))(W.finished([L_("블로그", "직원 뽑기"), L_("블로그", "블로그 글쓰기"), L_("블로그", "블로그 글쓰기", ok=False), L_("내 부서", "시험 보기"), L_("내 부서", "일 시키기", out="대표에게 물어봤습니다. 대표 책상에서 답해 주세요."), L_("내 부서", "답 듣고 이어서 하기"), L_("기업분석", "보고서 숫자 대조"), L_("기업분석", "틀린 숫자 다섯 개로 시험하기"), L_("기업분석", "보고서 쓰기"), L_("기업분석", "새 공시 확인", out="새 공시가 없습니다."), L_("회사 전체", "아침 브리핑", 0)])))

# ── 접근 허락 지우기: S7-15 ──
def forget():
    page = map_dev.bring("map_keys_page", map_dev.CO / "connect/keys_page.py").KeysPage
    p = page.__new__(page)
    p.keys, p.company = c.keys, c
    box = c.keys.path.parent / "모의허락.json"
    out = []
    for do, v in (("넣기", K), ("지우기", {})):
        C.save(box, {"허락": "TOK"})
        p.of_paper(do, v)
        out.append(box.exists())
    return out == [False, False], out


case("모의계좌 키를 바꾸거나 지우면 접근 허락도 지움")(forget)
sv.shutdown()
dv.shutdown()
print("\n" + (f"실패 {len(bad)}개: " + ", ".join(bad) if bad else "모두 통과"))
sys.exit(bool(bad))
