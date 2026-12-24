"""회사 지도의 문. 주소를 부서로 나눠 주고, 화면에 보일 상태를 한 번에 모은다. 보안 검사(Host, Origin, X-Office)는 서버가 먼저 한다."""
from __future__ import annotations

import base64
import importlib.util
import json
import re
import secrets
import sys
import threading
import time
from urllib.parse import unquote

from . import check
from .analysis import Analysis
from .asset import Asset
from .blog import Blog
from .common import HERE, WEB, load, locked, practice
from .links import Handoff
from .mine import Mine
from .office import Whole, row_key
from .video import Video

WAIT, MOST = 10, 60_000_000
ORDER = ["고객 응대", "블로그", "영상", "자산관리", "기업분석", "내 부서"]


class Rooms:
    def __init__(self, company):
        self.c, self.boot, self.parts, self.lock = company, secrets.token_hex(6), {}, threading.Lock()
        self.by = {}
        self.handoff = Handoff(self)
        for R in (Blog, Video, Asset, Analysis, Mine, Whole):
            r = R(company, self)
            self.by[r.name] = r
        self.slug = {r.slug: r for r in self.by.values()}
        self._slack = None

    def rules(self) -> dict:
        return load(self.c.data / "회사" / "더한규칙.json", {}) or {}

    def slack(self):
        """사무실 팀이 만든 connect/slack.py의 tell. 서버가 이미 불러왔으면 그것을 쓴다."""
        if getattr(self.c, "tell", None):
            return lambda c, room, who, text: self.c.tell(room, who, text)
        p = HERE / "connect" / "slack.py"
        if not p.exists():
            return None
        if self._slack is None:
            hit = next((m for m in list(sys.modules.values()) if getattr(m, "__file__", None) == str(p)), None)
            if not hit:
                spec = importlib.util.spec_from_file_location("work_office_rooms.slack", p)
                hit = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(hit)
            self._slack = hit
        return getattr(self._slack, "tell", None)

    # ── 파일 받기. 서버가 한 번에 받는 글이 짧아 화면이 잘라 보낸다 ──
    def upload(self, a: dict) -> dict:
        with self.lock:
            for k in [k for k, v in self.parts.items() if time.time() - v[1] > 900]:
                self.parts.pop(k)
            if not a.get("표"):
                a["표"] = secrets.token_hex(8)
                self.parts[a["표"]] = [bytearray(), time.time()]
            box = self.parts.get(a["표"])
            if not box:
                raise ValueError("파일을 처음부터 다시 골라 주세요.")
            box[0] += base64.b64decode(a.get("글") or "", validate=True)
            box[1] = time.time()
            if len(box[0]) > MOST:
                self.parts.pop(a["표"])
                raise ValueError("파일이 60MB보다 큽니다. 더 작은 파일로 넣어 주세요.")
        return {"표": a["표"], "크기": len(box[0])}

    def take(self, ticket) -> bytes:
        with self.lock:
            box = self.parts.pop(str(ticket or ""), None)
        if not box or not box[0]:
            raise ValueError("파일을 먼저 골라 주세요.")
        return bytes(box[0])

    # ── 주소 ──
    def get(self, path: str, q: dict):
        path = unquote(path)
        try:
            if path in ("/company", "/company/"):
                return 200, (WEB / "company.html").read_bytes(), "text/html; charset=utf-8"
            m = re.fullmatch(r"/company/(company(?:_map)?\.(?:js|css))", path)
            if m:
                return 200, (WEB / m[1]).read_bytes(), "text/javascript; charset=utf-8" if m[1].endswith("js") else "text/css; charset=utf-8"
            if path == "/c/state":
                return 200, self.state(int(q.get("turn") or -1), q.get("boot"))
            if path == "/c/replay":
                return 200, practice("연습_하루.json")
            if path == "/c/week":
                wrong = load(self.c.data / "회사" / "틀린일.json", {}) or {}
                return 200, practice("연습_일주일.json") if q.get("practice") else {"줄": [{"열쇠": row_key(r), "틀림": row_key(r) in wrong, "날": r["때"][5:10], "요일": "", "때": r["때"][11:16], **{k: r[k] for k in ("부서", "직원", "일", "결과", "됨")}, "대표의 메모": wrong.get(row_key(r), "")} for r in self.c.logs(days=7)][-300:]}
            if path == "/c/video/scene":
                return self.by["영상"].scene(q)
            if path.startswith("/c/site"):
                return self.by["블로그"].site(path[len("/c/site"):].strip("/"))
            m = re.fullmatch(r"/c/file/(video|asset|analysis)/(.+)", path)
            if m and ".." not in m[2] and "\\" not in m[2]:
                r, parts = self.slug[m[1]], m[2].split("/")
                if m[1] == "analysis":
                    return 200, locked(r.page(parts)).encode(), "text/html; charset=utf-8"
                p = r.file(parts)
                kind = r.files().get(p.suffix)
                if kind and p.is_file():
                    return 200, locked(p.read_text(encoding="utf-8")).encode() if p.suffix == ".html" else p.read_bytes(), kind
            return 404, {"error": "없는 주소입니다."}
        except (ValueError, KeyError, StopIteration, RuntimeError) as exc:
            return 400, {"error": self.c.keys.hide(f"{exc}")[:600]}

    def post(self, path: str, a: dict) -> dict:
        path = unquote(path)
        if not isinstance(a, dict):
            raise ValueError("보낸 글을 읽지 못했습니다.")
        if path == "/c/upload":
            return self.upload(a)
        m = re.fullmatch(r"/c/([a-z]+)/([a-z_]+)", path)
        do = self.slug[m[1]].do.get(m[2]) if m and m[1] in self.slug else None
        if not do:
            raise ValueError("없는 주소입니다.")
        try:
            return do(a) or {"ok": True}
        except (KeyError, TypeError, StopIteration) as exc:
            raise ValueError("보낸 글에 빠진 것이 있습니다. 화면을 새로 고치고 다시 해 주세요.") from exc
        except Exception as exc:
            said = self.c.keys.hide(f"{exc}")
            raise (exc if said == f"{exc}" else ValueError(said))

    def todo(self) -> list:
        out = []
        for r in self.by.values():
            try:
                out += r.todo()
            except Exception as exc:
                out.append({"부서": r.name, "글": f"이 부서의 기록을 읽지 못했습니다. {self.c.keys.hide(f'{exc}')[:120]}"})
        return out

    def state(self, turn: int, boot=None) -> dict:
        c = self.c
        if boot == self.boot and turn >= c.turn:
            with c.cv:
                c.cv.wait_for(lambda: c.turn > turn, WAIT)
        at = c.turn  # 모으는 사이에 바뀐 것은 다음 번에 다시 받는다
        rooms = {}
        for r in self.by.values():
            try:
                rooms[r.name] = r.state()
            except Exception as exc:
                rooms[r.name] = {"오류": f"이 부서의 기록을 읽지 못했습니다. {c.keys.hide(f'{exc}')[:300]}"}
        whole = self.by["회사 전체"]
        staff = [{k: s.get(k) for k in ("부서", "직원", "모델", "도구", "지침서", "뽑은 때")} for s in c.staff().values()]
        seats = {r.name: [{"직원": w, "하는 일": p["하는 일"], "지침서": r.guide(w), "모델": p.get("모델", "gpt-6-luna"), "도구": list(p.get("도구", ()))} for w, p in r.people.items()] for r in self.by.values()}
        seats["회사 전체"].insert(0, {"직원": check.WHO, "하는 일": "모든 부서의 글, 숫자, 자막을 원래 자료와 대조합니다. 처음 맡길 때 저절로 출근합니다.", "지침서": check.GUIDE, "모델": "gpt-6.3-astra", "도구": []})
        jobs = {k: {x: j.get(x) for x in ("일", "직원", "상태", "지금", "오류", "시작")} for k, j in c.jobs.items()}
        look = {}
        try:
            look = load(c.data / "꾸미기.json", {}) or {}
        except ValueError:
            pass
        return {"turn": at, "boot": self.boot, "지금": time.time(), "멈춤": c.stopped, "멈춘 때": c.halted_at() if c.stopped else "", "부서": ORDER, "직원": staff, "자리": seats, "일": jobs, "물음": c.asks(), "정할 일": self.todo(), "놓친 예약": c.missed(),
                "기록": c.logs()[-120:], "고객 응대": whole.desk(), "방": rooms, "꾸미기": look if isinstance(look, dict) else {}}
