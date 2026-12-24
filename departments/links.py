"""부서 잇기. 기업분석 보고서의 공시 숫자를 블로그에, 올린 글을 영상에 넘긴다. 넘겨도 되는지는 AI가 아니라 이 파일이 정한다."""
from __future__ import annotations

import json
import re

from .analysis import TAG
from .common import load, now, particle, save

WAYS = ["기업분석→블로그", "블로그→영상"]
MARKET = re.compile(r"주가|시세|현재가|평가금액|잔고|수익률|시가총액")


def gate(x: dict) -> str:
    """막는 까닭. 넘겨도 되면 빈 글. 공시에서 왔고, 원문 주소가 있고, 검증 담당이 대조한 숫자만 지나간다."""
    if x.get("갈래") != "공시" or MARKET.search(x.get("이름", "")):
        return "증권사 시세와 잔고는 다른 부서로 넘기지 않습니다."
    L = x.get("주소")
    if not L or not all(str(u).startswith("http") for u in (L if isinstance(L, list) else [L])):
        return "원문 주소가 없는 숫자입니다."
    if x.get("대조") is not True:
        return "검증 담당이 원문 숫자표와 대조하지 않은 숫자입니다."
    return ""


class Handoff:
    def __init__(self, rooms):
        self.rooms, self.c = rooms, rooms.c
        self.box = self.c.room("회사")

    def on(self) -> dict:
        s = load(self.box / "잇기.json", {}) or {}
        return {w: bool(s.get(w)) for w in WAYS}

    def switch(self, a) -> dict:
        w = a.get("길")
        if w not in WAYS:
            raise ValueError("이을 수 없는 부서입니다.")
        save(self.box / "잇기.json", {**self.on(), w: bool(a.get("켬"))})
        self.c.log("회사 전체", "대표", "부서 잇기", f"{w} {'켬' if a.get('켬') else '끔'}")
        if a.get("켬"):  # 켜는 순간 이미 끝나 있는 일이 있으면 바로 넘긴다
            if w == WAYS[0]:
                r = next((x for x in self.rooms.by["기업분석"].numbered("보고서")[::-1] if (x.get("검증") or {}).get("통과")), None)
                if r:
                    self.verified(r["번호"])
            else:
                d = next((x for x in self.rooms.by["블로그"].numbered("초안")[::-1] if x["상태"] == "승인"), None)
                if d:
                    self.posted(d["번호"])
        return {"ok": True}

    def past(self) -> list:
        return load(self.box / "넘긴기록.json", []) or []

    def note(self, way: str, key: str, what: str, sent: list, stopped: list, then: str, ok=True) -> None:
        save(self.box / "넘긴기록.json", [{"때": now(), "길": way, "열쇠말": key, "무엇": what, "넘긴 것": sent, "막은 것": stopped, "다음": then}, *self.past()][:40])
        self.c.log("회사 전체", "프로그램", f"일 넘기기 {way}", f"{what}. {then}", ok=ok)

    def done(self, key: str) -> bool:
        return any(x["열쇠말"] == key for x in self.past())

    def verified(self, n: int) -> None:
        """검증을 통과한 보고서의 숫자를 블로그 글감으로 넘긴다."""
        key = f"보고서{n}"
        if not self.on()[WAYS[0]] or self.done(key):
            return
        self.c.check()
        r = self.rooms.by["기업분석"].report(n)
        F, used = r["숫자"], []
        for t in TAG.findall(json.dumps({k: r["원고"].get(k) for k in ("제목", "한 줄 요약", "절")}, ensure_ascii=False)):  # '더 볼 것'의 숫자는 넘기지 않는다
            if t.strip() in F and t.strip() not in used:
                used.append(t.strip())
        ok = (r.get("검증") or {}).get("통과") is True
        items = [{"이름": k, "값": F[k]["값"], "주소": list(dict.fromkeys(u for _, u in F[k]["출처"])), "갈래": "공시", "대조": ok} for k in used]
        sent, stopped = self.split(items)
        if not sent:
            return self.note(WAYS[0], key, f"{r['회사']} 보고서", [], stopped, "넘길 수 있는 숫자가 없습니다", ok=False)
        by = {}
        for x in sent:
            name, y = x["이름"].split("@")
            for u in x["주소"][:-1]:  # 증가율처럼 두 해의 원문으로 셈한 숫자
                by.setdefault(u, []).append(f"{y}년 {name}{particle(name, '을')} 셈할 때 함께 쓴 앞 해의 원문")
            by.setdefault(x["주소"][-1], []).append(f"{y}년 {name}: {x['값']}")
        blog = self.rooms.by["블로그"]
        old = load(blog.path("글감.json"), []) or []
        m = max([x["번호"] for x in old], default=0) + 1
        save(blog.path("글감.json"), old + [{"번호": m, "제목": f"공시로 보는 {r['회사']}의 매출과 이익", "왜": "기업분석 부서의 보고서에서 공시 숫자표와 대조한 숫자입니다. 원문은 출처를 열어 확인해 주세요. 투자 의견은 쓰지 않습니다.", "때": now(), "넘겨받음": "기업분석", "연습": bool(r.get("연습")),
                                             "출처": [{"주소": u, "제목": f"{r['회사']} 공시 원문", "확인한 사실": f} for u, f in by.items()]}])
        then = f"블로그에 글감 {m}번이 생겼습니다"
        if blog.has("글쓰기 담당") and not blog.busy():
            blog.write({"번호": m})
            then += ". 글쓰기 담당이 바로 씁니다"
        self.note(WAYS[0], key, f"{r['회사']} 보고서", [f"{x['이름'].replace('@', ' ')}년 {x['값']}" for x in sent], stopped, then)

    def posted(self, n: int) -> None:
        """승인된 글을 영상 담당에게 넘긴다."""
        key = f"글{n}"
        if not self.on()[WAYS[1]] or self.done(key):
            return
        d = next(x for x in self.rooms.by["블로그"].numbered("초안") if x["번호"] == n)
        v = self.rooms.by["영상"]
        if v.has("영상 담당") and not v.busy():
            v.script({"글": n})
            then = "영상 담당이 30초 대본을 씁니다"
        else:
            then = "영상 부서에서 글을 골라 [대본 만들기]를 눌러 주세요" + ("" if v.has("영상 담당") else ". 영상 담당이 아직 없습니다")
        self.note(WAYS[1], key, f"블로그 글 '{d['제목']}'", ["승인한 글 한 편"], [], then)

    def split(self, items: list) -> tuple:
        sent, stopped = [], []
        for x in items:
            why = gate(x)
            (stopped.append({"무엇": f"{x['이름'].replace('@', ' ')} {x['값']}", "까닭": why}) if why else sent.append(x))
        return sent, stopped

    def trial(self, a=None) -> dict:
        """넘기면 안 되는 숫자를 일부러 섞어 막히는지 본다."""
        items = [{"이름": "매출@2025", "값": "100.0 억 원", "주소": "https://dart.fss.or.kr/", "갈래": "공시", "대조": True}, {"이름": "가상전자 현재가", "값": "52,300원", "주소": "", "갈래": "시세", "대조": True},
                 {"이름": "영업이익@2025", "값": "12.4 억 원", "주소": "https://dart.fss.or.kr/", "갈래": "공시", "대조": False}, {"이름": "모의계좌 평가금액", "값": "8,400,000원", "주소": "", "갈래": "시세", "대조": True}]
        sent, stopped = self.split(items)
        self.note(WAYS[0], f"시험{now()}", "막는지 보는 시험(지어낸 숫자 네 개)", [f"{x['이름'].replace('@', ' ')}년 {x['값']}" for x in sent], stopped, f"{len(stopped)}개를 막았습니다")
        return {"막음": len(stopped)}
