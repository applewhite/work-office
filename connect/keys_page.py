"""설정 화면. 바깥과 잇는 열쇠를 여기에서만 받고, 넣었는지만 알려 준다. 값은 화면, 기록, 오류 글 어디에도 돌려주지 않는다.

GET  /settings          화면
GET  /k/state           카드마다 무엇을 넣었는지
POST /k/<카드>          {"do": "넣기" | "지우기" | "시험하기" | …, "값": {항목: 글}}
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
FIELDS = {
    "메일함": ["주소", "앱 비밀번호", "시험용 받는 주소", "받는 서버", "보내는 서버"],
    "Cloudflare": ["프로젝트 이름"],
    "모의계좌": ["계좌번호", "앱키", "시크릿"],
    "공시 인증키": ["인증키"],
    "Slack": ["봇 토큰", "채널"],
}


def find_npx() -> str | None:
    """방금 설치한 Node.js는 켜져 있던 Hermes가 모를 수 있어, 흔히 깔리는 폴더도 본다."""
    spots = [os.path.join(os.environ.get("ProgramFiles") or "C:/Program Files", "nodejs", "npx.cmd")] if os.name == "nt" else ["/opt/homebrew/bin/npx", "/usr/local/bin/npx"]
    return shutil.which("npx") or next((s for s in spots if os.path.exists(s)), None)


def with_node(npx: str) -> dict:
    """npx가 옆에 있는 node를 찾게 그 폴더를 앞에 둔다."""
    return {**os.environ, "NO_COLOR": "1", "PATH": os.path.dirname(npx) + os.pathsep + os.environ.get("PATH", "")}


def veil(s) -> str:
    """계정 이름과 메일은 앞 두 글자만 보인다."""
    return str(s or "").strip()[:2] + "●●●"


class KeysPage:
    def __init__(self, company, h, mail, slack, app_link: str):
        self.company, self.h, self.keys, self.mail, self.slack, self.app_link = company, h, company.keys, mail, slack, app_link
        self.cloud, self.rows, self.sign = "", [], None  # Cloudflare 연결을 마지막으로 확인한 결과와 화면에 보일 줄, 열어 둔 로그인

    def state(self) -> dict:
        cards = {name: {"넣음": [f for f in fields if f in self.keys.has(name)], "항목": fields} for name, fields in FIELDS.items()}
        cards["메일함"].update(self.mail.state())
        cards["Slack"].update({"연결됨": self.slack.on(), "탈": self.slack.error, "앱 만들기": self.app_link})
        cards["Cloudflare"].update({"확인": self.cloud, "본 것": self.rows, "로그인 중": bool(self.sign and self.sign.poll() is None)})
        return {"카드": cards, "ChatGPT": self.h.link, "멈춤": self.company.stopped}

    def get(self, path: str) -> tuple:
        if path == "/settings":
            return 200, (HERE / "web" / "settings.html").read_bytes(), "text/html; charset=utf-8"
        if path == "/k/state":
            return 200, self.state()
        return 404, {"error": "없는 주소입니다."}

    def post(self, card: str, a: dict) -> dict:
        if card not in FIELDS:
            raise ValueError("없는 카드입니다.")
        do = str(a.get("do") or "")
        values = {k: str(v)[:500].strip() for k, v in (a.get("값") or {}).items() if k in FIELDS[card] and str(v).strip()}
        if any(re.search(r"[\x00-\x1f\x7f]", v) for v in values.values()):
            raise ValueError("줄을 바꾸지 말고 한 줄로 넣어 주세요.")
        out = {"메일함": self.of_mail, "Cloudflare": self.of_cloud, "모의계좌": self.of_paper, "공시 인증키": self.of_dart, "Slack": self.of_slack}[card](do, values) or {}
        return {"말": out.get("말", ""), **self.state()}

    def need(self, card: str, values: dict) -> dict:
        """이미 넣은 항목은 비워 두어도 그대로 둔다."""
        left = [f for f in FIELDS[card] if f not in values and f not in self.keys.has(card)]
        if left:
            raise ValueError(f"비어 있는 곳이 있습니다: {', '.join(left)}")
        return {**self.keys.get(card), **values}

    def of_mail(self, do: str, values: dict) -> dict:
        m = self.mail
        if do == "넣기":
            if m.get()["방식"] and set(values) == {"시험용 받는 주소"}:
                return m.aim(values["시험용 받는 주소"])
            return m.connect(values)
        if do == "지우기":
            m.off()
            return {"말": "메일함 연결을 지웠습니다."}
        if do == "연습":
            return m.practice()
        if do == "시험하기":
            return m.test()
        if do in ("자동 발송 켜기", "자동 발송 끄기"):
            return m.auto(do.endswith("켜기"), values.get("시험용 받는 주소", ""))
        raise ValueError("없는 버튼입니다.")

    def of_slack(self, do: str, values: dict) -> dict:
        if do == "넣기":
            return self.slack.connect(values)
        if do == "지우기":
            self.slack.off()
            return {"말": "Slack 연결을 지웠습니다."}
        if do == "시험하기":
            return self.slack.test()
        raise ValueError("없는 버튼입니다.")

    def of_paper(self, do: str, values: dict) -> dict:
        return self.store("모의계좌", do, values, self.look_paper, "모의계좌에 넣은 것을 저장했습니다. 자산관리 부서의 [잔고 불러오기]에서 씁니다.")

    def of_dart(self, do: str, values: dict) -> dict:
        return self.store("공시 인증키", do, values, self.look_dart, "공시 인증키를 저장했습니다. 기업분석 부서의 [공시 숫자 받기]에서 씁니다.")

    def store(self, card: str, do: str, values: dict, look, said: str) -> dict:
        if do == "지우기":
            self.keys.drop(card)
            self.forget(card)
            self.company.log("회사 전체", "대표", f"{card} 지움")
            return {"말": f"{card} 카드에 넣은 것을 지웠습니다."}
        all_ = self.need(card, values)
        if do == "시험하기":
            look(all_)
            return {"말": "글자 수와 모양이 맞습니다. 진짜 연결은 " + ("자산관리 부서의 [잔고 불러오기]" if card == "모의계좌" else "기업분석 부서의 [공시 숫자 받기]") + "를 눌러 확인합니다."}
        if do != "넣기":
            raise ValueError("없는 버튼입니다.")
        look(all_)
        self.keys.put(card, values)
        self.forget(card)
        self.company.log("회사 전체", "대표", f"{card} 넣음")
        return {"말": said}

    def forget(self, card: str) -> None:
        """앱키로 받아 둔 하루짜리 접근 허락. 키를 지우거나 바꾸면 함께 지운다."""
        if card == "모의계좌":
            (self.keys.path.parent / "모의허락.json").unlink(missing_ok=True)

    @staticmethod
    def look_paper(v: dict) -> None:
        if not re.fullmatch(r"\d{8}-?\d{2}", v["계좌번호"]):
            raise ValueError("계좌번호는 숫자 열 자리입니다. 12345678-01처럼 적어 주세요.")
        if len(v["앱키"]) < 20 or len(v["시크릿"]) < 40 or not re.fullmatch(r"[\x21-\x7e]+", v["앱키"] + v["시크릿"]):
            raise ValueError("앱키나 시크릿이 짧거나 빈 곳이 섞여 있습니다. 끝까지 복사했는지 확인해 주세요.")

    @staticmethod
    def look_dart(v: dict) -> None:
        if not re.fullmatch(r"[0-9A-Za-z]{40}", v["인증키"]):
            raise ValueError("공시 인증키는 영어와 숫자 마흔 글자입니다. 끝까지 복사했는지 확인해 주세요.")

    # ── Cloudflare. 로그인 정보는 이 프로그램이 갖지 않는다. 사용자가 눌렀을 때만 도구를 부른다 ──
    def of_cloud(self, do: str, values: dict) -> dict:
        if do == "지우기":
            self.keys.drop("Cloudflare")
            self.cloud, self.rows = "", []
            return {"말": "프로젝트 이름을 지웠습니다. Cloudflare 로그인은 그대로 있습니다."}
        if do == "넣기":
            name, site = self.need("Cloudflare", values)["프로젝트 이름"], ""
            m = re.fullmatch(r"(?:https?://)?(([a-z0-9-]+)\.[a-z0-9-]+\.workers\.dev)(?:/.*)?", name.lower())
            if m:  # 블로그 주소를 통째로 넣어도 된다. 그러면 올린 뒤에 주소가 같은지도 본다
                site, name = m[1], m[2]
            if not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,56}[a-z0-9])?", name):
                raise ValueError("프로젝트 이름은 영어 소문자, 숫자, 줄표로만 적습니다. 예: my-company-blog")
            if values:
                self.keys.drop("Cloudflare")
                self.keys.put("Cloudflare", {"프로젝트 이름": name, "블로그 주소": site})
                self.cloud, self.rows = "", []
            return {"말": f"프로젝트 이름({name})을 넣었습니다. [연결 확인]을 눌러 올라갈 곳을 봐 주세요."}
        npx = find_npx()
        if not npx:
            raise ValueError("이 컴퓨터에 Node.js가 없습니다. 실습 페이지의 안내대로 설치한 다음 다시 눌러 주세요.")
        if do == "로그인":
            if self.sign and self.sign.poll() is None:
                self.sign.terminate()
            self.sign = subprocess.Popen([npx, "--yes", "wrangler", "login"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=with_node(npx), **QUIET)
            threading.Timer(300, lambda s=self.sign: s.poll() is None and s.terminate()).start()  # 로그인하지 않고 창을 닫았으면 5분 뒤에 거둔다
            return {"말": "브라우저에 Cloudflare 로그인 창이 열립니다. 처음에는 1분쯤 걸립니다. 허락한 다음 [연결 확인]을 눌러 주세요."}
        if do == "시험하기":
            return self.look_cloud(npx)
        raise ValueError("없는 버튼입니다.")

    @staticmethod
    def wrangler(npx: str, *words) -> tuple:
        """보기만 하는 명령을 부른다. 답에는 이름과 메일이 들어 있으므로 기록에 남기지 않는다."""
        try:
            r = subprocess.run([npx, "--yes", "wrangler", *words, "--json"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=with_node(npx), **QUIET)
        except subprocess.TimeoutExpired:
            raise RuntimeError("2분을 기다렸지만 답이 없습니다. 인터넷 연결을 확인하고 다시 눌러 주세요.") from None
        for m in re.finditer(r"^[\[{]", r.stdout, re.M):  # 앞에 다른 안내가 붙어 나와도 읽는다
            try:
                return r.returncode, json.JSONDecoder().raw_decode(r.stdout[m.start():])[0], r.stdout + r.stderr
            except ValueError:
                continue
        return r.returncode, None, r.stdout + r.stderr

    def look_cloud(self, npx: str) -> dict:
        """로그인했는지, 어느 계정의 어느 블로그에 올라가는지 본다. 올리지는 않는다."""
        code, me, text = self.wrangler(npx, "whoami")
        if code or not isinstance(me, dict) or not me.get("loggedIn"):
            self.cloud, self.rows = "로그인 필요", []
            if not re.search(r"not authenticated|not logged in|\"loggedIn\": *false", text, re.I):
                self.cloud = ""
                raise RuntimeError("로그인했는지 확인하지 못했습니다. 인터넷 연결을 확인하고 다시 눌러 주세요.")
            return {"말": "아직 Cloudflare에 로그인하지 않았습니다. [브라우저에서 로그인]을 눌러 주세요."}
        self.cloud, accounts = "연결됨", [a for a in me.get("accounts") or [] if isinstance(a, dict)]
        self.rows = [["로그인한 계정", ", ".join(veil(a.get("name")) for a in accounts[:3]) or "이름을 받지 못함"], ["로그인한 메일", veil(me.get("email")) if me.get("email") else "받지 못함"]]
        card = self.keys.get("Cloudflare")
        name, site = card.get("프로젝트 이름"), card.get("블로그 주소")
        if not name:
            self.rows.append(["올라갈 프로젝트", "아직 넣지 않음"])
            return {"말": "로그인돼 있습니다. 프로젝트 이름을 넣고 다시 눌러 주세요."}
        code, got, text = self.wrangler(npx, "deployments", "list", "--name", name)
        there = True if code == 0 and isinstance(got, list) else False if re.search(r"10007|does not exist", text) else None
        self.rows.append(["올라갈 프로젝트", name + {True: " (이 계정에 있음)", False: " (이 계정에 없음)", None: " (이 계정에 있는지 확인하지 못함)"}[there]])
        self.rows.append(["내가 적은 주소", f"https://{site} (올린 뒤에 실제 주소와 같은지 봅니다)" if site else "적지 않음. 실제 주소는 처음 올린 뒤에 보입니다"])  # 올리기 전에 실제 주소를 읽어 오는 명령이 wrangler에 없다
        return {"말": {True: "로그인돼 있고, 이 계정에 블로그가 있습니다. Cloudflare 화면에서 내 블로그의 이름과 주소를 아래와 견줘 주세요.",
                      False: "로그인돼 있지만 이 계정에는 이 이름의 블로그가 없습니다. 이대로 올리면 새 블로그가 생깁니다. 이름과 로그인한 계정을 다시 봐 주세요.",
                      None: "로그인돼 있습니다. 이 계정에 블로그가 있는지는 확인하지 못했습니다. Cloudflare의 [Workers & Pages]에서 직접 봐 주세요."}[there]}
