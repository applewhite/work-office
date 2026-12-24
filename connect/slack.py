"""Slack: 직원 이름으로 글을 올리고, 대표가 그 글에 단 답을 사무실로 가져온다.

앱 하나와 봇 토큰 하나만 쓴다. 토큰은 설정 화면에서 넣고 base.Keys만 읽는다. 연결하지 않으면 아무 일도 하지 않는다.
부서에서는 tell(company, 부서, 누가, 글)만 부른다. 바로 돌아오고, 올리는 일은 뒤에서 한다.
"""
from __future__ import annotations

import html
import json
import os
import queue
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

CARD = "Slack"
API = os.environ.get("WORK_OFFICE_TEST_SLACK") or "https://slack.com/api/"
FACE = {"접수 담당": ":inbox_tray:", "견적 담당": ":abacus:", "답장 담당": ":pencil2:", "검증 담당": ":mag:", "메일함": ":email:", "대표": ":bust_in_silhouette:"}
ROOMS = {"블로그": ":memo:", "영상": ":clapper:", "자산관리": ":bank:", "기업분석": ":bar_chart:"}
WHY = {"invalid_auth": "봇 토큰이 맞지 않습니다. xoxb-로 시작하는 토큰을 다시 복사해 주세요.", "not_authed": "봇 토큰이 비어 있습니다.",
       "account_inactive": "이 앱은 Slack에서 지워졌습니다.", "token_revoked": "봇 토큰이 취소됐습니다. 앱을 다시 설치해 주세요.",
       "missing_scope": "앱의 권한이 모자랍니다. Slack 앱 설정의 [OAuth & Permissions]에서 빠진 권한을 더하고 앱을 다시 설치한 다음, 봇 토큰을 넣고 [Slack 연결]을 다시 눌러 주세요.", "ratelimited": "Slack이 잠시 쉬어 달라고 합니다. 조금 뒤에 다시 눌러 주세요."}
MANIFEST = {
    "display_information": {"name": "AI Office", "description": "AI 직원이 한 일을 올리고 대표의 답을 받습니다."},
    "features": {"bot_user": {"display_name": "ai-office", "always_online": True}},
    "oauth_config": {"scopes": {"bot": ["chat:write", "chat:write.customize", "channels:read", "channels:join", "channels:history"]}},
    "settings": {"org_deploy_enabled": False, "socket_mode_enabled": False, "token_rotation_enabled": False},
}
APP_LINK = "https://api.slack.com/apps?" + urllib.parse.urlencode({"new_app": 1, "manifest_json": json.dumps(MANIFEST, ensure_ascii=False, separators=(",", ":"))})
PRIVATE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|(?<!\d)\d{6}\s?-\s?[1-8]\d{6}(?!\d)|(?<!\d)0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}(?!\d)", re.A)  # 메일 주소, 주민등록번호, 전화번호 모양
esc = lambda s: str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def tell(company, room: str, who: str, text: str) -> None:
    """부서에서 부르는 함수. 연결돼 있지 않으면 조용히 넘어간다."""
    line = getattr(company, "slack", None)
    if line and line.on():
        line.put(who, text, room=room)


