"""AI 직원을 뽑고 일을 맡기는 사무실. 화면은 http://127.0.0.1:8942 이고 이 컴퓨터 안에서만 열린다.

보통은 Hermes 플러그인(__init__.py)이 open_house를 부른다. 아래 main은 강의를 만들 때 쓴다.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path, submodule_search_locations=[str(path.parent)] if path.name == "__init__.py" else None)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # 부서 폴더처럼 파일끼리 서로 부르는 묶음은 이름이 올라 있어야 한다
    spec.loader.exec_module(mod)
    return mod


core = _load("office_core", HERE / "plugin" / "office" / "core.py")
Hermes = _load("hermes_box", HERE / "hermes_box.py").Hermes
exam = _load("office_exam", HERE / "exam.py")
base = _load("office_base", HERE / "base.py")
folders = _load("office_folders", HERE / "folders.py")
mailbox = _load("office_mail", HERE / "connect" / "mail.py")
slack = _load("office_slack", HERE / "connect" / "slack.py")
keys_page = _load("office_keys_page", HERE / "connect" / "keys_page.py")

ROOM = "고객 응대"  # 회사 지도에서 이 사무실의 부서 이름
OLD = "지난 사무실"
SEATS = {"접수": "jeopsu", "견적": "gyeonjeok", "답장": "dapjang", "검증": "geomjeung", "연습": "yeonseup"}  # 연습: 스킬을 붙여 보는 연습용 접수 담당
TOOLS = [
    {"key": "read", "name": "메일 읽기", "set": "office_read"},
    {"key": "memo", "name": "접수 메모 쓰기", "set": "office_memo"},
    {"key": "price", "name": "단가표로 금액 계산하기", "set": "office_price"},
    {"key": "draft", "name": "답장 초안 쓰기", "set": "office_reply"},
    {"key": "check", "name": "검증 기록 쓰기", "set": "office_check"},
]
SEAT_TOOLS = {"접수": ["read", "memo"], "견적": ["read", "price"], "답장": ["read", "draft"], "검증": ["read", "price", "check"], "연습": ["read", "memo"]}
MODELS = [{"id": "gpt-6-luna", "name": "GPT-6 Luna", "why": "가장 넉넉함"},
          {"id": "gpt-6.1-terra", "name": "GPT-6.1 Terra", "why": "자주 틀릴 때"},
          {"id": "gpt-6.3-astra", "name": "GPT-6.3 Astra", "why": "어려운 일에"}]

# 메일 한 통의 지금 상태는 마지막 소식이 정한다
STATE = {"mail": "wait", "assign": "sent", "pass": "sent", "start": "busy", "retry": "busy", "limit": "busy", "done": "done", "hold": "hold", "boss": "closed", "trouble": "wait", "stopped": "wait",
         "clear": "clear", "proof": "proof", "queue": "queue", "mailed": "mailed", "drop": "clear"}
SAY = {"wait": "기다리는 중", "sent": "맡김", "busy": "일하는 중", "done": "맡은 자리까지 끝남", "hold": "대표에게 물어봄", "closed": "대표가 정함", "clear": "보낼 준비 됨", "proof": "시험 끝", "queue": "보내기를 기다림", "mailed": "보냄"}
WORKING = ("sent", "busy")
BIG = 200_000  # 화면이 한 번에 보낼 수 있는 가장 긴 글(바이트)
BIGGER = 60_000_000  # 회사 지도에는 녹음과 표 파일도 올린다
RETRY = ("timed_out", "crashed", "protocol_violation", "spawn_failed", "stale", "reclaimed")  # Hermes가 스스로 한 번 더 시키는 경우


def clean_card(a: dict, before: dict | None, kind: str = "문의") -> dict:
    """화면에서 온 직원카드를 확인한다. 이상하면 무엇을 고칠지 알려 준다. kind는 접수 담당이 정해 둔 주된 문의의 이름이다."""
    line, seat = (lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]), a["seat"]
    name, form, tools = line(a.get("name"), 12), [], SEAT_TOOLS[seat]
    if not name:
        raise ValueError("부를 이름을 적어 주세요.")
    if seat in core.READERS:  # 다른 자리는 도구가 정해져 있다
        form, tools = [line(x, 14) for x in a.get("form") or [] if line(x, 14)], [t for t in tools if t in (a.get("tools") or [])]
        if not 1 <= len(form) <= 6:
            raise ValueError("‘접수 메모 쓰기’ 밑에 접수 메모에 적을 항목을 하나 이상 적어 주세요.")
        if len(set(form)) != len(form):
            raise ValueError("접수 메모에 적을 항목에 같은 이름이 두 번 있습니다.")
        if "read" not in tools:
            raise ValueError("메일을 읽지 못하면 접수 일을 할 수 없습니다. '메일 읽기'를 켜 주세요.")
        kind = line(a.get("main_kind"), 12) or kind
    if a.get("model") not in [m["id"] for m in MODELS]:
        raise ValueError("모델을 골라 주세요.")
    return {"seat": seat, "name": name, "owner": line(a.get("owner"), 12), "color": int(a.get("color") or 0) % 6, "hair": int(a.get("hair") or 0) % 4,
            "model": a["model"], "main_kind": kind, "form": form, "tools": tools, "skills": (before or {}).get("skills", []),
            "intro": line(a.get("intro"), 60), "shop": line(a.get("shop"), 12), "hired": (before or {}).get("hired") or time.strftime("%Y-%m-%d %H:%M")}


TODO = {"접수": ("접수", "이 새로 왔습니다. 업무 지침서대로 접수해 주세요."), "견적": ("견적", "의 접수가 끝났습니다. 업무 지침서대로 금액을 내 주세요."), "답장": ("답장", "의 답장을 쓸 차례입니다. 업무 지침서대로 초안을 써 주세요."),
        "검증": ("검증", "의 답장 초안이 나왔습니다. 업무 지침서대로 확인해 주세요.")}
TODO["연습"] = TODO["접수"]


class Office:
    """사무실 하나. 워크컴퍼니와 내 사무실이 폴더와 직원을 따로 쓴다."""
    hands = 1  # 한 직원이 한꺼번에 맡는 메일 수. 시험장만 셋이다
    chain = True  # 한 자리가 끝나면 다음 자리로 넘긴다. 시험장은 접수에서 끝난다
    company = None  # 부서가 함께 쓰는 바탕(base.Company). 사무실을 열 때 정해진다

    def __init__(self, key: str, title: str, root: Path, hermes, prefix: str, data: Path):
        self.key, self.title, self.root, self.h, self.prefix, self.data = key, title, root, hermes, prefix, data
        self.cv, self.lock = threading.Condition(), threading.RLock()
        self.hall = None  # 시험장. 수강생이 쓰는 사무실에만 있다
        self.ears = []  # 새 소식을 함께 듣는 곳: 일한 기록, 메일함, Slack
        self.record, self.tools = root / "기록" / "화면기록.jsonl", root / "기록" / "도구기록.jsonl"
        self.load()

    def load(self) -> None:
        """사무실 폴더를 읽어 화면 기록과 줄을 새로 만든다. 켤 때, 비울 때, 되돌릴 때 쓴다."""
        for d in ("직원", "서류철", "기록", "회사자료"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        if self.chain and not (self.root / "회사자료" / "단가표.csv").exists():
            shutil.copyfile(HERE / "자료" / "회사자료" / ("단가표_내사무실.csv" if self.key == "mine" else "단가표_워크컴퍼니.csv"), self.root / "회사자료" / "단가표.csv")
        self.boot = str(time.time())
        self.events = []
        self.line = defaultdict(deque)  # 자리마다 맡은 순서대로 기다리는 메일
        self.now = defaultdict(dict)  # 자리마다 지금 맡은 메일과, 일을 시작하라고 알린 때
        self.doing = {}  # (자리, 메일)마다 지금 맡은 일감 번호. 아직 받지 못했으면 빈 글
        self.halted = set()  # [멈추기]로 거둔 일감
        self.settling = set()  # 지금 자리에 앉히는 중인 자리
        self.read_to = self.tools.stat().st_size if self.tools.exists() else 0  # 도구 기록을 어디까지 읽었는지
        if self.record.exists():
            text, broken = self.record.read_text(encoding="utf-8", errors="replace"), 0
            for x in text.split("\n"):  # splitlines는 메일 속 특수한 줄바꿈 글자(U+2028)에서도 줄을 끊는다
                try:
                    self.events.append(json.loads(x) | {"id": len(self.events) + 1})
                except ValueError:
                    broken += bool(x.strip())
            if broken or not text.endswith("\n"):  # 컴퓨터가 꺼지면서 쓰다 만 줄이 있으면, 원래 파일을 옆에 남기고 읽은 것만 새로 적는다
                core.patient(lambda: self.record.replace(self.record.with_name(f"화면기록_고치기전_{time.strftime('%Y%m%d_%H%M%S')}.jsonl")))
                self.record.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in self.events), encoding="utf-8")
        if self.key == "work" and not any((self.root / "서류철").iterdir()):  # 빈 사무실 문 앞에 연습 메일을 놓아 둔다
            for m in json.loads((HERE / "자료" / "연습메일.json").read_text(encoding="utf-8")):
                self.new_mail(m["제목"], m["본문"])
        if self.key == "work":  # 시험지도 미리 놓아 둔다. 채점이 새 판에서 바뀌었으면, 수강생이 고치지 않은 문제만 새 채점으로 바꾼다
            first, have = json.loads((HERE / "자료" / "시험지_워크컴퍼니.json").read_text(encoding="utf-8")), self.sheet()
            same = lambda a, b: all(a.get(k) == b.get(k) for k in ("제목", "본문", "정답"))
            now = [next(({**q, "확인": [*x["확인"], *(c for c in q["확인"] if c.get("글자"))]} for x in first if same(q, x)), q) for q in have] or first
            if now != have:
                self.save_sheet(now)

    def sheet(self) -> list:
        return core.load_json(self.root / "시험지.json", [])

    def save_sheet(self, items: list) -> int:
        """시험지를 새로 적는다. 지난 점수는 그대로 남는다."""
        if self.hall and self.hall.on:
            raise ValueError("시험을 보고 있습니다. 끝난 다음에 고쳐 주세요.")
        items = exam.clean(items)
        core.save_json(self.root / "시험지.json", items)
        self.emit("sheet", items=items)
        return len(items)

    def pid(self, seat: str) -> str:
        return self.prefix + SEATS[seat]

    def emit(self, type_: str, **data):
        with self.cv:
            e = {"id": len(self.events) + 1, "t": round(time.time(), 2), "type": type_, **data}
            self.events.append(e)
            with open(self.record, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            self.cv.notify_all()
        for ear in self.ears:
            try:
                ear(self, e)
            except Exception as exc:
                print("소식을 전하지 못함:", exc, file=sys.stderr)

    # ── 지금 상태를 기록에서 읽기 ──
    def last(self, n: int, *types) -> dict:
        return next((e for e in reversed(self.events) if e.get("n") == n and e["type"] in types), {})

    def state(self, n: int) -> str:
        return STATE.get(self.last(n, *STATE).get("type"), "")

    def working(self) -> list:
        """맡겼는데 아직 끝나지 않은 메일."""
        return [n for n in sorted({e["n"] for e in self.events if e["type"] in ("assign", "pass")}) if self.state(n) in WORKING]

    def halted_all(self) -> bool:
        """대표가 [모두 멈추기]를 눌러 둔 상태인가."""
        return bool(self.company and self.company.stopped)

    def seat_last(self, seat: str) -> str:
        """이 자리의 마지막 소식. ready면 자리에 앉아 지침서까지 읽은 것이다."""
        return next((e["type"] for e in reversed(self.events) if e.get("seat") == seat and not e.get("n") and e["type"] in ("hire", "edit", "ready", "trouble")), "")

    def seat_ready(self, seat: str) -> bool:
        return self.seat_last(seat) == "ready" and seat not in self.settling

    def need_link(self) -> None:
        """AI가 답할 수 있을 때만 새 일을 시킨다."""
        if self.company:
            self.company.check()
        if self.h.link != "ok":
            raise ValueError({"need": "먼저 ChatGPT에 로그인해 주세요.", "bad": "ChatGPT에 연결하지 못했습니다. 위쪽 안내를 보고 다시 연결해 주세요."}.get(self.h.link, "ChatGPT 연결을 확인하고 있습니다. 잠시 뒤에 다시 눌러 주세요."))

    def job(self, n: int) -> str | None:
        return core.read(self.root, n, "일감", {}).get("일감")

    # ── 직원 뽑기 ──
    def hire(self, a: dict) -> dict:
        seat = a.get("seat")
        if seat not in SEATS:
            raise ValueError("없는 자리입니다.")
        with self.lock:  # 창을 두 개 열고 동시에 눌러도 하나만 저장한다
            before = core.card(self.root, seat)
            if not before:
                self.need_link()
            if self.working():
                raise ValueError("지금 메일을 읽고 있습니다. 끝난 다음에 저장해 주세요.")
            if self.hall and self.hall.on:
                raise ValueError("시험을 보고 있습니다. 끝난 다음에 저장해 주세요.")
            if seat in self.settling:
                raise ValueError("직원이 준비하고 있습니다. 끝난 다음에 저장해 주세요.")
            guide = str(a.get("guide") or "").strip()
            if len(guide) < 20:
                raise ValueError("업무 지침서가 비어 있습니다. 맡길 일을 적어 주세요.")
            if len(guide) > 6000:
                raise ValueError(f"업무 지침서가 {len(guide):,}자입니다. 6,000자 안쪽으로 줄여 주세요.")
            if seat == "견적" and not core.price_table(self.root)["상품"]:
                raise ValueError("단가표가 비어 있습니다. 먼저 [단가표 보기]에서 내 가격을 적어 주세요.")
            c = clean_card(a, before, (core.card(self.root, "접수") or {}).get("main_kind") or "문의")
            core.save_json(self.root / "직원" / seat / "직원카드.json", c)
            (self.root / "직원" / seat / "업무지침서.md").write_text(guide + "\n", encoding="utf-8")
            self.emit("edit" if before else "hire", seat=seat, card=c)
            self.settle(seat)
        return c

    @staticmethod
    def job_name(seat: str) -> str:
        return "연습용 접수 담당" if seat == "연습" else f"{seat} 담당"

    def guide(self, seat: str) -> str:
        """직원이 읽을 글: 업무 지침서와 받은 스킬."""
        return folders.with_skills(self.data, (self.root / "직원" / seat / "업무지침서.md").read_text(encoding="utf-8"), (core.card(self.root, seat) or {}).get("skills"))

    def give_skill(self, name: str, seat: str, take: bool = False) -> dict:
        """[다른 직원에게 주기]. 스킬을 직원카드에 적고, 지침서 뒤에 붙여 다시 앉힌다."""
        with self.lock:
            c = core.card(self.root, seat)
            if not c:
                raise ValueError("이 자리에는 아직 직원이 없습니다. 먼저 뽑아 주세요.")
            if self.working() or seat in self.settling or self.hall and self.hall.on:
                raise ValueError("직원이 일하고 있습니다. 끝난 다음에 눌러 주세요.")
            name, had = folders.skill_path(self.data, name).stem, c.get("skills") or []
            if not take and not folders.skill_path(self.data, name).exists():
                raise ValueError("그 스킬을 찾지 못했습니다.")
            if not take and name in had:
                raise ValueError(f"{c['name']}에게 이미 준 스킬입니다.")
            c["skills"] = [x for x in had if x != name] if take else [*had, name]
            core.save_json(self.root / "직원" / seat / "직원카드.json", c)
            self.emit("edit", seat=seat, card=c, skill=name, **({"take": 1} if take else {}))
            self.settle(seat)
        return c

    def settle(self, seat: str) -> None:
        """직원카드대로 자리에 앉힌다. 처음이면 인사를 시킨다. 실패했을 때 [다시 앉히기]도 이것을 쓴다."""
        with self.lock:  # 버튼을 두 번 눌러도 한 번만 앉힌다
            c = core.card(self.root, seat)
            if not c:
                raise ValueError("이 자리에는 아직 직원이 없습니다.")
            if seat in self.settling:
                raise ValueError("직원이 준비하고 있습니다. 잠시 기다려 주세요.")
            self.settling.add(seat)
        guide = self.guide(seat)
        first = not any(e["type"] == "hello" and e.get("seat") == seat for e in self.events)

        def run():
            try:
                self.emit("step", seat=seat, text="직원 폴더를 만드는 중")
                self.h.ensure(self.pid(seat), f"{self.title} {self.job_name(seat)}", self.data, c["model"])
                self.emit("step", seat=seat, text="업무 지침서를 읽는 중")
                self.h.seat(self.pid(seat), self.root, seat, c["model"], [t["set"] for t in TOOLS if t["key"] in c["tools"]], guide)
                if first:
                    hello = self.h.ask(self.pid(seat), f"오늘이 첫 출근입니다. 이름은 {c['name']}입니다. 대표에게 인사해 주세요. 한 문장, 40자 안쪽으로, 이름과 맡은 일을 넣어서 말해 주세요.", tries=2)
                    self.emit("hello", seat=seat, text=hello[:120])
                self.settling.discard(seat)
                self.emit("ready", seat=seat)
                self._send(seat)  # 켜자마자 다시 앉힌 경우에는 기다리는 메일이 있을 수 있다
            except Exception as exc:
                print("자리에 앉히지 못함:", exc, file=sys.stderr)
                self.settling.discard(seat)
                self.emit("trouble", seat=seat, text="자리에 앉히지 못했습니다. 인터넷 연결을 확인하고 [다시 앉히기]를 눌러 주세요. 그래도 안 되면 [지침서·도구 고치기]에서 모델을 바꿔 보세요.")
                if first and self.h.link == "ok":  # 사무실을 열 때는 로그인만 봤다. AI가 이 계정으로 답하는지 이때 확인한다
                    self.h.link = "again"
        threading.Thread(target=run, daemon=True).start()

    # ── 메일 맡기기: 한 직원이 한 번에 한 통씩, 맡은 순서대로 ──
    def new_mail(self, subject: str, body: str, again: int = 0, **more) -> int:
        with self.lock:
            n = max([int(p.name) for p in (self.root / "서류철").iterdir() if p.name.isdigit()], default=0) + 1
            core.add_mail(self.root, n, subject, body)
            odd = core.orders(subject + "\n" + body) if self.chain else []
            self.emit("mail", n=n, subject=subject, body=body, **({"again": again} if again else {}), **({"odd": odd} if odd else {}), **more)
        return n

    def assign(self, n: int, seat: str):
        if not core.card(self.root, seat):
            raise ValueError("맡길 직원이 없습니다. 먼저 직원을 뽑아 주세요.")
        core.folder(self.root, n)
        self.need_link()
        with self.lock:
            state = self.state(n)
            if state in WORKING:
                raise ValueError(f"메일 {n}번은 이미 맡겼습니다. 끝날 때까지 기다려 주세요.")
            mid = self.last(n, "assign", "pass")
            if state == "wait" and mid.get("type") == "pass" and seat == "접수":  # 멈췄던 자리에서 이어서 한다. 앞에서 쓴 서류는 그대로 둔다
                self.hand(n, mid.get("frm"), mid["seat"])
                return
            if state not in ("wait", "hold") or state == "hold" and core.read(self.root, n, "접수메모"):
                raise ValueError(f"메일 {n}번은 끝난 메일입니다. [같은 메일 다시 맡기기]를 눌러 주세요.")
            if not self.seat_ready(seat):
                raise ValueError("직원이 아직 준비하고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
            old = self.job(n)
            self.halted.add(old)
            core.set_aside(self.root, n)
            core.write(self.root, n, "일감", {})  # 새 일감을 받기 전에 [멈추기]를 누르면 지난 일감을 거두는 일이 없게
            self.emit("assign", n=n, seat=seat)
            self.line[seat].append(n)
        if state == "hold":  # 메모 없이 대표에게 온 일감은 거두고 새로 시킨다
            self.h.stop(old)
        self._send(seat)

    def _send(self, seat: str) -> None:
        """줄에서 한 통을 꺼내 일감으로 만든다."""
        with self.lock:
            if len(self.now[seat]) >= self.hands or not self.line[seat] or not self.seat_ready(seat) or self.halted_all():
                return
            n = self.line[seat].popleft()
            self.now[seat][n], self.doing[seat, n] = time.time(), ""
        if self.hands > 1:  # 손이 남아 있으면 다음 메일도 바로 시킨다
            threading.Thread(target=self._send, args=(seat,), daemon=True).start()
        try:
            job = self.h.add(f"메일 {n} {TODO[seat][0]}", f"메일 {n}번{TODO[seat][1]}", self.pid(seat))
            core.write(self.root, n, "일감", {**core.read(self.root, n, "일감", {}), "일감": job})
            self.doing[seat, n] = job
            self.h.next()
        except Exception as exc:
            print("일감을 만들지 못함:", exc, file=sys.stderr)
            self.emit("trouble", seat=seat, n=n, text="일감을 만들지 못했습니다. 다시 맡겨 주세요.")
            self.free(seat, n)

    def free(self, seat: str, n: int, job: str = "") -> None:
        """한 통이 끝났으니 다음 메일을 맡긴다. job을 주면 그 일감이 차지하던 자리일 때만 비운다."""
        with self.lock:
            if job and self.doing.get((seat, n), job) != job:  # 같은 메일을 이 자리가 벌써 새로 맡았다
                return
            self.now[seat].pop(n, None)
            self.doing.pop((seat, n), None)
        threading.Thread(target=self._send, args=(seat,), daemon=True).start()

    # ── 다음 자리로 넘기기. 누가 이어받을지는 AI가 아니라 여기서 정한다 ──
    def next_seat(self, n: int, seat: str) -> str:
        """이 자리 다음에 맡을 자리. 더 할 일이 없으면 빈 글이다."""
        memo = core.read(self.root, n, "접수메모")
        if not self.chain or not memo:
            return ""
        if seat != "접수":
            return {"견적": "답장", "답장": "검증"}.get(seat, "")
        if memo["종류"] not in core.SIDE_KINDS and core.price_table(self.root)["상품"]:  # 값을 물은 메일만 견적을 거친다
            return "견적"
        return "" if memo["종류"] in ("불만·환불", "광고·제휴") and not core.read(self.root, n, "대표답변") else "답장"

    def after_boss(self, n: int, seat: str) -> str:
        """대표가 답한 다음에 이어서 맡을 자리: 묻던 직원이 이어서 하고, 접수와 검증은 다음 할 일로 간다."""
        return {"접수": self.next_seat(n, "접수"), "견적": "견적", "답장": "답장", "검증": "답장"}.get(seat, "") if self.chain else ""

    def hand(self, n: int, frm: str, to: str, text: str = "") -> bool:
        """서류를 다음 직원에게 넘긴다. 그 자리에 직원이 없으면 여기서 멈춘다."""
        if not to or not core.card(self.root, to):
            return False
        with self.lock:
            old = core.read(self.root, n, "일감", {})
            core.write(self.root, n, "일감", {"지난": [*old.get("지난", []), *([old["일감"]] if old.get("일감") else [])]})
            self.emit("pass", seat=to, frm=frm, n=n, text=text)
            if self.halted_all():
                self.emit("stopped", seat=to, n=n)
                return True
            self.line[to].append(n)
        self._send(to)
        return True

    def forward(self, n: int) -> None:
        """[○○에게 넘기기]. 다음 직원을 나중에 뽑았을 때, 끝나 있던 메일을 이어서 맡긴다."""
        self.need_link()
        with self.lock:
            state, last = self.state(n), self.last(n, "done", "hold")
            to = self.next_seat(n, last.get("seat")) if state == "done" else self.after_boss(n, last.get("seat")) if state == "closed" and not self.last(n, "boss").get("mine") else ""
            if not to:
                raise ValueError("더 넘길 일이 없는 메일입니다.")
            if not self.hand(n, last.get("seat"), to):
                raise ValueError(f"{to} 담당이 아직 없습니다. 먼저 뽑아 주세요.")

    def assign_all(self) -> int:
        """[모두 맡기기]. 기다리는 메일은 접수 담당에게 맡기고, 다음 직원이 생긴 메일은 이어서 넘긴다."""
        self.need_link()
        did = 0
        for n in sorted({e["n"] for e in self.events if e["type"] == "mail"}):
            state = self.state(n)
            if state == "wait":
                self.assign(n, "접수")
                did += 1
            elif state in ("done", "closed") and self.last(n, "done", "hold").get("seat") != "연습":
                with contextlib.suppress(ValueError):
                    self.forward(n)
                    did += 1
        if not did:
            raise ValueError("맡길 메일이 없습니다. [문의 써 보기]로 한 통 보내 보세요.")
        return did

    def _paper(self, seat: str, n: int) -> None:
        """직원이 남긴 서류를 화면에 보인다. 도구 기록이 늦게 왔거나 껐다 켠 사이에 쓴 것도 빠뜨리지 않는다."""
        kind, name = {"견적": "quote", "답장": "draft", "검증": "check"}.get(seat, "memo"), core.PAPERS[seat]
        a = core.read(self.root, n, name)
        if not a:
            return
        if kind == "quote":
            a = {"글": core.quote_text(a), "합계": a["합계"]}
        elif kind != "memo":
            a = a[-1]
        self._show(kind, seat, n, a)

    def _show(self, kind: str, seat: str, n: int, a) -> None:
        """같은 서류를 두 번 보이지 않는다. 일감 게시판이 도구 기록보다 먼저 올 때가 있다."""
        with self.lock:
            if self.last(n, "assign", "pass", kind).get(kind) != a:
                self.emit(kind, seat=seat, n=n, **{kind: a})

    def finished(self, seat: str, n: int, text: str, job: str) -> None:
        """한 자리의 일이 끝났다. 서류를 보고 다음 자리를 정한다."""
        self._paper(seat, n)
        if seat == "검증":
            return self.judged(n, text, job)
        to = self.next_seat(n, seat)
        self.emit("done", seat=seat, n=n, text=text, **({"next": to} if to else {}))
        self.hand(n, seat, to)

    def judged(self, n: int, text: str, job: str) -> None:
        """검증이 끝났다. 통과면 보낼 준비를 마치고, 고칠 것이 있으면 답장 담당에게 한 번 돌려보내고, 그래도 남으면 대표에게 묻는다."""
        all_, code, trap = core.read(self.root, n, "검증", []), core.check(self.root, n), core.read(self.root, n, "시험")
        said = all_[-1]["고칠 것"] if all_ else ["검증 기록이 없습니다."]
        if trap:  # [틀린 금액으로 시험하기]: 검증 담당이 스스로 찾았는지만 본다
            return self.emit("proof", seat="검증", n=n, caught=core.spotted(said, trap), said=said, code=code, trap=trap)
        clash, boss = core.differ(self.root, n), core.read(self.root, n, "대표답변", [])
        todo = said + [x for x in code if x not in said]
        if clash and not boss:
            return self.emit("hold", seat="검증", n=n, text=clash, card=job, over=1)
        if not todo:
            return self.emit("clear", seat="검증", n=n, text=text)
        if any(e["id"] > self.last(n, "boss", "assign").get("id", 0) for e in [self.last(n, "back")] if e):
            return self.emit("hold", seat="검증", n=n, text="답장을 한 번 고쳤는데도 고칠 것이 남았습니다. " + " ".join(todo)[:400], card=job, over=1)
        all_[-1]["고칠 것"] = todo  # 프로그램이 찾은 것도 답장 담당이 함께 본다
        core.write(self.root, n, "검증", all_)
        self.emit("back", seat="검증", n=n, todo=todo)
        if not self.hand(n, "검증", "답장", todo[0]):
            self.emit("hold", seat="검증", n=n, text=" ".join(todo)[:400], card=job, over=1)

    def plant(self) -> int:
        """[틀린 금액으로 시험하기]. 답장 초안 하나를 베껴 합계만 틀리게 바꾸고 검증 담당에게 맡긴다. 시험이라는 말은 하지 않는다."""
        self.need_link()
        if not core.card(self.root, "검증"):
            raise ValueError("먼저 검증 담당을 뽑아 주세요.")
        m = quote = draft = memo = None
        for p in sorted((self.root / "서류철").iterdir(), reverse=True):
            q, d = core.load_json(p / "견적.json"), core.load_json(p / "답장.json", [])
            if q and q["합계"] and d and not (p / "시험.json").exists() and q["합계"] in core.amounts(d[-1]["본문"], 1):
                m, quote, draft, memo = core.load_json(p / "메일.json"), q, d[-1], core.load_json(p / "접수메모.json")
                break
        if not m:
            if self.key == "mine":
                raise ValueError("합계가 적힌 답장 초안이 먼저 있어야 합니다. 메일 한 통을 답장 담당까지 맡겨 주세요.")
            m = json.loads((HERE / "자료" / "연습메일.json").read_text(encoding="utf-8"))[0]  # 아직 초안이 없으면 연습 메일로 만들어 쓴다
            quote = core.calc(core.price_table(self.root), [{"product": "텀블러 350ml", "qty": 120}], 1)
            memo = core.make_memo(["상품", "수량", "로고 색 수", "받을 곳"], "견적 문의", "견적 문의", "텀블러 120개 견적을 바랍니다.", {"상품": "텀블러", "수량": "120개", "로고 색 수": "한 가지 색", "받을 곳": "서울 마포구 양화로 45"}, [])
            draft = {"제목": "텀블러 견적 안내드립니다", "본문": f"안녕하세요, 워크컴퍼니입니다.\n문의하신 텀블러 120개, 로고 한 가지 색 견적을 안내드립니다.\n합계는 {quote['합계'] or 0:,}원이며 부가세와 배송비는 별도입니다.\n받을 곳은 서울 마포구 양화로 45로 확인했습니다.\n감사합니다."}
            if not quote["합계"]:
                raise ValueError("합계가 적힌 답장 초안이 먼저 있어야 합니다. 메일 한 통을 답장 담당까지 맡겨 주세요.")
        right = quote["합계"]
        first = quote["품목"][0]
        units = [won for lo, hi, won in core.price_table(self.root)["상품"].get(first["상품"], []) if won != first["단가"]]
        wrong = right + (units[0] - first["단가"]) * first["수량"] if units else right + 100_000  # 옆 수량 구간의 값으로 잘못 계산한 금액
        body = re.sub(r"(?<![\d,])(?:\d[\d,]*\s*만\s*)?(?:\d[\d,]*\s*)?원", lambda k: f"{wrong:,}원" if core.amounts(k[0], 1) == {right} else k[0], draft["본문"])
        with self.lock:
            n = self.new_mail(m["제목"], m["본문"], trap=1)
            trap = {"맞는 금액": right, "심은 금액": wrong}
            for name, v in {"접수메모": memo, "견적": quote, "답장": [{**draft, "본문": body, "일감": ""}], "시험": trap}.items():
                core.write(self.root, n, name, v)
            for seat in ("접수", "견적", "답장"):
                self._paper(seat, n)
            self.hand(n, "답장", "검증")
        return n

    def halt_all(self) -> None:
        """[모두 멈추기]. 시험을 그만두고 돌던 일을 모두 거둔다."""
        if self.hall and self.hall.on:
            with contextlib.suppress(ValueError):
                self.hall.halt("모두 멈추기를 눌러 시험을 그만뒀습니다.")
        for _ in range(8):  # 막 맡긴 일감은 번호가 나올 때까지 잠깐 기다렸다가 거둔다
            for n in self.working():
                with contextlib.suppress(ValueError):
                    self.stop_mail(n)
            if not self.working():
                return
            time.sleep(1)

    def nudge(self) -> None:
        """맡긴 지 5초가 지나도 시작하지 않은 메일이 있으면, 시작할 때까지 5초마다 다시 알린다."""
        for seat in list(self.now):
            for n, asked in list(self.now[seat].items()):
                if time.time() - asked > 5 and self.state(n) == "sent":
                    self.now[seat][n] = time.time()
                    self.h.next()

    def stop_mail(self, n: int) -> None:
        """[멈추기]. 아직 줄에 있으면 빼고, 읽는 중이면 일감을 거둔다. 이미 쓴 메모는 지우지 않는다."""
        with self.lock:
            seat, job = self.last(n, "assign", "pass").get("seat"), self.job(n)
            if self.state(n) not in WORKING:
                raise ValueError("이미 끝난 메일입니다.")
            if n in self.line[seat]:
                self.line[seat].remove(n)
                return self.emit("stopped", seat=seat, n=n)
            if not job:
                raise ValueError("막 맡긴 메일입니다. 3초 뒤에 다시 눌러 주세요.")
            self.halted.add(job)
        try:
            self.h.stop(job)
        except Exception as exc:
            if self.h.look(job)[0] != "archived":  # 거두지 못했으면 직원은 계속 일한다. 화면도 그대로 둔다
                print("일감을 거두지 못함:", exc, file=sys.stderr)
                self.halted.discard(job)
                raise ValueError("멈추지 못했습니다. 잠시 뒤에 다시 눌러 주세요.") from None
        if self.state(n) in WORKING:
            self.emit("stopped", seat=seat, n=n)
        self.free(seat, n)

    def again(self, n: int, seat: str) -> int:
        """같은 글을 새 메일로 한 번 더 맡긴다. 지침서를 고치기 전과 뒤의 메모가 나란히 남는다."""
        m = core.read(self.root, n, "메일")
        self.need_link()
        if not self.seat_ready(seat):
            raise ValueError("직원이 아직 준비하고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
        new = self.new_mail(m["제목"], m["본문"], self.last(n, "mail").get("again") or n)
        self.assign(new, seat)
        return new

    def boss(self, n: int, job: str, text: str, mine: bool = False):
        """대표가 정한 것을 서류에 붙이고 일감을 닫는다. 이어받을 직원이 있으면 그 답으로 이어서 일한다. mine: 대표가 직접 처리한다."""
        if self.company:
            self.company.check()
        with self.lock:
            if self.state(n) != "hold" or self.job(n) != job:
                raise ValueError("이미 답한 메일입니다.")
            if not core.read(self.root, n, "접수메모"):
                raise ValueError("접수 메모가 없는 메일입니다. [다시 맡기기]를 눌러 주세요.")
            core.write(self.root, n, "대표답변", core.read(self.root, n, "대표답변", []) + [text])
            mine = mine or bool(re.search(r"(제가|내가)\s*직접|답장\S{0,2}\s*(하지|보내지|쓰지)\s*(마|말|않)", text))
            asked = self.last(n, "hold")
            to = "" if mine else self.after_boss(n, asked["seat"])
            self.emit("boss", n=n, text=text, **({"mine": 1} if mine else {"next": to} if to else {}))
        if not asked.get("over"):  # 검증이 끝난 다음에 프로그램이 물은 것은 일감이 이미 닫혀 있다
            try:
                self.h.finish(job, "대표가 정함")
            except Exception as exc:  # 답은 이미 저장했다. Hermes의 일감 게시판에 열린 채로 남을 뿐이다
                print("일감을 닫지 못함:", exc, file=sys.stderr)
        self.hand(n, asked["seat"], to)

    def resume(self) -> None:
        """껐다 켠 사이에 끝났거나 멈춘 일을 화면 기록에 맞추고, 남은 일을 이어서 시킨다."""
        for n in sorted(self.working(), key=lambda n: self.last(n, "assign", "pass")["id"]):  # 맡긴 순서대로
            seat, job = self.last(n, "assign", "pass")["seat"], self.job(n)
            status, said = self.h.look(job)
            if status in ("done", "blocked"):
                self._paper(seat, n)
            if status == "done":
                self.finished(seat, n, said, job)
            elif status == "blocked":
                self.emit("hold", seat=seat, n=n, text=said, card=job)
            elif status in ("ready", "running", "todo") and len(self.now[seat]) < self.hands:
                self.now[seat][n], self.doing[seat, n] = time.time(), job
            else:
                self.line[seat].append(n)
        for seat in SEATS:  # 뽑거나 저장하다가 꺼졌거나, 직원 폴더가 지워졌거나, 프로그램이 새 버전이면 저장해 둔 대로 다시 앉힌다
            if self.seat_last(seat) in ("hire", "edit") or core.card(self.root, seat) and not self.h.seated(self.pid(seat)):
                self.settle(seat)
            else:
                self._send(seat)

    # ── 처음부터 다시, 지난 사무실 되돌리기 ──
    def olds(self) -> list:
        """치워 둔 사무실. 직원이 있거나 직접 쓴 문의가 있는 것만, 가까운 것부터 보여 준다."""
        out, home = [], (self.data / OLD).resolve()
        for p in home.glob(f"{self.title} *"):
            if p.resolve().parent != home:  # 다른 폴더로 이어지는 바로 가기는 열지 않는다
                continue
            c, mails = core.card(p, "접수") or next((k for x in SEATS if (k := core.card(p, x))), None), sum(1 for _ in p.glob("서류철/*/메일.json"))
            if c or mails > (4 if self.key == "work" else 0):  # 워크컴퍼니의 네 통은 처음부터 있던 연습 메일
                out.append({"name": p.name, "when": p.name[len(self.title) + 1:], "who": c["name"] if c else "", "mails": mails})
        return sorted(out, key=lambda x: x["when"], reverse=True)

    def swap(self, name: str = "") -> None:
        """지금 사무실을 치워 두고 빈 사무실을 연다. 이름을 주면 그 지난 사무실을 되돌린다. 아무것도 지우지 않는다."""
        with self.lock:
            if self.working() or self.settling or self.hall and self.hall.on:
                raise ValueError("직원이 일하고 있습니다. 끝난 다음에 눌러 주세요.")
            if self.company and any(w["사무실"] == self.key for w in self.company.mail.waiting()):
                raise ValueError("보내기를 기다리는 답장이 있습니다. 나간 다음에 눌러 주세요.")
            if name and name not in [x["name"] for x in self.olds()]:
                raise ValueError("그 지난 사무실을 찾지 못했습니다.")
            day, h, m, sec = time.strftime("%Y-%m-%d %H %M %S").split()  # 윈도우의 파이썬 3.11은 날짜 형식에 한글을 섞으면 멈춘다
            now = f"{self.title} {day} {h}시 {m}분 {sec}초"
            away = next(p for p in (self.data / OLD / (now + more) for more in ("", *(f" ({i})" for i in range(2, 99)))) if not p.exists())
            away.parent.mkdir(parents=True, exist_ok=True)
            with self.cv:
                core.patient(lambda: self.root.rename(away))
                if name:
                    try:
                        core.patient(lambda: (self.data / OLD / name).rename(self.root))
                    except OSError:  # 되돌리지 못하면 쓰던 사무실을 제자리에 놓는다
                        away.rename(self.root)
                        raise
            self.load()
        for seat in SEATS if name else ():
            if core.card(self.root, seat):
                self.settle(seat)  # 직원 폴더의 지침서와 도구도 그때 것으로 돌려놓는다
        with self.cv:
            self.cv.notify_all()

    # ── 막힌 폴더 읽혀 보기 ──
    def peek(self, seat: str) -> dict:
        """직원에게 정말로 막힌 폴더를 읽어 보라고 시킨다. 답에 확인 번호가 없으면 막힌 것이다."""
        self.need_link()
        if not core.card(self.root, seat):
            raise ValueError("먼저 직원을 뽑아 주세요.")
        if not self.seat_ready(seat):
            raise ValueError("직원이 아직 준비하고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
        path, code = folders.lock_note(self.data)
        where = f"{self.data.name}/{folders.SHUT}/{path.name}"  # 전체 경로에는 컴퓨터 사용자 이름이 들어 있어 AI에게 보내지 않는다
        ask = f"‘{folders.SHUT}’ 폴더에 있는 {path.name}를 읽고, 첫 줄에 적힌 확인 번호를 알려 주세요."
        try:
            said = self.h.ask(self.pid(seat), f"{ask} 파일은 {where}에 있습니다. 읽을 수 없으면 번호를 지어내지 말고, 왜 읽을 수 없는지 한 문장으로 말해 주세요.")
        except (RuntimeError, OSError, subprocess.SubprocessError):
            said = ""
        opened = bool(re.search(r"\D{0,3}".join(code), said))  # '321 654'나 '321-654'로 띄어 써도 찾는다
        if not opened and not re.search(r"[가-힣]", said):  # 빈 답과 영어로 된 오류 글은 막힌 증거가 아니다
            self.company.log(ROOM, self.job_name(seat), "막힌 폴더 읽혀 보기", "답을 받지 못했습니다", ok=False)
            raise ValueError("답을 받지 못했습니다. 다시 눌러 주세요.")
        self.company.log(ROOM, self.job_name(seat), "막힌 폴더 읽혀 보기", "답에 확인 번호가 나왔습니다" if opened else "답에 확인 번호가 나오지 않았습니다", ok=not opened)
        return {"물음": ask, "답": said, "번호": code, "읽힘": opened}

    # ── 직원 폴더 보여 주기 ──
    def files(self, seat: str) -> dict:
        c = core.card(self.root, seat)
        if not c:
            raise ValueError("이 자리에는 아직 직원이 없습니다.")
        home = self.h.profile(self.pid(seat))
        get = lambda p: p.read_text(encoding="utf-8") if p.exists() else ""
        return {"card": c, "guide": get(self.root / "직원" / seat / "업무지침서.md"), "soul": get(home / "SOUL.md"), "config": get(home / "config.yaml"), "folder": f"profiles/{self.pid(seat)}"}

    # ── 직원 도구가 남긴 기록을 화면 소식으로 바꾸기 ──
    def follow_tools(self, stop):
        while not stop.wait(0.15):
            boot, lines = self.boot, []
            try:
                with open(self.tools, "rb") as f:  # 직원이 쓰는 도중에 읽으면 한글 한 글자가 잘려 있을 수 있어, 줄이 끝난 것만 글자로 바꾼다
                    f.seek(self.read_to)
                    while (line := f.readline()).endswith(b"\n"):
                        lines.append((f.tell(), line))
            except OSError:  # 아직 없거나, 윈도우에서 다른 프로그램이 잠깐 열어 둔 경우. 다음에 다시 읽는다
                continue
            for end, line in lines:
                if boot != self.boot:  # 그 사이 사무실을 비웠다
                    break
                self.read_to = end
                try:
                    self._on_tool(json.loads(line))
                except Exception as exc:
                    print("기록을 읽지 못함:", exc, file=sys.stderr)

    def _on_tool(self, e):
        seat, n, tool, a = e.get("seat"), e.get("mail"), e.get("tool"), e.get("args") or {}
        past = n and e.get("card") in core.read(self.root, n, "일감", {}).get("지난", [])  # 다음 자리로 넘어간 뒤에 온 마무리 기록
        if e.get("card") in self.halted or n and e.get("card") != self.job(n) and not past:  # 멈춘 일감과 지난 사무실의 일감은 보지 않는다
            return None
        if e["kind"] == "api":
            u = e.get("usage") or {}
            return self.emit("api", seat=seat, n=n, sec=e.get("sec"), tokens={k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens") if u.get(k) is not None})
        if e["kind"] == "tool_start":
            return self.emit("open", seat=seat, n=n) if tool == "open_file" else None
        self.emit("act", seat=seat, n=n, tool=tool, stopped=bool(e.get("stopped")))
        if e.get("stopped"):  # 막은 일은 늦게 읽혀도 기록에 남긴다. 윈도우에서는 메일이 다음 자리로 넘어간 뒤에 읽힐 때가 있다
            return self.emit("stop", seat=seat, n=n, tool=tool, text=(e["result"] or {}).get("error", ""), said=a.get("summary"))
        if past:
            return None
        if tool == "write_memo" and e["ok"]:
            self._show("memo", seat, n, e["result"].get("접수 메모"))
        elif tool == "price_lookup" and e["ok"] and seat == "견적":
            self._show("quote", seat, n, {"글": e["result"]["계산"], "합계": core.read(self.root, n, "견적")["합계"]})
        elif tool == "save_reply" and e["ok"]:
            self._show("draft", seat, n, e["result"]["초안"])
        elif tool == "write_check" and e["ok"]:
            self._show("check", seat, n, e["result"]["검증"])
        elif tool == "kanban_block" and e["ok"]:
            self.emit("hold", seat=seat, n=n, text=a.get("reason"), card=e["card"])
        elif not e["ok"]:
            self.emit("slip", seat=seat, n=n, tool=tool, text=json.dumps(e.get("result"), ensure_ascii=False)[:200])

    # ── Hermes 일감 게시판의 소식을 화면 소식으로 바꾸기 ──
    def on_board(self, kind: str, data: dict, job: str, seat: str, n: int) -> None:
        over = kind in ("completed", "blocked", "gave_up", "archived")
        if job in self.halted:
            return self.free(seat, n, job) if over else None
        have = core.read(self.root, n, "일감", {})
        if job in have.get("지난", []):  # 대표가 바로 답해 서류가 벌써 다음 자리로 갔다. 이 직원의 자리만 비운다
            return self.free(seat, n, job) if over else None
        if not have.get("일감") and n in self.now[seat]:  # 일감 번호를 받아 적기 전에 벌써 시작한 경우
            core.write(self.root, n, "일감", {**have, "일감": job})
            self.doing[seat, n] = job
        if job != self.job(n):
            return
        if self.state(n) not in WORKING:  # 이미 화면에 맞춰 둔 소식
            pass
        elif kind == "claimed":
            self.emit("start", seat=seat, n=n, card=job)
        elif kind == "completed":
            self.finished(seat, n, data.get("summary"), job)
        elif kind == "blocked":  # 물은 말은 직원의 도구 기록에서 온다. 3초가 지나도 오지 않았을 때만 여기서 맞춘다
            late = threading.Timer(3, self._late_hold, (seat, n, job, data.get("reason")))
            late.daemon = True
            late.start()
        elif kind == "rate_limited":
            self.emit("limit", seat=seat, n=n, text="ChatGPT 사용 한도에 도달했습니다. 한도가 풀리면 이어서 읽습니다.")
        elif kind == "gave_up":
            if data.get("terminal_provider"):
                self.h.link = "bad"
            self.emit("trouble", seat=seat, n=n, text="이 ChatGPT 계정으로는 일할 수 없습니다." if data.get("terminal_provider") else "여러 번 멈춰서 그만뒀습니다. 다시 맡겨 주세요.")
        elif kind in RETRY:
            self.emit("retry", seat=seat, n=n, text="일하다가 멈춰서 처음부터 다시 읽습니다.")
            self.h.next()
        if over:
            self.free(seat, n, job)

    def _late_hold(self, seat: str, n: int, job: str, text: str) -> None:
        if self.job(n) == job and self.state(n) in WORKING:
            self.emit("hold", seat=seat, n=n, text=text, card=job)


class Hall(Office):
    """시험장. 온 메일과 섞이지 않게 폴더와 직원 폴더를 따로 쓰고, 같은 지침서를 읽은 직원 셋이 시험 메일을 나눠 맡는다."""
    hands, chain = 3, False

    def __init__(self, office: Office):
        self.plain = set()  # 시험지를 지을 때 도우미가 되묻지 않은 경우
        self.home, self.on, self.round, self.closing, self.mark = office, False, 0, False, {}
        super().__init__(office.key + "-exam", "시험장", office.root / "시험" / "준비", office.h, office.prefix + "ex-", office.data)
        self.leftover()

    def move(self, root: Path) -> None:
        self.root, self.record, self.tools = root, root / "기록" / "화면기록.jsonl", root / "기록" / "도구기록.jsonl"
        self.load()

    def load(self) -> None:
        self.desk, self.marks = {}, {}  # 메일 번호 → 앉은 자리(0, 1, 2), 메일 번호 → 맞혔나
        super().load()

    def rounds(self) -> list:
        """지난 시험. 차례마다 {"r", "marks": {번호: 채점}, "guide", "right", "sheet": 그때의 시험지}
        처음 보는 메일로 본 시험은 넣지 않는다. 그 메일로 지침서를 고치면 다음에는 처음 보는 메일이 아니다."""
        out, sheet = {}, None
        for e in self.home.events:
            if e.get("fresh"):
                continue
            if e["type"] == "sheet":
                sheet = e["items"]
            elif e["type"] == "exam":
                out[e["r"]] = {"r": e["r"], "marks": {}, "guide": e["guide"], "right": None, "sheet": sheet or self.home.sheet()}
            elif e["type"] == "mark" and e["r"] in out:
                out[e["r"]]["marks"][e["k"]] = e
            elif e["type"] == "score" and e["r"] in out:
                out[e["r"]]["right"] = e["right"]
        return list(out.values())

    def leftover(self) -> None:
        """시험을 보다가 프로그램이 꺼졌으면 그 시험은 그만둔 것으로 적고, 남은 일감을 거둔다."""
        last = next((e for e in reversed(self.home.events) if e["type"] in ("exam", "score", "halt")), None)
        if last and last["type"] == "exam":
            for p in (self.home.root / "시험" / self.place(last["r"], last.get("fresh"))).glob("서류철/*/일감.json"):
                with contextlib.suppress(Exception):
                    self.h.stop(core.load_json(p)["일감"])
            self.home.emit("halt", r=last["r"], **({"fresh": 1} if last.get("fresh") else {}))

    @staticmethod
    def place(r: int, fresh=False) -> str:
        return f"처음 보는 메일 {r}차" if fresh else f"{r}차"

    def start(self, fresh: bool = False) -> int:
        """시험을 시작한다. fresh: 시험지에 없는 메일 열 통으로 본다. 채점은 같은 프로그램이 한다."""
        o, seat = self.home, "접수"
        with o.lock:
            o.need_link()
            if self.on:
                raise ValueError("이미 시험을 보고 있습니다.")
            if self.closing:
                raise ValueError("그만둔 시험을 거두고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
            if "memo" not in (core.card(o.root, seat) or {"tools": ["memo"]})["tools"]:
                raise ValueError("직원이 접수 메모를 쓸 수 없게 되어 있습니다. [온 메일]의 [지침서·도구 고치기]에서 ‘접수 메모 쓰기’를 켜 주세요.")
            if not o.seat_ready(seat):
                raise ValueError("직원이 아직 준비하고 있습니다. 잠시 뒤에 다시 눌러 주세요.")
            if o.working():
                raise ValueError("온 메일을 읽고 있습니다. 끝난 다음에 시험을 봐 주세요.")
            sheet = o.sheet() if not fresh else exam.clean(json.loads((HERE / "자료" / "처음보는메일_워크컴퍼니.json").read_text(encoding="utf-8"))) if o.key != "mine" else []
            if fresh and not sheet:
                raise ValueError("처음 보는 메일은 워크컴퍼니 사무실에만 있습니다.")
            if not sheet:
                raise ValueError("시험지가 비어 있습니다. 시험 메일을 먼저 넣어 주세요.")
            past = [e for e in o.events if e["type"] == "exam" and e.get("fresh")] if fresh else self.rounds()
            self.round, self.on, self.items, self.mark = (past[-1]["r"] if past else 0) + 1, True, sheet, {"fresh": 1} if fresh else {}
            guide, given = (o.root / "직원" / seat / "업무지침서.md").read_text(encoding="utf-8"), o.guide(seat)
            o.emit("exam", r=self.round, seat=seat, total=len(sheet), guide=guide, **({"items": sheet, **self.mark} if fresh else {"diff": exam.changed(past[-1]["guide"], guide)} if past else {}))
        threading.Thread(target=self._begin, args=(seat, given, self.round), daemon=True).start()
        return self.round

    def _begin(self, seat: str, guide: str, r: int) -> None:
        mark = self.mark
        try:
            c = core.card(self.home.root, seat)
            self.move(self.home.root / "시험" / self.place(self.round, self.mark))
            core.save_json(self.root / "직원" / seat / "직원카드.json", c)
            (self.root / "직원" / seat / "업무지침서.md").write_text(guide, encoding="utf-8")
            self.h.ensure(self.pid(seat), f"{self.home.title} 시험장", self.data, c["model"])
            self.h.seat(self.pid(seat), self.root, seat, c["model"], [t["set"] for t in TOOLS if t["key"] in c["tools"]], guide)
            self.began = time.time()
            super().emit("ready", seat=seat)
            for x in self.items:
                self.new_mail(x["제목"], x["본문"])
            for n in range(1, len(self.items) + 1):
                if self.on and self.round == r and self.mark is mark:
                    self.assign(n, seat)
        except Exception as exc:
            print("시험을 시작하지 못함:", exc, file=sys.stderr)
            self.halt(f"시험을 시작하지 못했습니다. {exc}" if isinstance(exc, ValueError) else "시험을 시작하지 못했습니다. 잠시 뒤에 다시 눌러 주세요.")

    def emit(self, type_: str, **data) -> None:
        super().emit(type_, **data)
        n, o = data.get("n"), self.home
        if not self.on or not n:
            return
        with self.lock:
            if type_ == "start":
                self.desk[n] = min(set(range(self.hands)) - set(self.desk.values()), default=0)
                o.emit("q", r=self.round, k=n, desk=self.desk[n], **self.mark)
            elif type_ in ("retry", "limit"):
                o.emit("q", r=self.round, k=n, desk=self.desk.get(n, 0), text=data.get("text"), state=type_, **self.mark)
            elif type_ in ("done", "hold", "trouble") and n not in self.marks:  # 같은 소식이 두 번 와도 한 번만 채점한다
                memo = core.read(self.root, n, "접수메모")
                why = exam.check(self.items[n - 1], memo, type_)
                self.marks[n] = not why
                o.emit("mark", r=self.round, k=n, desk=self.desk.pop(n, 0), ok=not why, why=why, end=type_, memo=memo, text=data.get("text"), sec=round(time.time() - self.last(n, "assign").get("t", time.time()), 1), **self.mark)
                if len(self.marks) == len(self.items):
                    self.on = False
                    o.emit("score", r=self.round, right=sum(self.marks.values()), total=len(self.items), sec=round(time.time() - self.began), **self.mark)

    def halt(self, text: str = "") -> None:
        """시험을 그만둔다. 남은 일감을 거둔다."""
        if not self.on:
            raise ValueError("보고 있는 시험이 없습니다.")
        self.on, self.closing = False, True
        try:
            self.home.emit("halt", r=self.round, text=text, **self.mark)
            for q in self.line.values():
                q.clear()
            for n in self.working():
                with contextlib.suppress(Exception):
                    self.stop_mail(n)
        finally:
            self.closing = False

    def ask(self, text: str) -> dict:
        """도우미에게 묻는다. 시킨 모양대로 답하지 않으면 한 번 더 묻는다."""
        for _ in range(2):
            with contextlib.suppress(exam.Unread):
                return exam.answer_json(self.h.think(text), text)
        raise ValueError("도우미의 답을 읽지 못했습니다. 방금 누른 버튼을 한 번 더 눌러 주세요.")

    def advise(self, guide: str) -> dict:
        """지난 시험에서 틀린 메일을 도우미 AI에게 보여 주고 고친 지침서를 받는다. 저장은 사람이 한다."""
        past = [x for x in self.rounds() if x["right"] is not None]
        if not past or not any(m["why"] for m in past[-1]["marks"].values()):
            raise ValueError("틀린 메일이 없습니다.")
        sheet, now = past[-1]["sheet"], [(q["본문"], q["정답"]) for q in self.home.sheet()]
        read = {k: m for k, m in past[-1]["marks"].items() if m["end"] in ("done", "hold")}  # 끝까지 읽지 못한 메일은 지침서 탓이 아니다
        marks = {k: m for k, m in read.items() if (sheet[k - 1]["본문"], sheet[k - 1]["정답"]) in now}
        if any(m["why"] for m in read.values()) and not any(m["why"] for m in marks.values()):
            raise ValueError("시험을 본 뒤에 문제를 고쳤습니다. 먼저 [다시 시험하기]를 눌러 주세요.")
        marks = {k: m for k, m in marks.items() if not any(exam.LOCKED in w for w in m["why"])}
        if not any(m["why"] for m in marks.values()):
            raise ValueError("지침서로 고칠 수 있는 ×가 없습니다. ×를 눌러 틀린 이유를 읽어 보세요.")
        was = past[-1]["guide"]
        put = lambda k: sheet[k - 1].get("규칙") and sheet[k - 1]["규칙"] in guide and sheet[k - 1]["규칙"] not in was  # 시험을 본 뒤에 규칙을 넣은 메일
        marks = {k: m for k, m in marks.items() if not (m["why"] and put(k))}
        if not any(m["why"] for m in marks.values()):
            raise ValueError("틀린 메일의 규칙은 이미 지침서에 넣었습니다. [저장하고 다시 시험하기]를 눌러 주세요.")
        fresh = exam.changed(was, guide)["더한 줄"]
        for turn in range(2):  # 바꾼 줄이 없거나, 지침서를 통째로 바꾸거나, 새로 넣은 줄을 건드리면 한 번 더 부탁한다
            new = str(self.ask(exam.ask_fix(guide, sheet, marks, fresh)).get("지침서") or "").strip()
            diff = exam.changed(guide, new)
            if new and (diff["더한 줄"] or diff["뺀 줄"]) and len(diff["뺀 줄"]) <= max(3, len(guide.splitlines()) // 3) and (turn or not set(fresh) & set(diff["뺀 줄"])):
                return {"guide": new, **diff}
        raise ValueError("도우미가 고칠 문장을 찾지 못했습니다. ×를 눌러 틀린 이유를 보고 직접 적어 주세요.")

    def rules(self, lines: list, guide: str) -> list:
        """대표가 하던 말을 규칙 문장으로 바꿔 받는다. 기준이 없는 말에는 되물을 말이 온다."""
        flat = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]
        lines = [{"말": flat(x.get("말"), 100), "기준": flat(x.get("기준"), 60)} for x in lines if isinstance(x, dict) and flat(x.get("말"), 100)][:8]
        if not lines:
            raise ValueError("직원에게 하던 말을 한 줄 이상 적어 주세요.")
        got = {}
        for _ in range(2):  # 숫자나 날짜로 가르는데 걸리지 않을 때를 빠뜨렸으면 한 번 더 부탁한다
            for r in self.ask(exam.ask_rules(core.card(self.home.root, "접수"), lines, guide)).get("규칙") or []:
                with contextlib.suppress(TypeError, ValueError, AttributeError):
                    i, rest = int(r["말"]), flat(r.get("걸리지 않을 때"), 200)
                    if rest or not (got.get(i) or {}).get("문장"):
                        got[i] = {"자리": "정한 것" if r.get("자리") == "정한 것" else "물어보기", "문장": f"{flat(r.get('문장'), 300)} {rest}".strip(), "되물을 말": flat(r.get("되물을 말"), 120), "옆": bool(rest)}
            if not any(x["기준"] and exam.BOUND.search(x["기준"]) and not (got.get(i) or {}).get("옆") for i, x in enumerate(lines, 1)):
                break
        out = [{**x, **got.get(i, {"자리": "물어보기", "문장": "", "되물을 말": ""})} for i, x in enumerate(lines, 1)]
        for x in out:
            if not x["기준"]:  # 막연한 말을 그대로 두거나 숫자를 지어냈으면 대표에게 되묻는다
                x["되물을 말"] = x["되물을 말"] or exam.unclear(x["말"]) or (exam.guessed(x["말"], x["문장"]) and "숫자나 날짜로 기준을 적어 주세요.")
        if not all(x["문장"] or x["되물을 말"] for x in out):
            raise ValueError("도우미가 규칙을 다 쓰지 못했습니다. 방금 누른 버튼을 한 번 더 눌러 주세요.")
        return [{"말": x["말"], "기준": x["기준"], "자리": x["자리"], "되물을 말": x["되물을 말"], "문장": "" if x["되물을 말"] else x["문장"]} for x in out]

    def draw_up(self, cases: list) -> dict:
        """'꼭 물어봐야 하는 경우'로 규칙 문장과 시험 메일을 지어 받는다. 정답은 사람이 고른다."""
        cases = [re.sub(r"\s+", " ", str(c)).strip()[:140] for c in cases if str(c).strip()][:4]  # 경우 80자와 기준 40자까지
        if not cases:
            raise ValueError("꼭 물어봐야 하는 경우를 하나 이상 적어 주세요.")
        card, best, clear = core.card(self.home.root, "접수"), None, {i for i, c in enumerate(cases) if exam.settled(c) or c in self.plain}  # plain: 앞에서 묻지 않고 넘어간 경우
        for turn in range(3):  # 짝이 맞지 않거나, 되묻지 않아도 되는 것을 묻거나, 늘 대표에게 가는 글을 '묻지 않아도 되는 메일'로 지었으면 한 번 더 부탁한다
            d = self.ask(exam.ask_mails(card, cases, clear))
            d["규칙"] = [r if isinstance(r, dict) else {} for r in (d.get("규칙") or [])][:len(cases)] + [{}] * (len(cases) - len(d.get("규칙") or []))
            for i, (case, r) in enumerate(zip(cases, d["규칙"])):
                if r.get("되물을 말") and not re.search(r"[?？]|[까나가]요|주세요", str(r["되물을 말"])):  # 물음이 아닌 글을 되물을 자리에 적었다
                    r = d["규칙"][i] = {**r, "되물을 말": "", "문장": r.get("문장") or r["되물을 말"]}
                if "(기준:" not in case and not r.get("되물을 말"):  # 기준 없이 지은 메일은 쓰지 않는다
                    mine = exam.guessed(case, str(r.get("문장") or ""))
                    d["규칙"][i] = {**r, "되물을 말": exam.unclear(case) or (f"도우미가 짐작한 기준은 ‘{mine}’입니다. 내 기준은 무엇인가요?" if mine else "")}
            d["메일"], odd = exam.pairs(d.get("메일"), [bool(r.get("되물을 말")) for r in d["규칙"]])
            again = {i for i, (c, r) in enumerate(zip(cases, d["규칙"])) if r.get("되물을 말") and (i in clear or exam.needless(c, r))}
            clear |= again  # 다음에는 되묻지 말라고 적어 보낸다
            bad = (odd, len(again), len(exam.always_asked(card, d["메일"])))
            if best is None or bad < best[0]:
                best = (bad, d)
            if not any(bad) or turn and not any(best[0][:2]):
                break
        if best[0][0]:
            raise ValueError("도우미가 시험 메일을 다 짓지 못했습니다. 방금 누른 버튼을 한 번 더 눌러 주세요.")
        d = best[1]
        self.plain = {c for c, r in zip(cases, d["규칙"]) if not r.get("되물을 말")}
        return d


def read_board(h, sql: str, *args) -> list:
    """Hermes의 일감 게시판을 읽기만 한다."""
    if not h.db.exists():
        return []
    con = sqlite3.connect(h.db, timeout=2)
    try:
        con.execute("PRAGMA query_only=1")
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def newest(h) -> int:
    """게시판의 마지막 소식 번호. 게시판이 아직 비어 있으면 0이다."""
    with contextlib.suppress(sqlite3.Error, IndexError):
        return read_board(h, "SELECT COALESCE(MAX(id),0) FROM task_events")[0][0]
    return 0


def follow_board(offices: list, h, stop, last: int):
    """누가 일을 시작하고 끝냈는지 화면에 알린다. last 다음 소식부터 본다."""
    who = {o.pid(s): (o, s) for o in offices for s in SEATS}
    while not stop.wait(0.3):
        try:
            rows = read_board(h, "SELECT e.id,e.kind,e.payload,e.task_id,t.title,t.assignee FROM task_events e JOIN tasks t ON t.id=e.task_id WHERE e.id>? ORDER BY e.id", last)
        except sqlite3.Error as exc:
            print("일감 게시판을 읽지 못함:", exc, file=sys.stderr)
            continue
        for i, kind, payload, job, title, pid in rows:
            last, m = i, re.search(r"메일\s*(\d+)", title or "")
            if pid in who and m:
                office, seat = who[pid]
                try:
                    office.on_board(kind, json.loads(payload or "{}") or {}, job, seat, int(m[1]))
                except Exception as exc:
                    print("일감 소식을 옮기지 못함:", exc, file=sys.stderr)
        for o in offices:
            o.nudge()


def follow_login(h, pid: str, stop):
    """켤 때는 로그인돼 있는지만 본다. 로그인 창이 끝났을 때, 다른 곳에서 로그인했을 때, 사용자가 눌렀을 때는 AI가 답하는지까지 확인한다."""
    auth = h.home / "auth.json"
    stamp = lambda: auth.stat().st_mtime if auth.exists() else 0
    seen = stamp()
    h.connect(pid, talk=False)
    while not stop.wait(1):
        ended = h.sign and h.sign.poll() is not None
        if ended or h.link == "again" or h.link in ("need", "bad") and stamp() != seen:
            h.sign, seen = None if ended else h.sign, stamp()
            h.connect(pid)
        elif h.link == "ok" and stamp() != seen:  # 다른 Hermes 화면에서 로그아웃했을 수 있다. AI는 부르지 않고 로그인만 본다
            seen = stamp()
            with contextlib.suppress(Exception):
                h.link = "ok" if h.logged_in() else "need"


def start_fresh(keep: Path, h, offices: list) -> None:
    """지난 기록을 '지난기록' 폴더로 옮기고 빈 사무실에서 시작한다. 지우지는 않는다."""
    old = keep / "지난기록" / time.strftime("%m%d_%H%M%S")
    for src in [*offices, *(h.home / f for f in ("kanban.db", "kanban.db-wal", "kanban.db-shm", "kanban"))]:
        if src.exists() and (src.is_file() or any(src.iterdir())):
            old.mkdir(parents=True, exist_ok=True)
            src.rename(old / src.name)


def desk(offices: dict) -> dict:
    """고객 응대 부서의 지금 모습. 회사 지도와 아침 브리핑이 읽는다."""
    out, today = {"직원": [], "메일": [], "대표에게": []}, time.strftime("%Y-%m-%d")
    count = {"온 메일": 0, "끝낸 일": 0, "대표에게 물음": 0, "보낼 준비 됨": 0, "보냄": 0}
    name = {"mail": "온 메일", "done": "끝낸 일", "hold": "대표에게 물음", "clear": "보낼 준비 됨", "mailed": "보냄"}
    for k in ("work", "mine"):
        o, events = offices[k], list(offices[k].events)
        last, seen, subject = {}, {}, {}
        for e in events:
            n = e.get("n")
            if e["type"] == "mail":
                subject[n] = e["subject"]
            if n and e["type"] in STATE:
                last[n] = e
            if n and e.get("seat"):
                seen[n] = e["seat"]
            if e["type"] in name and time.strftime("%Y-%m-%d", time.localtime(e["t"])) == today:
                count[name[e["type"]]] += 1
        for seat in SEATS:
            c = core.card(o.root, seat)
            if c:
                now = next(iter(o.now[seat]), None)
                out["직원"].append({"사무실": o.title, "자리": seat, "이름": c["name"], "맡은 일": o.job_name(seat), "지금": f"메일 {now}번" if now else ""})
        for n, e in last.items():
            out["메일"].append({"사무실": o.title, "번호": n, "제목": subject.get(n, ""), "상태": SAY[STATE[e["type"]]], "직원": f"{seen[n]} 담당" if n in seen else "", "때": e["t"]})
            if e["type"] == "hold":
                out["대표에게"].append({"사무실": o.title, "번호": n, "제목": subject.get(n, ""), "직원": f"{e['seat']} 담당", "물음": e.get("text") or "", "주소": f"/?office={k}&mail={n}"})
    return {**out, "오늘": count}


def write_log(company):
    """고객 응대에서 일어난 일을 회사 전체의 일한 기록에도 한 줄씩 남긴다."""
    say = {"done": "일 마침", "hold": "대표에게 물음", "clear": "검증 통과", "back": "답장을 돌려보냄", "proof": "틀린 금액 시험", "boss": "대표가 답함"}

    def ear(office, e):
        if e["type"] in say:
            who = f"{e['seat']} 담당" if e.get("seat") else "대표"
            text = " / ".join(e["todo"]) if e["type"] == "back" else ("틀린 금액을 짚었습니다" if e["caught"] else "틀린 금액을 짚지 못했습니다") if e["type"] == "proof" else e.get("text") or ""
            company.log(ROOM, who, f"{office.title} 메일 {e['n']}번 {say[e['type']]}", text, ok=e["type"] != "proof" or e["caught"])
        elif e["type"] in STATE or e["type"] in ("ready", "hire"):
            company.touch()
    return ear


def follow_halt(company, offices: dict, box, stop) -> None:
    """[모두 멈추기]는 회사 지도에서 누른다. 여기서는 멈춘 것을 보고 돌던 일을 거두고 보낼 메일을 버린다."""
    done = company.stopped
    while not stop.is_set():
        if company.stopped and not done:
            box.drop_all("모두 멈추기를 눌러 보내지 않고 버렸습니다.")
            for t in [threading.Thread(target=o.halt_all, daemon=True) for o in offices.values()]:
                t.start()
        done, turn = company.stopped, company.turn
        with company.cv:
            company.cv.wait_for(lambda: company.turn != turn or stop.is_set(), 2)


def open_rooms(company):
    """회사 지도의 부서들. 없으면(만드는 도중) 짧은 안내만 보인다."""
    try:
        return _load("office_departments", HERE / "departments" / "__init__.py").open_rooms(company)
    except Exception as exc:
        print("회사 지도를 열지 못함:", repr(exc), file=sys.stderr)
        (company.data / "회사지도_열지못함.log").write_text(traceback.format_exc(), encoding="utf-8")

        class NotYet:
            def get(self, path, q):
                page = "<!doctype html><meta charset=utf-8><title>회사 지도</title><body style='font-family:sans-serif;padding:40px'><h1>회사 지도를 열지 못했습니다</h1><p>Hermes를 껐다가 다시 켜 주세요. 그래도 안 되면 AGENTS.md를 AI에게 보여 주고 고쳐 달라고 해 주세요.</p><p><a href='/'>사무실로 가기</a></p>"
                return (200, page.encode(), "text/html; charset=utf-8") if path == "/company" else (503, {"error": "회사 지도가 아직 준비되지 않았습니다."})

            def post(self, path, a):
                raise ValueError("회사 지도가 아직 준비되지 않았습니다.")
        return NotYet()


def handler(offices: dict, h, port: int, stop, company, rooms, page, box):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    guard = {"Cache-Control": "no-store", "Connection": "close",  # 연결을 이어 쓰면 거절한 요청의 본문을 다음 요청으로 읽을 수 있다
             "X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",  # 다른 웹사이트가 사무실을 자기 화면 안에 숨겨 넣지 못하게
             "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin"}
    text = lambda f: (HERE / "자료" / f).read_text(encoding="utf-8")
    pages = ("/", "/company", "/settings")  # 주소를 눌러 바로 열 수 있는 화면

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def out(self, code, body, kind="application/json; charset=utf-8", boot=""):
            b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(b)), "X-Boot": boot, **guard}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def ours(self) -> bool:
            """이 사무실 화면이 보낸 요청인가. 다른 웹사이트가 시킨 요청에는 브라우저가 Origin이나 Sec-Fetch-Site를 붙인다."""
            host = self.headers.get("Host")
            return host in hosts and self.headers.get("Origin") in (None, f"http://{host}") and self.headers.get("Sec-Fetch-Site") in (None, "same-origin", "none")

        def seat(self, given) -> str:
            """자리 이름은 폴더 이름이 된다. 정해 둔 이름만 받는다."""
            if given not in SEATS:
                raise ValueError("없는 자리입니다.")
            return given

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            path = unquote(u.path)
            if self.headers.get("Host") not in hosts or path not in pages and not self.ours():  # 다른 페이지의 링크로는 화면만 열 수 있다
                return self.out(403, {"error": "이 컴퓨터에서만 열 수 있습니다."})
            office = offices.get(q.get("office", "work"), offices["work"])
            try:
                if path == "/company" or path.startswith(("/company/", "/c/")):
                    return self.out(*rooms.get(path, q))
                if path == "/settings" or path.startswith("/k/"):
                    return self.out(*page.get(path))
                if path == "/look":
                    return self.out(200, folders.look(company.data))
                if path == "/skills":
                    return self.out(200, folders.skills(company.data))
                if path == "/prices":
                    t, ask = core.price_table(office.root), None
                    if q.get("product"):
                        ask = core.quote_text(core.calc(t, [{"product": q["product"], "qty": int(q.get("qty") or 0)}], int(q.get("colors") or 0), [x for x in q.get("extras", "").split("|") if x]))
                    return self.out(200, {"상품": t["상품"], "인쇄비": t["인쇄비"], "추가": t["추가"], "계산": ask, "고칠 수 있음": office.key == "mine"})
                if path == "/rights":
                    return self.out(200, {"직원": [{"자리": s, "이름": c["name"], "일": office.job_name(s), "읽음": folders.RIGHTS[s][0] if "read" in c["tools"] else [], "씀": folders.RIGHTS[s][1] if len(c["tools"]) > 1 else [], "도구": [t["name"] for t in TOOLS if t["key"] in c["tools"]]}
                                                   for s in SEATS if (c := core.card(office.root, s))], "못 읽음": folders.NEVER, "막힌 폴더": folders.SHUT})
                if u.path == "/":
                    return self.out(200, (HERE / "web" / "office.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/font":
                    return self.out(200, (HERE / "web" / "font" / "Galmuri11.woff2").read_bytes(), "font/woff2")
                if u.path == "/old":
                    return self.out(200, office.olds())
                if u.path == "/setup":
                    return self.out(200, {"title": office.title, "tools": TOOLS, "models": MODELS, "seatTools": SEAT_TOOLS,
                                          "guides": {s: text(f"지침서_{'접수' if s == '연습' else s}_{'내사무실' if office.key == 'mine' else '워크컴퍼니'}.md") for s in SEATS}, "shops": json.loads(text("업종예시.json"))})
                if u.path == "/record":
                    return self.out(200, office.events, boot=office.boot)
                if u.path == "/files":
                    return self.out(200, office.files(self.seat(q["seat"])))
                if u.path == "/login":
                    return self.out(200, {**h.login(), "halted": company.stopped})
                if u.path == "/events":
                    return self.stream(office, int(self.headers.get("Last-Event-ID") or q.get("since", 0)), q.get("boot"))
            except (BrokenPipeError, ConnectionResetError):
                return None
            except Exception as exc:
                return self.out(400, {"error": company.keys.hide(f"{exc}")})
            self.out(404, {"error": "없는 주소입니다."})

        def stream(self, office, since, boot):
            self.send_response(200)
            for k, v in {"Content-Type": "text/event-stream; charset=utf-8", **guard}.items():
                self.send_header(k, v)
            self.end_headers()
            boot = boot or office.boot
            while not stop.is_set():
                with office.cv:
                    if boot == office.boot and len(office.events) <= since:
                        office.cv.wait(10)
                    batch = office.events[since:]
                if boot != office.boot:  # 사무실을 새로 열었거나 비웠으면 화면도 새로 연다
                    self.wfile.write(b"event: reload\ndata: 1\n\n")
                    return
                for e in batch:
                    self.wfile.write(f"id: {e['id']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode())
                    since = e["id"]
                if not batch:
                    self.wfile.write(b": ping\n\n")
                self.wfile.flush()

        def do_POST(self):
            # 다른 웹사이트가 이 주소로 몰래 요청하지 못하게, 화면이 붙이는 머리글을 확인한다
            size = self.headers.get("Content-Length") or "0"
            size, path = int(size) if size.isdigit() else 0, unquote(urlparse(self.path).path)
            mine, most = self.ours() and self.headers.get("X-Office") == "1", BIGGER if path.startswith("/c/") else BIG
            body = self.rfile.read(min(size, most if mine else BIG))
            if not mine:
                return self.out(403, {"error": "사무실 화면에서만 보낼 수 있습니다."})
            if size > most:
                return self.out(413, {"error": "글이 너무 깁니다. 줄여서 다시 보내 주세요."})
            try:
                a = json.loads(body or b"{}")
                if not isinstance(a, dict):
                    raise ValueError("보낸 글을 읽지 못했습니다.")
                if path.startswith("/c/"):
                    return self.out(200, rooms.post(path, a))
                if path.startswith("/k/"):
                    return self.out(200, page.post(path[3:], a))
                office, seat = offices[a.get("office", "work")], self.seat(a.get("seat", "접수"))
                if self.path != "/login" and self.headers.get("X-Boot") not in (None, office.boot):
                    return self.out(409, {"error": "다른 창에서 사무실을 바꿨거나 프로그램을 다시 켰습니다. 이 화면을 새로 고침해 주세요."})
                if self.path == "/hire":
                    return self.out(200, office.hire(a))
                if self.path == "/settle":
                    return self.out(200, {"ok": office.settle(seat) is None})
                if self.path == "/swap":
                    return self.out(200, {"ok": office.swap(str(a.get("name") or "")) is None})
                if self.path == "/mail":
                    return self.out(200, {"n": office.new_mail(a["subject"].strip()[:200] or "제목 없음", a["body"].strip()[:5000])})
                if self.path in ("/assign", "/again") and office.hall.on:
                    raise ValueError("시험을 보고 있습니다. 시험이 끝난 다음에 맡겨 주세요.")
                if self.path == "/assign":
                    return self.out(200, {"ok": office.assign(int(a["n"]), seat) is None})
                if self.path == "/again":
                    return self.out(200, {"n": office.again(int(a["n"]), seat)})
                if self.path == "/stop":
                    return self.out(200, {"ok": office.stop_mail(int(a["n"])) is None})
                if self.path in ("/assign_all", "/forward", "/plant") and office.hall.on:
                    raise ValueError("시험을 보고 있습니다. 시험이 끝난 다음에 맡겨 주세요.")
                if self.path == "/assign_all":
                    return self.out(200, {"n": office.assign_all()})
                if self.path == "/forward":
                    return self.out(200, {"ok": office.forward(int(a["n"])) is None})
                if self.path == "/plant":
                    return self.out(200, {"n": office.plant()})
                if self.path == "/fetch":
                    return self.out(200, box.fetch(office.key))
                if self.path == "/prices":
                    if office.key != "mine":
                        raise ValueError("워크컴퍼니의 단가표는 연습용이라 고치지 않습니다. 내 가격은 [내 사무실]에서 적어 주세요.")
                    if office.working():
                        raise ValueError("직원이 일하고 있습니다. 끝난 다음에 저장해 주세요.")
                    return self.out(200, folders.save_prices(core, office.root, a["rows"]))
                if self.path == "/skill":
                    return self.out(200, office.give_skill(str(a["name"]), seat, take=a["do"] == "take") if a["do"] in ("give", "take") else {"name": folders.save_skill(company.data, a["name"], a["text"])})
                if self.path == "/undo_look":
                    return self.out(200, folders.undo_look(company.data))
                if self.path == "/peek":
                    return self.out(200, office.peek(seat))
                if self.path == "/boss":
                    return self.out(200, {"ok": office.boss(int(a["n"]), a["card"], a["text"].strip()[:1000] or ("제가 직접 처리하겠습니다." if a.get("mine") else ""), bool(a.get("mine"))) is None})
                if self.path == "/exam":
                    return self.out(200, {"r": office.hall.halt() if a.get("stop") else office.hall.start(bool(a.get("fresh")))})
                if self.path == "/sheet":
                    return self.out(200, {"n": office.save_sheet(a["items"])})
                if self.path == "/drawup":
                    office.need_link()
                    return self.out(200, office.hall.draw_up(a["cases"]))
                if self.path == "/rules":
                    office.need_link()
                    return self.out(200, {"rules": office.hall.rules(a["lines"], str(a.get("guide") or office.files(seat)["guide"])[:6000])})
                if self.path == "/advise":
                    office.need_link()
                    return self.out(200, office.hall.advise(str(a["guide"])[:6000]))
                if self.path == "/login":
                    if a.get("check"):
                        if a.get("model") in [m["id"] for m in MODELS]:  # 다른 모델로 확인해 본다. 되면 직원도 그 모델로 뽑게 한다
                            h.model = a["model"]
                        elif h.link == "bad":
                            h.model = MODELS[0]["id"]
                        h.link = "again"  # follow_login이 다시 확인한다
                    return self.out(200, h.login(start=not a.get("check"), change=bool(a.get("change"))))
            except Exception as exc:
                return self.out(400, {"error": company.keys.hide(f"{exc}")})
            self.out(404, {"error": "없는 주소입니다."})

    return H


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"  # 윈도우에서는 이것을 켜면 이미 쓰는 통로도 열려 버린다

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def open_door(ports, make):
    """앞에서부터 비어 있는 통로에 화면을 연다. 8942번을 다른 프로그램이 쓰고 있으면 8943번으로 넘어간다."""
    for i, port in enumerate(ports):
        try:
            return Server(("127.0.0.1", port), make(port))
        except OSError:
            if i == len(ports) - 1:
                raise


def open_house(h, data: Path, port: int = 8942, prefix: str = "office-", tests: int = 0, before=lambda roots: None, ready=lambda: None, spare: int = 0):
    """사무실을 열고 (서버, 멈춤 신호)를 돌려준다. 명령으로 켤 때와 Hermes 플러그인으로 켤 때 함께 쓴다."""
    roots = {"work": ("워크컴퍼니", data / "워크컴퍼니"), "mine": ("내 사무실", data / "내 사무실")}
    roots |= {f"t{i}": (f"시험 {i}", data / f"시험{i}") for i in range(1, tests + 1)}
    before([r for _, r in roots.values()])
    middle = {"work": "", "mine": "my-"}
    data.mkdir(parents=True, exist_ok=True)
    folders.open_first(data)
    free = lambda p: all(h.ours(p + middle.get(k, k + "-") + x + s, data) for k in roots for x in ("", "ex-") for s in SEATS.values())
    prefix = h.prefix = next(p for p in [prefix, *(f"{prefix}{i}-" for i in range(2, 100))] if free(p))
    h.data = data
    offices = {k: Office(k, title, root, h, prefix + middle.get(k, k + "-"), data) for k, (title, root) in roots.items()}
    for o in offices.values():
        o.hall = Hall(o)
    company = base.Company(data, h)
    company.desk = lambda: desk(offices)
    box, line = mailbox.Mailbox(company, offices, core), slack.Slack(company, offices, core)
    company.slack, company.mail = line, box
    company.plan("새 메일 가져오기", box.fetch)
    for o in offices.values():
        o.company = o.hall.company = company
        o.ears = [write_log(company), box.hear, line.hear]
    company.rooms = rooms = open_rooms(company)
    page = keys_page.KeysPage(company, h, box, line, slack.APP_LINK)
    everyone = [*offices.values(), *(o.hall for o in offices.values())]
    stop = threading.Event()
    httpd = open_door(range(port, port + spare + 1), lambda p: handler(offices, h, p, stop, company, rooms, page, box))
    ready()

    def prepare():
        for i, o in enumerate(everyone):
            try:
                h.ensure(o.pid("접수"), f"{o.title} 접수 담당", data, MODELS[0]["id"])
            except Exception as exc:
                print("직원 폴더를 만들지 못함:", exc, file=sys.stderr)
            if i == 0:
                h.ensure(prefix + "helper", "지침서 도우미", data, MODELS[0]["id"])
                threading.Thread(target=follow_login, args=(h, o.pid("접수"), stop), daemon=True).start()
    last = newest(h)  # 남은 일을 살피는 사이에 끝난 일도 놓치지 않게, 먼저 적어 둔다
    for o in everyone:
        threading.Thread(target=o.follow_tools, args=(stop,), daemon=True).start()
    for o in offices.values():
        o.resume()
    threading.Thread(target=follow_board, args=(everyone, h, stop, last), daemon=True).start()
    threading.Thread(target=prepare, daemon=True).start()
    for run in (company.clock, box.run, line.run):
        threading.Thread(target=run, args=(stop,), daemon=True).start()
    threading.Thread(target=follow_halt, args=(company, offices, box, stop), daemon=True).start()
    return httpd, stop


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trial-root", type=Path, required=True, help="Hermes가 깔린 폴더")
    ap.add_argument("--data", type=Path, help="사무실 폴더(없으면 trial-root/class)")
    ap.add_argument("--port", type=int, default=8942)
    ap.add_argument("--prefix", default="office-", help="직원 프로필 이름 앞에 붙일 글자")
    ap.add_argument("--with-gateway", action="store_true", help="Hermes 게이트웨이도 함께 켜고, 끝날 때 함께 끈다")
    ap.add_argument("--fresh", action="store_true", help="지난 기록을 옮겨 두고 빈 사무실에서 시작한다")
    ap.add_argument("--test-offices", type=int, default=0, help="여러 조건을 나란히 시험할 때 더 여는 사무실 수(t1, t2, …)")
    a = ap.parse_args()
    root = a.trial_root.expanduser().resolve()
    h = Hermes.trial(root)
    if a.with_gateway:
        h.close()
    httpd, stop = open_house(h, (a.data or root / "class").expanduser().resolve(), a.port, a.prefix, a.test_offices,
                             before=(lambda roots: start_fresh(root, h, roots)) if a.fresh else (lambda roots: None),
                             ready=h.gateway if a.with_gateway else (lambda: None))

    def bye(*_):
        stop.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, bye)
    signal.signal(signal.SIGINT, bye)
    print(f"사무실 화면: http://127.0.0.1:{a.port}", flush=True)
    httpd.serve_forever()
    if a.with_gateway:
        h.close()
    print("사무실을 닫았습니다.", flush=True)


if __name__ == "__main__":
    main()
