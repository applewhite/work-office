"""메일함: 새 메일을 가져와 접수 담당에게 맡기고, 검증을 통과한 답장을 시험용 주소로만 보낸다.

- 받는 서버는 읽기 전용으로 연다. 읽음 표시도 바꾸지 않는다. 첨부 파일과 링크는 열지 않는다.
- 보내기는 처음에 꺼져 있다. 켜도 받는 주소는 설정에 넣은 '시험용 받는 주소' 하나뿐이고, 문의마다 한 번만 보낸다.
- 보내는 일은 이 파일이 한다. AI 직원에게는 보내는 도구가 없다.
- 연습 메일함에서는 아무것도 인터넷으로 나가지 않고, 보낸 것은 '보낸편지함' 폴더에 글 파일로만 남는다.
"""
from __future__ import annotations

import contextlib
import email
import email.policy
import hashlib
import html
import imaplib
import json
import os
import re
import smtplib
import ssl
import sys
import threading
import time
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
CARD, ROOM = "메일함", "고객 응대"
WAIT = float(os.environ.get("WORK_OFFICE_TEST_WAIT") or 20)  # 통과한 답장을 이만큼 기다렸다가 보낸다. 그 사이에 멈출 수 있다
MOST, HEAVY = 5, 3_000_000  # 한 번에 가져오는 메일 수, 받아 볼 메일의 가장 큰 크기(바이트)
KNOWN = {"gmail.com": ("smtp.gmail.com", "imap.gmail.com"), "naver.com": ("smtp.naver.com", "imap.naver.com"), "daum.net": ("smtp.daum.net", "imap.daum.net"), "hanmail.net": ("smtp.daum.net", "imap.daum.net")}
now = lambda: datetime.now().isoformat(timespec="seconds")
address = lambda v: bool(re.fullmatch(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", v or "", re.A))


class NotSent(RuntimeError):
    """보내기 전에 막혔다. 어디로도 나가지 않았다."""


def split(server: str, port: int) -> tuple:
    host, _, p = server.partition(":")
    return host, int(p) if p.isdigit() else port


def plain_ok(host: str) -> bool:
    """잠그지 않은 연결은 이 컴퓨터 안의 시험 서버에만 쓴다."""
    return host == "127.0.0.1" and bool(os.environ.get("WORK_OFFICE_TEST_MAIL"))


def as_text(raw: bytes) -> dict:
    """메일 원문에서 제목과 글만 꺼낸다. 첨부 파일은 이름도 열지 않고 몇 개인지만 센다."""
    m = email.message_from_bytes(raw, policy=email.policy.default)
    part, body = m.get_body(preferencelist=("plain", "html")), ""
    if part is not None:
        try:
            body = part.get_content()
        except (LookupError, UnicodeError):
            body = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if part.get_content_type() == "text/html":
            body = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", body)
            body = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>|</(p|div|tr|li)>", "\n", body)))
    files = sum(1 for _ in m.iter_attachments()) if m.is_multipart() else 0
    body = re.sub(r"\n{3,}", "\n\n", body.replace("\r\n", "\n").replace("\r", "\n")).strip()[:5000] or "(글이 없는 메일입니다)"
    return {"제목": " ".join(str(m["subject"] or "").split())[:200] or "제목 없음", "본문": body + (f"\n\n(첨부 파일 {files}개가 있습니다. 사무실은 첨부 파일을 열지 않습니다)" if files else ""),
            "보낸 사람": parseaddr(str(m["from"] or ""))[1], "표": " ".join(str(m["message-id"] or "").split())}


class Mailbox:
    address = staticmethod(address)

    def __init__(self, company, offices: dict, core):
        self.company, self.offices, self.core, self.keys = company, offices, core, company.keys
        self.home, self.lock, self.busy = company.data / "메일함", threading.RLock(), threading.Lock()
        self.sending = False  # 장부에 '보내기 시작'을 적고 보내는 중. 이때 멈춰도 그 한 통은 나갈 수 있다
        self.home.mkdir(parents=True, exist_ok=True)

    # ── 상태. 주소와 비밀번호는 여기에 적지 않는다 ──
    def get(self) -> dict:
        return {"방식": "", "자동 발송": False, "연습 차례": 0, **(self.core.load_json(self.home / "상태.json") or {})}

    def put(self, **v) -> None:
        with self.lock:
            self.core.save_json(self.home / "상태.json", {**self.get(), **v})

    def state(self) -> dict:
        s = self.get()
        return {"방식": s["방식"], "자동 발송": s["자동 발송"], "기다리는 답장": len(self.waiting()), "보낸 답장": sum(1 for r in self.ledger() if r["상태"] == "보냄"),
                "나가는 주소": self.keys.get(CARD).get("시험용 받는 주소", "") if s["자동 발송"] else ""}  # 켜 두었을 때만 어디로 나가는지 보인다

    def waiting(self) -> list:
        return self.core.load_json(self.home / "보낼메일.json", [])

    def ledger(self) -> list:
        path = self.home / "발송장부.jsonl"
        return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []

    def write(self, key: str, what: str, **more) -> None:
        """발송장부. 한 줄씩 쌓고 고치지 않는다. 보내기 바로 전에 먼저 적어서, 도중에 꺼져도 두 번 나가지 않는다."""
        with self.lock, open(self.home / "발송장부.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"때": now(), "문의": key, "상태": what, **more}, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def tried(self, key: str) -> bool:
        return any(r["문의"] == key and r["상태"] in ("보내기 시작", "보냄") for r in self.ledger())

    # ── 연결 ──
    def connect(self, values: dict) -> dict:
        """[메일함 연결]. 넣은 것으로 두 서버에 들어가 보고, 지금부터 오는 메일만 가져오게 자리를 적어 둔다."""
        old = self.keys.get(CARD)
        if str(values.get("주소") or old.get("주소") or "").strip().lower() != str(old.get("주소") or "").lower():  # 다른 계정이면 앞 계정의 앱 비밀번호와 서버를 쓰지 않는다
            old = {k: x for k, x in old.items() if k == "시험용 받는 주소"}
        v = {**old, **{k: str(x).strip() for k, x in values.items() if str(x).strip()}}
        if not address(v.get("주소")):
            raise ValueError("메일 주소를 적어 주세요.")
        if not v.get("앱 비밀번호"):
            raise ValueError("앱 비밀번호를 넣어 주세요. 평소에 쓰는 비밀번호가 아니라 메일 회사에서 따로 받은 것입니다.")
        send, take = KNOWN.get(v["주소"].split("@")[1].lower(), ("", ""))
        v["보내는 서버"], v["받는 서버"] = v.get("보내는 서버") or send, v.get("받는 서버") or take
        if not (v["보내는 서버"] and v["받는 서버"]):
            raise ValueError("보내는 서버와 받는 서버를 적어 주세요. 메일 회사의 도움말에 나와 있습니다.")
        if v.get("시험용 받는 주소") and not address(v["시험용 받는 주소"]):
            raise ValueError("시험용 받는 주소는 메일 주소 하나만 적어 주세요.")
        with self.inbox(v) as box:
            seat = self.mark(box)
        self.smtp(v).quit()
        self.put(**{"자동 발송": False})
        self.drop_all("메일함을 새로 연결해 보내지 않았습니다.")
        self.keys.put(CARD, v)
        self.put(**{"방식": "진짜", "자동 발송": False, **seat})
        self.company.log(ROOM, "대표", "메일함 연결", "지금부터 오는 메일만 가져옵니다.")
        return {"말": "메일함을 연결했습니다. 지금부터 오는 메일만 가져옵니다."}

    def practice(self) -> dict:
        self.drop_all("연습 메일함으로 바꿔 보내지 않았습니다.")
        self.put(**{"방식": "연습", "자동 발송": False, "연습 차례": 0, "회차": now()})  # 회차가 바뀌면 같은 연습 메일도 새 문의로 센다
        self.company.log(ROOM, "대표", "연습 메일함 켬")
        return {"말": "연습 메일함을 켰습니다. 워크컴퍼니 사무실에서 [새 메일 가져오기]를 눌러 보세요."}

    def off(self) -> None:
        self.drop_all("메일함 연결을 지워 보내지 않았습니다.")
        self.keys.drop(CARD)
        self.put(**{"방식": "", "자동 발송": False})
        self.company.log(ROOM, "대표", "메일함 연결 지움")

    def test(self) -> dict:
        """[연결 확인]. 두 서버에 들어가 보기만 한다. 메일을 보내지 않는다."""
        if self.get()["방식"] == "연습":
            return {"말": "연습 메일함이 켜져 있습니다. 메일은 인터넷으로 나가지 않습니다."}
        v = self.keys.get(CARD)
        if not v.get("앱 비밀번호"):
            raise ValueError("먼저 메일함을 연결해 주세요.")
        with self.inbox(v):
            pass
        self.smtp(v).quit()
        return {"말": "받는 서버와 보내는 서버에 모두 들어갔습니다. 메일은 보내지 않았습니다."}

    def aim(self, to: str) -> dict:
        """시험용 받는 주소를 넣는다. 켜 둔 채로 바꾸면 자동 발송을 끄고, 앞 주소로 나가려던 답장을 버린다."""
        if not address(to):
            raise ValueError("시험용 받는 주소는 메일 주소 하나만 적어 주세요.")
        with self.lock:
            moved = self.get()["자동 발송"] and to != self.keys.get(CARD).get("시험용 받는 주소")
            if moved:
                self.put(**{"자동 발송": False})
            self.keys.put(CARD, {"시험용 받는 주소": to})
        if not moved:
            return {"말": "시험용 받는 주소를 넣었습니다."}
        self.drop_all("시험용 받는 주소를 바꿔 보내지 않았습니다.")
        self.company.log(ROOM, "대표", "자동 발송 끔", "시험용 받는 주소를 바꿨습니다.")
        return {"말": "시험용 받는 주소를 바꿨습니다. 자동 발송을 끄고 기다리던 답장은 버렸습니다. 새 주소로 보내려면 다시 켜 주세요."}

    def auto(self, on: bool, to: str = "") -> dict:
        """[자동 발송 켜기]. 시험용 받는 주소가 있어야 켜진다. to는 화면에 적어 두고 아직 저장하지 않은 주소다."""
        s = self.get()
        if not on:
            self.put(**{"자동 발송": False})
            late = self.sending
            self.drop_all("자동 발송을 꺼서 보내지 않았습니다.")
            self.company.log(ROOM, "대표", "자동 발송 끔")
            return {"말": "자동 발송을 껐습니다. " + ("이미 보내기 시작한 답장 한 통은 나갈 수 있습니다." if late else "답장은 초안까지만 만듭니다.")}
        self.company.check()
        if not s["방식"]:
            raise ValueError("먼저 [메일함 연결]이나 [연습 메일함으로 하기]를 눌러 주세요.")
        if to:
            self.aim(to)
        if not address(self.keys.get(CARD).get("시험용 받는 주소")):
            raise ValueError("시험용 받는 주소를 먼저 넣어 주세요. 답장은 이 주소로만 나갑니다.")
        self.put(**{"자동 발송": True})
        self.company.log(ROOM, "대표", "자동 발송 켬", "검증을 통과한 답장만 시험용 주소로 보냅니다.")
        return {"말": "자동 발송을 켰습니다. 지금부터 검증을 통과한 답장만 아래 주소로 한 번씩 보냅니다."}

    # ── 받기 ──
    @contextlib.contextmanager
    def inbox(self, v: dict):
        host, port = split(v["받는 서버"], 993)
        box = None
        try:
            try:
                box = imaplib.IMAP4(host, port, timeout=20) if plain_ok(host) else imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=20)
            except (OSError, imaplib.IMAP4.error) as exc:
                raise RuntimeError(f"받는 서버에 연결하지 못했습니다. 서버 이름과 인터넷 연결을 확인해 주세요. ({type(exc).__name__})") from None
            try:
                box.login(v["주소"], v["앱 비밀번호"])
            except (imaplib.IMAP4.error, UnicodeError):
                raise RuntimeError("받는 서버가 주소나 앱 비밀번호를 받아들이지 않았습니다. 네이버라면 메일의 [POP3/IMAP 설정]에서 IMAP/SMTP를 ‘사용함’으로 했는지도 확인해 주세요.") from None
            if box.select("INBOX", readonly=True)[0] != "OK":
                raise RuntimeError("받은편지함을 열지 못했습니다.")
            yield box
        finally:
            if box:
                with contextlib.suppress(Exception):
                    box.logout()

    def mark(self, box) -> dict:
        """지금 있는 마지막 메일의 번호. 이보다 뒤에 온 것만 가져온다."""
        ids = (box.uid("SEARCH", None, "ALL")[1][0] or b"").split()
        return {"편지함": (box.response("UIDVALIDITY")[1][0] or b"").decode(), "마지막": int(ids[-1]) if ids else 0}

    def new_ones(self) -> tuple:
        """(새로 온 메일, 다 넣은 다음에 적어 둘 상태)"""
        s = self.get()
        if s["방식"] == "연습":
            all_, i = json.loads((HERE / "자료" / "연습메일함.json").read_text(encoding="utf-8")), s["연습 차례"]
            two = all_[i:i + (2 if i == 0 else 1)]
            return [{**m, "표": f"{m['번호']}-{s.get('회차', '')}"} for m in two], {"연습 차례": i + len(two)}
        with self.inbox(self.keys.get(CARD)) as box:
            place = self.mark(box)
            if place["편지함"] != s.get("편지함"):  # 메일 회사가 번호를 새로 매겼다. 예전 메일을 쏟아 넣지 않게 지금부터 다시 센다
                return [], place
            ids = [int(x) for x in (box.uid("SEARCH", None, "UID", f"{s['마지막'] + 1}:*")[1][0] or b"").split() if int(x) > s["마지막"]][:MOST]
            out = []
            for i in ids:
                size = re.search(rb"RFC822\.SIZE (\d+)", b" ".join(x if isinstance(x, bytes) else x[0] for x in box.uid("FETCH", str(i), "(RFC822.SIZE)")[1] if x))
                big = size and int(size[1]) > HEAVY
                got = box.uid("FETCH", str(i), "(BODY.PEEK[HEADER])" if big else "(BODY.PEEK[])")[1]
                raw = next((x[1] for x in got if isinstance(x, tuple)), b"")
                m = as_text(raw)
                if big:
                    m["본문"] = "(너무 큰 메일이라 글을 가져오지 않았습니다. 메일함에서 직접 열어 보세요)"
                out.append({**m, "표": m["표"] or f"{place['편지함']}:{i}"})
            return out, {"마지막": ids[-1]} if ids else {}

    def fetch(self, key: str = "work") -> dict:
        """[새 메일 가져오기]. 새 메일을 문 앞에 놓고 접수 담당에게 맡긴다. 답장은 초안까지만 만든다."""
        self.company.check()
        s, office = self.get(), self.offices[key]
        if not s["방식"]:
            raise ValueError("연결된 메일함이 없습니다. [설정]의 메일함 카드에서 연결하거나 [연습 메일함으로 하기]를 눌러 주세요.")
        if s["방식"] == "연습" and key != "work":
            raise ValueError("연습 메일은 워크컴퍼니 사무실로 옵니다. 위에서 [워크컴퍼니]를 눌러 주세요.")
        if not self.busy.acquire(blocking=False):
            raise ValueError("새 메일을 가져오고 있습니다. 잠시 기다려 주세요.")
        try:
            got, after = self.new_ones()
            seen, new = self.core.load_json(self.home / "받은메일.json", {}), []
            for m in got:
                k = hashlib.sha256(m["표"].encode()).hexdigest()[:20]
                if k in seen:
                    continue
                n = office.new_mail(m["제목"], m["본문"], box=k, **({"practice": 1} if s["방식"] == "연습" else {}))
                seen[k] = {"사무실": key, "번호": n, "때": now()}
                self.core.save_json(self.home / "받은메일.json", seen)
                new.append(n)
            self.put(**after)
        finally:
            self.busy.release()
        gave = 0
        for n in new:
            with contextlib.suppress(ValueError):
                office.assign(n, "접수")
                gave += 1
        self.company.log(ROOM, "메일함", "새 메일 가져오기", f"{len(new)}통")
        tail = "" if not new else " 접수 담당에게 맡겼습니다." if gave == len(new) else " 직원이 준비되면 [모두 맡기기]를 눌러 주세요."
        return {"n": new, "말": f"새 메일 {len(new)}통을 가져왔습니다.{tail}" if new else "새로 온 메일이 없습니다."}

    # ── 보내기 ──
    def hear(self, office, e: dict) -> None:
        """검증을 통과한 답장이 나오면 보낼 줄에 세운다. 메일함으로 들어온 문의만 해당한다."""
        if e["type"] != "clear" or not self.get()["자동 발송"]:
            return
        key = office.last(e["n"], "mail").get("box")
        if not key:
            return
        with self.lock:
            if self.tried(key) or any(w["문의"] == key for w in self.waiting()):
                return
            if self.company.stopped:
                return self.drop({"문의": key, "사무실": office.key, "번호": e["n"]}, "모두 멈춘 동안 나온 답장이라 보내지 않았습니다.")
            self.core.save_json(self.home / "보낼메일.json", [*self.waiting(), {"문의": key, "사무실": office.key, "번호": e["n"], "줄 선 때": now(), "보낼 때": time.time() + WAIT}])
        office.emit("queue", n=e["n"], due=time.time() + WAIT)

    def drop(self, w: dict, why: str) -> None:
        self.write(w["문의"], "버림", 까닭=why)
        self.offices[w["사무실"]].emit("drop", n=w["번호"], text=why)
        self.company.log(ROOM, "메일함", f"메일 {w['번호']}번 답장", why, ok=False)

    def drop_all(self, why: str) -> int:
        with self.lock:
            all_ = self.waiting()
            self.core.save_json(self.home / "보낼메일.json", [])
        for w in all_:
            self.drop(w, why)
        return len(all_)

    def why_not(self, w: dict) -> str:
        """이 답장을 보내면 안 되는 까닭. 멈춘 동안 줄에 있던 것은 다시 켜도 보내지 않는다."""
        if self.company.stopped or self.company.halted_at() >= w["줄 선 때"]:
            return "모두 멈추기를 눌러 보내지 않고 버렸습니다."
        return "" if self.get()["자동 발송"] else "자동 발송을 꺼서 보내지 않았습니다."

    def tick(self) -> None:
        """줄에 선 답장을 본다."""
        for w in self.waiting():
            why = self.why_not(w)
            if why:
                self.take(w) and self.drop(w, why)
            elif time.time() >= w["보낼 때"] and self.take(w):
                self.send(w)

    def take(self, w: dict) -> bool:
        with self.lock:
            all_ = self.waiting()
            left = [x for x in all_ if x["문의"] != w["문의"]]
            self.core.save_json(self.home / "보낼메일.json", left)
            return len(left) < len(all_)

    def run(self, stop) -> None:
        while not stop.wait(0.4):
            try:
                self.tick()
            except Exception as exc:
                print("보낼 메일을 살피지 못함:", self.keys.hide(f"{exc}"), file=sys.stderr)

    def smtp(self, v: dict):
        host, port = split(v["보내는 서버"], 465)
        try:
            if plain_ok(host):
                s = smtplib.SMTP(host, port, timeout=20)
            elif port == 587:
                s = smtplib.SMTP(host, port, timeout=20)
                s.starttls(context=ssl.create_default_context())
            else:
                s = smtplib.SMTP_SSL(host, port, timeout=20, context=ssl.create_default_context())
        except (OSError, smtplib.SMTPException) as exc:
            hint = " 보내는 서버에 smtp.naver.com:587을 넣고 다시 연결해 보세요." if host == "smtp.naver.com" and port == 465 else ""
            raise NotSent(f"보내는 서버에 연결하지 못했습니다. ({type(exc).__name__}){hint}") from None
        try:
            s.login(v["주소"], v["앱 비밀번호"])
        except (OSError, smtplib.SMTPException, UnicodeError):
            s.close()
            raise NotSent("보내는 서버가 주소나 앱 비밀번호를 받아들이지 않았습니다.") from None
        return s

    def rehearsed(self, office, n: int) -> bool:
        """연습 메일함에서 온 문의인가. 나중에 진짜 메일함을 연결해도 그 답장은 인터넷으로 내보내지 않는다."""
        m = office.last(n, "mail")
        return bool(m.get("practice")) or any((x["제목"], x["본문"]) == (m.get("subject"), m.get("body")) for x in json.loads((HERE / "자료" / "연습메일함.json").read_text(encoding="utf-8")))

    def send(self, w: dict) -> None:
        """한 통을 보낸다. 받는 사람은 언제나 시험용 받는 주소다. 문의에 적힌 주소나 직원이 쓴 글에서 가져오지 않는다."""
        office, n, key, v, practice = self.offices[w["사무실"]], w["번호"], w["문의"], self.keys.get(CARD), self.get()["방식"] == "연습" or self.rehearsed(self.offices[w["사무실"]], w["번호"])
        to, s = v.get("시험용 받는 주소"), None
        try:
            if not address(to):
                raise NotSent("시험용 받는 주소가 없습니다.")
            if office.state(n) != "queue" or self.core.check(office.root, n):
                raise NotSent("보내기 전에 다시 보니 답장이 바뀌었거나 고칠 것이 있습니다.")
            d = self.core.read(office.root, n, "답장")[-1]
            if not practice:
                m = EmailMessage(policy=email.policy.SMTP)
                m["From"], m["To"], m["Subject"] = v["주소"], to, "[시험] " + " ".join(d["제목"].split())
                m.set_content("(AI 사무실이 시험용 받는 주소로 보낸 시험 답장입니다.)\n\n" + d["본문"])
                s = self.smtp(v)
            with self.lock:
                if self.tried(key):
                    raise NotSent("이미 보낸 문의입니다.")
                self.company.check()  # 보내기 바로 앞에서 한 번 더 본다. 메일 서버에 들어가는 몇 초 사이에 끄거나 바꿨을 수 있다
                why = self.why_not(w)
                if why or self.keys.get(CARD).get("시험용 받는 주소") != to:
                    raise NotSent(why or "시험용 받는 주소를 바꿔 보내지 않았습니다.")
                self.write(key, "보내기 시작", 번호=n)
                self.sending = True
            if practice:
                out = self.company.room("보낸편지함") / f"{office.title}_메일{n:02d}.txt"
                out.write_text(f"연습 메일함입니다. 실제로 나가지 않았습니다.\n제목: {d['제목']}\n\n{d['본문']}\n", encoding="utf-8")
            else:
                s.send_message(m, from_addr=v["주소"], to_addrs=[to])
        except Exception as exc:
            stopped, began = type(exc).__name__ == "Stopped", self.tried(key)
            why = "모두 멈추기를 눌러 보내지 않고 버렸습니다." if stopped else f"{self.keys.hide(str(exc))}" if isinstance(exc, NotSent) else "보내는 도중에 끊겨 나갔는지 알 수 없습니다. 두 번 가지 않게 다시 보내지 않습니다. 시험용 메일함을 확인해 주세요." if began else "답장을 보내지 못했습니다."
            return self.drop(w, why)
        finally:
            self.sending = False
            if s:
                with contextlib.suppress(Exception):
                    s.quit()
        self.write(key, "보냄", 번호=n)
        say = "연습 메일함이라 ‘보낸편지함’ 폴더에만 남겼습니다." if practice else "시험용 주소로 보냈습니다."
        office.emit("mailed", n=n, text=say)
        self.company.log(ROOM, "메일함", f"메일 {n}번 답장 보내기", say)
