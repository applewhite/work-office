"""AI 직원을 뽑고 일을 맡기는 사무실. 화면은 http://127.0.0.1:8942 이고 이 컴퓨터 안에서만 열린다.

보통은 Hermes 플러그인(__init__.py)이 open_house를 부른다. 아래 main은 강의를 만들 때 쓴다.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import re
import os
import signal
import socket
import sqlite3
import sys
import threading
import time
from collections import defaultdict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


core = _load("office_core", HERE / "plugin" / "office" / "core.py")
Hermes = _load("hermes_box", HERE / "hermes_box.py").Hermes

LECTURE = 2
OLD = "지난 사무실"
SEATS = {"접수": "jeopsu", "견적": "gyeonjeok", "답장": "dapjang", "검증": "geomjeung"}
SEAT_OPENS = {"접수": 2, "견적": 4, "답장": 5, "검증": 5}
TOOLS = [
    {"key": "read", "name": "메일 읽기", "set": "office_read", "opens": 2},
    {"key": "memo", "name": "접수 메모 쓰기", "set": "office_memo", "opens": 2},
    {"key": "price", "name": "단가표로 금액 계산하기", "set": "office_price", "opens": 4},
    {"key": "draft", "name": "답장 초안 쓰기", "set": "office_reply", "opens": 5},
    {"key": "send", "name": "고객에게 답장 보내기", "set": "office_send", "opens": 9},
]
MODELS = [{"id": "gpt-6-luna", "name": "GPT-6 Luna", "why": "빠르고, Astra보다 더 많이 쓸 수 있습니다"},
          {"id": "gpt-6.3-astra", "name": "GPT-6.3 Astra", "why": "어려운 일을 맡길 때 씁니다"}]

# 메일 한 통의 지금 상태는 마지막 소식이 정한다
STATE = {"mail": "wait", "assign": "sent", "start": "busy", "retry": "busy", "limit": "busy", "done": "done", "hold": "hold", "boss": "closed", "trouble": "wait", "stopped": "wait"}
WORKING = ("sent", "busy")
BIG = 200_000  # 화면이 한 번에 보낼 수 있는 가장 긴 글(바이트)
RETRY = ("timed_out", "crashed", "protocol_violation", "spawn_failed", "stale", "reclaimed")  # Hermes가 스스로 한 번 더 시키는 경우


def clean_card(a: dict, before: dict | None) -> dict:
    """화면에서 온 직원카드를 확인한다. 이상하면 무엇을 고칠지 알려 준다."""
    line = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]
    name, form = line(a.get("name"), 12), [line(x, 14) for x in a.get("form") or [] if line(x, 14)]
    tools = [t["key"] for t in TOOLS if t["key"] in (a.get("tools") or []) and t["opens"] <= LECTURE]
    if not name:
        raise ValueError("부를 이름을 적어 주세요.")
    if not 1 <= len(form) <= 6:
        raise ValueError("‘접수 메모 쓰기’ 밑에 접수 메모에 적을 항목을 하나 이상 적어 주세요.")
    if len(set(form)) != len(form):
        raise ValueError("접수 메모에 적을 항목에 같은 이름이 두 번 있습니다.")
    if "read" not in tools:
        raise ValueError("메일을 읽지 못하면 접수 일을 할 수 없습니다. '메일 읽기'를 켜 주세요.")
    if a.get("model") not in [m["id"] for m in MODELS]:
        raise ValueError("모델을 골라 주세요.")
    return {"seat": a["seat"], "name": name, "owner": line(a.get("owner"), 12), "color": int(a.get("color") or 0) % 6, "hair": int(a.get("hair") or 0) % 4,
            "model": a["model"], "main_kind": line(a.get("main_kind"), 12) or "문의", "form": form, "tools": tools,
            "intro": line(a.get("intro"), 60), "shop": line(a.get("shop"), 12), "hired": (before or {}).get("hired") or time.strftime("%Y-%m-%d %H:%M")}


class Office:
    """사무실 하나. 워크컴퍼니와 내 사무실이 폴더와 직원을 따로 쓴다."""

    def __init__(self, key: str, title: str, root: Path, hermes, prefix: str, data: Path):
        self.key, self.title, self.root, self.h, self.prefix, self.data = key, title, root, hermes, prefix, data
        self.cv, self.lock = threading.Condition(), threading.RLock()
        self.record, self.tools = root / "기록" / "화면기록.jsonl", root / "기록" / "도구기록.jsonl"
        self.load()

    def load(self) -> None:
        """사무실 폴더를 읽어 화면 기록과 줄을 새로 만든다. 켤 때, 비울 때, 되돌릴 때 쓴다."""
        for d in ("직원", "서류철", "기록"):
            (self.root / d).mkdir(parents=True, exist_ok=True)
        self.boot = str(time.time())
        self.events = []
        self.line = defaultdict(deque)  # 자리마다 맡은 순서대로 기다리는 메일
        self.now, self.asked = {}, {}  # 자리마다 지금 맡은 메일과 일을 시작하라고 알린 때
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

    def pid(self, seat: str) -> str:
        return self.prefix + SEATS[seat]

    def emit(self, type_: str, **data):
        with self.cv:
            e = {"id": len(self.events) + 1, "t": round(time.time(), 2), "type": type_, **data}
            self.events.append(e)
            with open(self.record, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            self.cv.notify_all()

    # ── 지금 상태를 기록에서 읽기 ──
    def last(self, n: int, *types) -> dict:
        return next((e for e in reversed(self.events) if e.get("n") == n and e["type"] in types), {})

    def state(self, n: int) -> str:
        return STATE.get(self.last(n, *STATE).get("type"), "")

    def working(self) -> list:
        """맡겼는데 아직 끝나지 않은 메일."""
        return [n for n in sorted({e["n"] for e in self.events if e["type"] == "assign"}) if self.state(n) in WORKING]

    def seat_last(self, seat: str) -> str:
        """이 자리의 마지막 소식. ready면 자리에 앉아 지침서까지 읽은 것이다."""
        return next((e["type"] for e in reversed(self.events) if e.get("seat") == seat and not e.get("n") and e["type"] in ("hire", "edit", "ready", "trouble")), "")

    def seat_ready(self, seat: str) -> bool:
        return self.seat_last(seat) == "ready" and seat not in self.settling

    def need_link(self) -> None:
        """AI가 답할 수 있을 때만 새 일을 시킨다."""
        if self.h.link != "ok":
            raise ValueError({"need": "먼저 ChatGPT에 로그인해 주세요.", "bad": "ChatGPT에 연결하지 못했습니다. 위쪽 안내를 보고 다시 연결해 주세요."}.get(self.h.link, "ChatGPT 연결을 확인하고 있습니다. 잠시 뒤에 다시 눌러 주세요."))

    def job(self, n: int) -> str | None:
        return core.read(self.root, n, "일감", {}).get("일감")

    # ── 직원 뽑기 ──
    def hire(self, a: dict) -> dict:
        seat = a.get("seat")
        if SEAT_OPENS.get(seat, 99) > LECTURE:
            raise ValueError("이 자리는 다음 강의에서 채웁니다.")
        with self.lock:  # 창을 두 개 열고 동시에 눌러도 하나만 저장한다
            before = core.card(self.root, seat)
            if not before:
                self.need_link()
            if self.working():
                raise ValueError("지금 메일을 읽고 있습니다. 끝난 다음에 저장해 주세요.")
            if seat in self.settling:
                raise ValueError("직원이 준비하고 있습니다. 끝난 다음에 저장해 주세요.")
            guide = str(a.get("guide") or "").strip()
            if len(guide) < 20:
                raise ValueError("업무 지침서가 비어 있습니다. 맡길 일을 적어 주세요.")
            if len(guide) > 6000:
                raise ValueError(f"업무 지침서가 {len(guide):,}자입니다. 6,000자 안쪽으로 줄여 주세요.")
            c = clean_card(a, before)
            core.save_json(self.root / "직원" / seat / "직원카드.json", c)
            (self.root / "직원" / seat / "업무지침서.md").write_text(guide + "\n", encoding="utf-8")
            self.emit("edit" if before else "hire", seat=seat, card=c)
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
        guide = (self.root / "직원" / seat / "업무지침서.md").read_text(encoding="utf-8")
        first = not any(e["type"] == "hello" and e.get("seat") == seat for e in self.events)

        def run():
            try:
                self.emit("step", seat=seat, text="직원 폴더를 만드는 중")
                self.h.ensure(self.pid(seat), f"{self.title} {seat} 담당", self.data, c["model"])
                self.emit("step", seat=seat, text="업무 지침서를 읽는 중")
                self.h.seat(self.pid(seat), self.root, seat, c["model"], [t["set"] for t in TOOLS if t["key"] in c["tools"]], guide)
                if first:
                    hello = self.h.ask(self.pid(seat), f"오늘이 첫 출근입니다. 이름은 {c['name']}입니다. 대표에게 인사해 주세요. 한 문장, 40자 안쪽으로, 이름과 맡은 일을 넣어서 말해 주세요.")
                    self.emit("hello", seat=seat, text=hello[:120])
                self.settling.discard(seat)
                self.emit("ready", seat=seat)
                self._send(seat)  # 켜자마자 다시 앉힌 경우에는 기다리는 메일이 있을 수 있다
            except Exception as exc:
                print("자리에 앉히지 못함:", exc, file=sys.stderr)
                self.settling.discard(seat)
                self.emit("trouble", seat=seat, text="자리에 앉히지 못했습니다. 인터넷 연결을 확인하고 [다시 앉히기]를 눌러 주세요.")
        threading.Thread(target=run, daemon=True).start()

    # ── 메일 맡기기: 한 직원이 한 번에 한 통씩, 맡은 순서대로 ──
    def new_mail(self, subject: str, body: str, again: int = 0) -> int:
        with self.lock:
            n = max([int(p.name) for p in (self.root / "서류철").iterdir() if p.name.isdigit()], default=0) + 1
            core.add_mail(self.root, n, subject, body)
            self.emit("mail", n=n, subject=subject, body=body, **({"again": again} if again else {}))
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
            if state in ("done", "closed") or state == "hold" and core.read(self.root, n, "접수메모"):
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
            if self.now.get(seat) or not self.line[seat]:
                return
            n = self.now[seat] = self.line[seat].popleft()
            self.asked[seat] = time.time()
        try:
            job = self.h.add(f"메일 {n} 접수", f"메일 {n}번이 새로 왔습니다. 업무 지침서대로 접수해 주세요.", self.pid(seat))
            core.write(self.root, n, "일감", {"일감": job})
            self.h.next()
        except Exception as exc:
            print("일감을 만들지 못함:", exc, file=sys.stderr)
            self.emit("trouble", seat=seat, n=n, text="일감을 만들지 못했습니다. 다시 맡겨 주세요.")
            self.free(seat, n)

    def free(self, seat: str, n: int) -> None:
        """한 통이 끝났으니 다음 메일을 맡긴다."""
        with self.lock:
            if self.now.get(seat) == n:
                self.now[seat] = None
        threading.Thread(target=self._send, args=(seat,), daemon=True).start()

    def nudge(self) -> None:
        """맡긴 지 5초가 지나도 시작하지 않은 메일이 있으면, 시작할 때까지 5초마다 다시 알린다."""
        for seat, n in list(self.now.items()):
            if n and time.time() - self.asked.get(seat, 0) > 5 and self.state(n) == "sent":
                self.asked[seat] = time.time()
                self.h.next()

    def stop_mail(self, n: int) -> None:
        """[멈추기]. 아직 줄에 있으면 빼고, 읽는 중이면 일감을 거둔다. 이미 쓴 메모는 지우지 않는다."""
        with self.lock:
            seat, job = self.last(n, "assign").get("seat"), self.job(n)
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

    def boss(self, n: int, job: str, text: str):
        """대표가 정한 것을 서류에 붙이고 일감을 닫는다. AI를 부르지 않는다."""
        with self.lock:
            if self.state(n) != "hold" or self.job(n) != job:
                raise ValueError("이미 답한 메일입니다.")
            if not core.read(self.root, n, "접수메모"):
                raise ValueError("접수 메모가 없는 메일입니다. [다시 맡기기]를 눌러 주세요.")
            core.write(self.root, n, "대표답변", core.read(self.root, n, "대표답변", []) + [text])
            self.emit("boss", n=n, text=text)
        try:
            self.h.finish(job, "대표가 정함")
        except Exception as exc:  # 답은 이미 저장했다. Hermes의 일감 게시판에 열린 채로 남을 뿐이다
            print("일감을 닫지 못함:", exc, file=sys.stderr)

    def resume(self) -> None:
        """껐다 켠 사이에 끝났거나 멈춘 일을 화면 기록에 맞추고, 남은 일을 이어서 시킨다."""
        for n in sorted(self.working(), key=lambda n: self.last(n, "assign")["id"]):  # 맡긴 순서대로
            seat, job = self.last(n, "assign")["seat"], self.job(n)
            status, said = self.h.look(job)
            memo = core.read(self.root, n, "접수메모")
            if status in ("done", "blocked") and memo and self.last(n, "assign", "memo")["type"] == "assign":
                self.emit("memo", seat=seat, n=n, memo=memo)
            if status == "done":
                self.emit("done", seat=seat, n=n, text=said)
            elif status == "blocked":
                self.emit("hold", seat=seat, n=n, text=said, card=job)
            elif status in ("ready", "running", "todo") and not self.now.get(seat):
                self.now[seat], self.asked[seat] = n, time.time()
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
            c, mails = core.card(p, "접수"), sum(1 for _ in p.glob("서류철/*/메일.json"))
            if c or mails > (4 if self.key == "work" else 0):  # 워크컴퍼니의 네 통은 처음부터 있던 연습 메일
                out.append({"name": p.name, "when": p.name[len(self.title) + 1:], "who": c["name"] if c else "", "mails": mails})
        return sorted(out, key=lambda x: x["when"], reverse=True)

    def swap(self, name: str = "") -> None:
        """지금 사무실을 치워 두고 빈 사무실을 연다. 이름을 주면 그 지난 사무실을 되돌린다. 아무것도 지우지 않는다."""
        with self.lock:
            if self.working() or self.settling:
                raise ValueError("직원이 일하고 있습니다. 끝난 다음에 눌러 주세요.")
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
        if name and core.card(self.root, "접수"):
            self.settle("접수")  # 직원 폴더의 지침서와 도구도 그때 것으로 돌려놓는다
        with self.cv:
            self.cv.notify_all()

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
        if e.get("card") in self.halted or n and e.get("card") != self.job(n):  # 멈춘 일감과 지난 사무실의 일감은 보지 않는다
            return None
        if e["kind"] == "api":
            u = e.get("usage") or {}
            return self.emit("api", seat=seat, n=n, sec=e.get("sec"), tokens={k: u.get(k) for k in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens") if u.get(k) is not None})
        if e["kind"] == "tool_start":
            return self.emit("open", seat=seat, n=n) if tool == "open_file" else None
        self.emit("act", seat=seat, n=n, tool=tool, stopped=bool(e.get("stopped")))
        if e.get("stopped"):
            self.emit("stop", seat=seat, n=n, tool=tool, text=(e["result"] or {}).get("error", ""), said=a.get("summary"))
        elif tool == "write_memo" and e["ok"]:
            self.emit("memo", seat=seat, n=n, memo=e["result"].get("접수 메모"))
        elif tool == "kanban_block" and e["ok"]:
            self.emit("hold", seat=seat, n=n, text=a.get("reason"), card=e["card"])
        elif not e["ok"]:
            self.emit("slip", seat=seat, n=n, tool=tool, text=json.dumps(e.get("result"), ensure_ascii=False)[:200])

    # ── Hermes 일감 게시판의 소식을 화면 소식으로 바꾸기 ──
    def on_board(self, kind: str, data: dict, job: str, seat: str, n: int) -> None:
        if job in self.halted:
            return
        if not self.job(n) and self.now.get(seat) == n:  # 일감 번호를 받아 적기 전에 벌써 시작한 경우
            core.write(self.root, n, "일감", {"일감": job})
        if job != self.job(n):
            return
        if self.state(n) not in WORKING:  # 이미 화면에 맞춰 둔 소식
            pass
        elif kind == "claimed":
            self.emit("start", seat=seat, n=n, card=job)
        elif kind == "completed":
            self.emit("done", seat=seat, n=n, text=data.get("summary"))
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
        if kind in ("completed", "blocked", "gave_up"):
            self.free(seat, n)

    def _late_hold(self, seat: str, n: int, job: str, text: str) -> None:
        if self.job(n) == job and self.state(n) in WORKING:
            self.emit("hold", seat=seat, n=n, text=text, card=job)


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


def follow_board(offices: dict, h, stop, last: int):
    """누가 일을 시작하고 끝냈는지 화면에 알린다. last 다음 소식부터 본다."""
    who = {o.pid(s): (o, s) for o in offices.values() for s in SEATS}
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
        for o in offices.values():
            o.nudge()


def follow_login(h, pid: str, stop):
    """켤 때, 로그인 창이 끝났을 때, 다른 곳에서 로그인했을 때 ChatGPT 연결을 확인한다."""
    auth = h.home / "auth.json"
    stamp = lambda: auth.stat().st_mtime if auth.exists() else 0
    seen = stamp()
    h.connect(pid)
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


def handler(offices: dict, h, port: int, stop):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    guard = {"Cache-Control": "no-store", "Connection": "close",  # 연결을 이어 쓰면 거절한 요청의 본문을 다음 요청으로 읽을 수 있다
             "X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",  # 다른 웹사이트가 사무실을 자기 화면 안에 숨겨 넣지 못하게
             "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin"}
    text = lambda f: (HERE / "자료" / f).read_text(encoding="utf-8")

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
            if SEAT_OPENS.get(given, 99) > LECTURE:
                raise ValueError("이 자리는 다음 강의에서 채웁니다.")
            return given

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if self.headers.get("Host") not in hosts or u.path != "/" and not self.ours():  # 다른 페이지의 링크로는 첫 화면만 열 수 있다
                return self.out(403, {"error": "이 컴퓨터에서만 열 수 있습니다."})
            office = offices.get(q.get("office", "work"))
            try:
                if u.path == "/":
                    return self.out(200, (HERE / "web" / "office.html").read_bytes(), "text/html; charset=utf-8")
                if u.path == "/font":
                    return self.out(200, (HERE / "web" / "font" / "Galmuri11.woff2").read_bytes(), "font/woff2")
                if u.path == "/old":
                    return self.out(200, office.olds())
                if u.path == "/setup":
                    return self.out(200, {"title": office.title, "lecture": LECTURE, "tools": TOOLS, "models": MODELS, "seats": SEAT_OPENS, "guide": text("지침서_접수_워크컴퍼니.md"),
                                          "myGuide": text("지침서_접수_내사무실.md"), "shops": json.loads(text("업종예시.json"))})
                if u.path == "/record":
                    return self.out(200, office.events, boot=office.boot)
                if u.path == "/files":
                    return self.out(200, office.files(self.seat(q["seat"])))
                if u.path == "/login":
                    return self.out(200, h.login())
                if u.path == "/events":
                    return self.stream(office, int(self.headers.get("Last-Event-ID") or q.get("since", 0)), q.get("boot"))
            except (BrokenPipeError, ConnectionResetError):
                return None
            except Exception as exc:
                return self.out(400, {"error": f"{exc}"})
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
            size = int(size) if size.isdigit() else 0
            body = self.rfile.read(min(size, BIG))
            if not self.ours() or self.headers.get("X-Office") != "1":
                return self.out(403, {"error": "사무실 화면에서만 보낼 수 있습니다."})
            if size > BIG:
                return self.out(413, {"error": "글이 너무 깁니다. 줄여서 다시 보내 주세요."})
            try:
                a = json.loads(body or b"{}")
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
                if self.path == "/assign":
                    return self.out(200, {"ok": office.assign(int(a["n"]), seat) is None})
                if self.path == "/again":
                    return self.out(200, {"n": office.again(int(a["n"]), seat)})
                if self.path == "/stop":
                    return self.out(200, {"ok": office.stop_mail(int(a["n"])) is None})
                if self.path == "/boss":
                    return self.out(200, {"ok": office.boss(int(a["n"]), a["card"], a["text"].strip()[:1000]) is None})
                if self.path == "/login":
                    if a.get("check"):
                        h.link = "again"  # follow_login이 다시 확인한다
                    return self.out(200, h.login(start=not a.get("check"), change=bool(a.get("change"))))
            except Exception as exc:
                return self.out(400, {"error": f"{exc}"})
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
    free = lambda p: all(h.ours(p + middle.get(k, k + "-") + s, data) for k in roots for s in SEATS.values())
    prefix = next(p for p in [prefix, *(f"{prefix}{i}-" for i in range(2, 100))] if free(p))
    offices = {k: Office(k, title, root, h, prefix + middle.get(k, k + "-"), data) for k, (title, root) in roots.items()}
    stop = threading.Event()
    httpd = open_door(range(port, port + spare + 1), lambda p: handler(offices, h, p, stop))
    ready()

    def prepare():
        for i, o in enumerate(offices.values()):
            try:
                h.ensure(o.pid("접수"), f"{o.title} 접수 담당", data, MODELS[0]["id"])
            except Exception as exc:
                print("직원 폴더를 만들지 못함:", exc, file=sys.stderr)
            if i == 0:
                threading.Thread(target=follow_login, args=(h, o.pid("접수"), stop), daemon=True).start()
    last = newest(h)  # 남은 일을 살피는 사이에 끝난 일도 놓치지 않게, 먼저 적어 둔다
    for o in offices.values():
        threading.Thread(target=o.follow_tools, args=(stop,), daemon=True).start()
        o.resume()
    threading.Thread(target=follow_board, args=(offices, h, stop, last), daemon=True).start()
    threading.Thread(target=prepare, daemon=True).start()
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