class Slack:
    def __init__(self, company, offices: dict, core):
        self.company, self.offices, self.core, self.keys = company, offices, core, company.keys
        self.path, self.todo, self.stop, self.error = company.data / "Slack_이어진글.json", queue.Queue(500), threading.Event(), ""
        saved = core.load_json(self.path) or {}
        self.threads, self.asked, self.lock = saved.get("글", {}), saved.get("물음", {}), threading.Lock()
        self.mine = deque(maxlen=50)  # Slack에서 온 답. 사무실이 다시 올리지 않게 한다

    def on(self) -> bool:
        k = self.keys.get(CARD)
        return bool(k.get("봇 토큰") and k.get("채널") and self.core.load_json(self.path.with_name("Slack_상태.json"), {}).get("방"))

    def room_id(self) -> str:
        return (self.core.load_json(self.path.with_name("Slack_상태.json")) or {}).get("방", "")

    # ── Slack에 요청 ──
    def call(self, method: str, token: str = "", **p) -> dict:
        data = urllib.parse.urlencode({k: json.dumps(v) if isinstance(v, bool) else v for k, v in p.items() if v is not None}).encode()
        req = urllib.request.Request(API + method, data, {"Authorization": "Bearer " + (token or self.keys.get(CARD).get("봇 토큰", "")), "Content-Type": "application/x-www-form-urlencoded; charset=utf-8"})
        for _ in range(4):
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    out = json.load(r)
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 429:
                    raise RuntimeError(f"Slack이 응답하지 않습니다({exc.code}).") from None
                self.stop.wait(min(30, float(exc.headers.get("Retry-After") or 5)))
            except OSError:
                raise RuntimeError("Slack에 연결하지 못했습니다. 인터넷 연결을 확인해 주세요.") from None
        else:
            raise RuntimeError(WHY["ratelimited"])
        if not out.get("ok"):
            raise RuntimeError(WHY.get(out.get("error"), f"Slack이 거절했습니다: {out.get('error')}"))
        return out

    def connect(self, values: dict) -> dict:
        v = {**self.keys.get(CARD), **{k: str(x).strip() for k, x in values.items() if str(x).strip()}}
        token, name = v.get("봇 토큰", ""), v.get("채널", "").lstrip("#")
        if not token.startswith("xoxb-"):
            raise ValueError("xoxb-로 시작하는 봇 토큰을 넣어 주세요.")
        if not name:
            raise ValueError("글을 올릴 채널 이름을 적어 주세요.")
        self.call("auth.test", token)
        found, cursor = None, ""
        while not found:
            page = self.call("conversations.list", token, types="public_channel", exclude_archived=True, limit=200, cursor=cursor or None)
            found, cursor = next((c for c in page["channels"] if c["name"] == name), None), (page.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                break
        if not found:
            raise ValueError(f"Slack에 ‘{name}’ 채널이 없습니다. 공개 채널로 먼저 만들어 주세요.")
        self.call("conversations.join", token, channel=found["id"])
        self.keys.put(CARD, {"봇 토큰": token, "채널": name})
        self.core.save_json(self.path.with_name("Slack_상태.json"), {"방": found["id"]})
        self.company.log("회사 전체", "대표", "Slack 연결")
        return {"말": "Slack을 연결했습니다. [시험 글 보내기]를 눌러 보세요."}

    def off(self) -> None:
        self.keys.drop(CARD)
        self.path.with_name("Slack_상태.json").unlink(missing_ok=True)
        self.threads, self.asked = {}, {}
        self.keep()

    def test(self) -> dict:
        if not self.on():
            raise ValueError("먼저 봇 토큰과 채널을 넣고 [Slack 연결]을 눌러 주세요.")
        self.post("접수 담당", "대표님, 안녕하세요. Slack에서도 인사드립니다. 제가 물어보면 그 글에 답을 달아 주세요.")
        return {"말": "Slack 채널에 접수 담당의 이름으로 글을 올렸습니다."}

    # ── 올리기 ──
    def post(self, who: str, text: str, thread: str | None = None, room: str = "") -> str:
        self.company.check()  # 멈춘 동안에는 밖으로 글을 내보내지 않는다
        r = self.call("chat.postMessage", channel=self.room_id(), text=esc(PRIVATE.sub("●●●", self.keys.hide(str(text or ""))))[:3500], username=f"{who} · {room}" if room and room != "고객 응대" else who,
                      icon_emoji=FACE.get(who) or ROOMS.get(room, ":robot_face:"), thread_ts=thread, unfurl_links=False, unfurl_media=False)
        return r["ts"]

    def put(self, who: str, text: str, **more) -> None:
        try:
            self.todo.put_nowait({"who": who, "text": text, **more})
        except queue.Full:  # 연결이 오래 끊겨 밀렸으면 새 글은 버린다. 기록은 사무실에 남아 있다
            pass

    def keep(self) -> None:
        with self.lock:
            self.core.save_json(self.path, {"글": self.threads, "물음": self.asked})

    def hear(self, office, e: dict) -> None:
        """고객 응대의 소식 가운데 사람이 볼 것만 올린다. 메일 한 통이 글 하나고, 나머지는 그 글에 이어서 단다."""
        if not self.on() or not e.get("n"):
            return
        n, seat, kind = e["n"], e.get("seat"), e["type"]
        mail = office.last(n, "mail")
        if mail.get("trap"):
            return
        if office.key != "work" or mail.get("box") and not mail.get("practice"):  # 진짜 고객의 글일 수 있다. 번호만 알리고 내용은 사무실에서 본다
            say = {"hold": "에 대표님이 정할 일이 있습니다. 사무실에서 답해 주세요.", "clear": "의 답장이 보낼 준비가 됐습니다.", "mailed": "의 답장을 시험용 주소로 보냈습니다.", "drop": "의 답장을 보내지 않았습니다. 사무실에서 확인해 주세요."}.get(kind)
            return self.put(f"{seat} 담당" if seat else "메일함", f"{'@대표 ' if kind == 'hold' else ''}{office.title} 메일 {n}번{say}", key=f"{office.key}:{n}") if say else None
        who, key = f"{seat} 담당" if seat else "메일함", f"{office.key}:{n}"
        say = {"assign": f"메일 {n}번을 맡았습니다.", "done": e.get("text"), "clear": "확인을 마쳤습니다. 보낼 준비가 됐습니다.", "back": "고칠 것이 있어 답장 담당에게 돌려보냈습니다.", "mailed": e.get("text"), "drop": e.get("text")}.get(kind)
        if kind == "hold":
            self.put(who, f"@대표 {e.get('text') or ''}\n이 글에 답을 달아 주시면 그대로 전하겠습니다. 직접 하시려면 ‘직접 처리’라고 적어 주세요.", key=key, ask={"사무실": office.key, "번호": n, "일감": e.get("card")})
        elif kind == "boss" and (key, e["text"]) in self.mine:
            self.mine.remove((key, e["text"]))
        elif kind == "boss":
            self.put("대표", f"(사무실 화면에서) {e['text']}", key=key)
        elif say:
            self.put(who, say, key=key, first=f"메일 {n}번. {office.last(n, 'mail').get('subject', '')}")

    def watch_asks(self) -> None:
        """다른 부서가 대표에게 물은 것도 올린다. 한 번 올린 물음은 다시 올리지 않는다."""
        for a in self.company.asks():
            key = f"ask:{a['번호']}"
            if key not in self.asked and key not in self.threads:
                self.threads[key] = ""  # 올리는 중
                private = a["부서"] == "자산관리"
                self.put(a["직원"], "@대표 " + ("자산관리 부서에 볼 일이 있습니다. 회사 지도에서 확인해 주세요." if private else f"{a['물음']}\n이 글에 답을 달아 주시면 그대로 전하겠습니다."), room=a["부서"], key=key, **({} if private else {"ask": {"물음": a["번호"]}}))

    def run(self, stop) -> None:
        self.stop = stop
        threading.Thread(target=self.read_loop, daemon=True).start()
        while not stop.is_set():
            try:
                t = self.todo.get(timeout=3)
            except queue.Empty:
                if self.on() and not self.company.stopped:
                    self.watch_asks()
                continue
            if not self.on() or self.company.stopped:
                continue
            try:
                key = t.get("key")
                if key and not self.threads.get(key) and t.get("first"):
                    self.threads[key] = self.post("메일함", t["first"])
                    stop.wait(1.1)
                ts = self.post(t["who"], t["text"], self.threads.get(key) or None if key else None, t.get("room", ""))
                if key and not self.threads.get(key):
                    self.threads[key] = ts
                if t.get("ask"):
                    self.asked[key] = {**t["ask"], "글": self.threads[key], "올린 때": ts}
                self.keep()
                self.error = ""
            except Exception as exc:
                self.error = "" if type(exc).__name__ == "Stopped" else self.keys.hide(f"{exc}")
            stop.wait(1.1)  # 한 채널에는 1초에 한 번쯤만 올릴 수 있다

    # ── 대표의 답 읽기 ──
    def read_loop(self) -> None:
        while not self.stop.wait(2):
            for key, w in list(self.asked.items()):
                if not self.on() or self.company.stopped:
                    break
                try:
                    self.read_one(key, w)
                    self.error = ""
                except Exception as exc:
                    self.error = self.keys.hide(f"{exc}")
                if self.stop.wait(1.3):  # 1분에 50번 안쪽으로 읽는다
                    return

    def read_one(self, key: str, w: dict) -> None:
        office = self.offices.get(w.get("사무실"))
        if office and (office.state(w["번호"]) != "hold" or office.job(w["번호"]) != w["일감"]) or not office and w.get("물음") not in [a["번호"] for a in self.company.asks()]:
            self.asked.pop(key, None)  # 사무실 화면에서 이미 답했다
            return self.keep()
        page = self.call("conversations.replies", channel=self.room_id(), ts=w["글"], oldest=w["올린 때"], limit=50)
        said = [m for m in page["messages"] if float(m["ts"]) > float(w["올린 때"]) and m.get("user") and not m.get("bot_id") and not m.get("subtype")]
        text = html.unescape(re.sub(r"<[^>]*>", "", said[0].get("text", ""))).strip()[:1000] if said else ""
        if not text:
            return
        self.asked.pop(key, None)
        self.keep()
        if office:
            self.mine.append((key, text))
            office.boss(w["번호"], w["일감"], text, mine=text.startswith("직접 처리"))
        else:
            self.answer(w["물음"], text)

    def answer(self, n: int, text: str) -> None:
        """다른 부서의 물음에 답한다. 부서가 answered를 만들어 두었으면 그 부서가 이어서 일하게 한다."""
        a = self.company.answer(n, text)
        go_on = getattr(getattr(getattr(self.company, "rooms", None), "by", {}).get(a["부서"]), "answered", None)
        if go_on:
            go_on(a)
