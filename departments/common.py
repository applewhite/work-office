"""부서 파일이 함께 쓰는 것: 부서의 뼈대(Room), 파일 이름 다듬기, 주소 확인, 결과 화면 가두기."""
from __future__ import annotations

import csv
import html
import importlib.util
import io
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent  # company 폴더
WEB, DATA = HERE / "web", HERE / "자료" / "회사"
_spec = importlib.util.spec_from_file_location("work_office_rooms.base", HERE / "base.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
save, load, DAYS = base.save, base.load, base.DAYS
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}  # 윈도우에서 검은 명령 창이 뜨지 않게
LUNA, TERRA, ASTRA = "gpt-6-luna", "gpt-6.1-terra", "gpt-6.3-astra"
HOLE = re.compile(r"\[대표가 채울 곳[^\]]*\]")
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")
# 사거나 팔라고 권하는 말. '주식매수선택권 부여'처럼 공시의 이름에 든 말과 '팔 때 드는 비용'은 막지 않는다
OPINION = re.compile(r"(?<!공개)매수(?!\s*(?:청구|선택))|매도(?!\s*청구)|목표\s*주가|목표가|투자\s*의견|추천(?:합|드립|할\s*만)"
                     r"|(?<![가-힣])(?:사야|팔아야)\s*(?:합|할|하|한|해|돼|됩)"
                     r"|(?<![가-힣])(?:사는|파는|사\s?두는|들고 있는|갖고 있는)\s*(?:게|것이|것도|편이|쪽이)\s*(?:더\s*)?(?:좋|낫|나아|유리|바람직|현명|안전)"
                     r"|(?<![가-힣])(?:살|팔)\s*(?:때(?:입|이다|다[.!\s]|라고|가 (?:됐|되었|왔))|만(?:합|하다|한 (?:때|주식|종목))|(?:시점|시기|기회|타이밍)(?:입|이다))"
                     r"|(?<![가-힣])(?:사|파)(?:세요|십시오|시기 바)|(?<![가-힣])(?:사|팔아)\s?두(?:세요|십시오)|(?<![가-힣])(?:사도|팔아도|사면|팔면|사 두면)\s*(?:좋|됩|괜찮)|비중을\s*(?:늘리|줄이)(?:세요|십시오|는 (?:게|편이|것이))")
# 앞날을 내다보는 말. '이어질지 볼 것', '늘어날 것인지'는 묻는 말이라 막지 않는다
FUTURE = re.compile(r"(?<![가-힣])(?:오를|내릴|떨어질|늘|늘어날|줄|줄어들|커질|작아질|성장할|증가할|감소할|개선될|악화될|좋아질|나빠질|나아질|이어질|지속될|계속될|회복할|회복될|반등할|상승할|하락할|확대될|축소될)\s*(?:것(?:입|이다|이며|이고|이라고|으로 (?:보|예|전|기)|임|\s*같)|전망|가능성이 (?:높|큽|크))"
                    r"|(?:전망|예상|기대)(?:됩니다|된다|되며|되고|합니다|한다)")
_write = threading.Lock()


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def half(num, den=1, places: int = 1) -> float:
    """num ÷ den을 보통 반올림한다(5는 올림, 음수는 0에서 먼 쪽). 화면, 보고서, 검증 담당이 받는 표가 모두 이 함수를 쓴다.
    파이썬의 round는 5를 짝수 쪽으로 보내고 소수를 조금 틀리게 담으므로(38328.5 → 38328) 분수로 셈한다."""
    x, k = Fraction(str(num)) / Fraction(str(den)), 10 ** places
    n = int(abs(x) * k + Fraction(1, 2))
    return (-n if x < 0 else n) / k if n else 0.0


def practice(name: str):
    """프로그램에 들어 있는 연습 자료. 모두 지어낸 것이고, 아닌 것은 파일 안에 출처를 적었다."""
    p = DATA / name
    return json.loads(p.read_text(encoding="utf-8")) if p.suffix == ".json" else p.read_text(encoding="utf-8")


def safe(name: str, most: int = 30) -> str:
    """사람이 적은 글을 파일 이름으로 쓴다. 윈도우에서 못 쓰는 글자와 폴더를 벗어나는 표시를 뺀다."""
    s = re.sub(r"[^\w가-힣 .-]+", " ", str(name or "")).strip(" .")
    s = re.sub(r"\s+", " ", s).replace("..", ".")[:most].strip(" .")
    if not s or s.upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}:
        raise ValueError("이름을 한글, 영어, 숫자로 다시 적어 주세요.")
    return s


def line(v, most: int = 200) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:most]


def public(url: str) -> str:
    """인터넷 주소만 연다. 이 컴퓨터나 집 안 기기의 주소는 열지 않는다."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("인터넷 주소가 아닙니다.")
    for a in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), type=socket.SOCK_STREAM):
        if not ipaddress.ip_address(a[4][0].split("%")[0]).is_global:
            raise ValueError("인터넷에 있는 주소가 아닙니다.")
    path = urllib.parse.quote(u.path, safe="/%:@!$&'()*+,;=~-._")
    return urllib.parse.urlunsplit((u.scheme, u.netloc.encode("idna").decode() if not u.netloc.isascii() else u.netloc, path, urllib.parse.quote(u.query, safe="=&%/:@!$'()*+,;?~-._"), ""))


class _Only(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, public(newurl))


def opens(url: str) -> str:
    """주소가 정말 열리는지 본다. 열리면 '열림', 아니면 까닭."""
    try:
        req = urllib.request.Request(public(url), headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.build_opener(_Only).open(req, timeout=15) as r:
            return "열림" if r.status == 200 else f"{r.status}"
    except urllib.error.HTTPError as exc:
        return f"{exc.code}"
    except Exception as exc:
        return type(exc).__name__


def locked(page: str) -> str:
    """직원이 쓴 글로 만든 화면을 보여 줄 때, 그 안에서 프로그램이 돌거나 사무실을 누르지 못하게 가둔다."""
    rule = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; form-action 'none'; base-uri 'none'\">"
    return re.sub(r"(<meta charset=[^>]*>)", lambda m: m[1] + rule, page, count=1) if re.search(r"<meta charset=[^>]*>", page) else rule + page


SHEET = """body{font:17px/1.75 "Pretendard Variable",Pretendard,"Apple SD Gothic Neo","Malgun Gothic",sans-serif;max-width:860px;margin:0 auto;padding:36px 28px 60px;color:#101630;word-break:keep-all;overflow-wrap:break-word}
h1{font-size:28px;line-height:1.35;margin:0 0 8px}h2{font-size:20px;margin:34px 0 8px}p{margin:0 0 12px}small,.dim{color:#5B6690;font-size:15px}
table{border-collapse:collapse;width:100%;font-size:16px}td,th{border-bottom:1px solid #D5DCF2;padding:8px 6px;text-align:right}td:first-child,th:first-child{text-align:left}th{font-weight:600;color:#5B6690}
.al{background:#F6FBD3;border-left:6px solid #C9E43B;padding:12px 16px;margin:14px 0}.src{font-size:15px}a{color:#1836C4}sup a{text-decoration:none;font-size:12px}
.bar{display:flex;gap:10px;align-items:center;margin:4px 0}.bar span{width:44px}.bar i{height:16px;background:#244AFF}.bar i.b{background:#9AA7D6}"""


def page(title: str, body: str) -> str:
    return f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(title)}</title><style>{SHEET}</style></head><body>{body}</body></html>'


def rows_of(raw: bytes) -> list:
    """표 파일(CSV)을 읽는다. 엑셀이 저장한 한글 파일은 글자 방식이 다르다."""
    for code in ("utf-8-sig", "cp949", "utf-16"):
        try:
            text = raw.decode(code)
            break
        except UnicodeError:
            continue
    else:
        raise ValueError("글자를 읽지 못했습니다. 엑셀에서 'CSV UTF-8'로 다시 저장해 주세요.")
    if "\x00" in text or not text.strip():
        raise ValueError("표 파일(CSV)이 아닙니다. 엑셀에서 'CSV UTF-8'로 저장한 파일을 골라 주세요.")
    first = text.strip().splitlines()[0]
    return [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter="\t" if first.count("\t") > first.count(",") else ",") if any(c.strip() for c in r)]


def won(text) -> int:
    s = re.sub(r"[^\d.()-]", "", str(text or ""))
    if not re.search(r"\d", s):
        return 0
    n = round(float(re.sub(r"[^\d.]", "", s) or 0))
    return -n if s.startswith("-") or s.startswith("(") else n


def particle(before: str, word: str) -> str:
    """프로그램이 끼운 숫자 뒤의 조사를 맞춘다. 3억 원으로, 12%로."""
    last = {"%": "트"}.get(before[-1:], before[-1:])
    last = {**dict(zip("0123456789", "영일이삼사오육칠팔구"))}.get(last, last)
    end = (ord(last) - 44032) % 28 if "가" <= last <= "힣" else 0
    pairs = {"은": "은는", "는": "은는", "이": "이가", "가": "이가", "을": "을를", "를": "을를", "과": "과와", "와": "과와"}
    if word in ("으로", "로"):
        return "으로" if end and end != 8 else "로"
    return pairs[word][0 if end else 1]


def fill(text: str, facts: dict) -> str:
    """{{이름표}} 자리에 프로그램이 계산한 값을 넣는다. 직원은 숫자를 직접 쓰지 않는다."""
    def put(m):
        v = facts.get(m[1].strip())
        if v is None:
            return f"[없는 숫자 {m[1]}]"
        return v + (particle(v, m[2]) if m[2] else "")
    return re.sub(r"\{\{([^{}]+)\}\}(?:(으로|로|은|는|이|가|을|를|과|와)(?![가-힣]))?", put, text)


def tool(name: str) -> str | None:
    """방금 설치한 프로그램은 켜져 있던 사무실이 모를 수 있어, 흔히 깔리는 폴더도 본다."""
    home = Path.home()
    if os.name == "nt":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        spots = [local / "Microsoft/WinGet/Links", Path(os.environ.get("ProgramFiles") or "C:/Program Files") / "nodejs", Path("C:/ffmpeg/bin"), Path("C:/ProgramData/chocolatey/bin")]
        names = [f"{name}.exe", f"{name}.cmd"]
    else:
        spots, names = [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), home / ".local/bin"], [name]
    return next((w for n in names if (w := shutil.which(n))), None) or next((str(s / n) for s in spots for n in names if (s / n).exists()), None)


def show_folder(path: Path) -> None:
    """탐색기나 파인더로 폴더를 연다."""
    if os.environ.get("WORK_OFFICE_QUIET"):
        return
    if os.name == "nt":
        os.startfile(path)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Room:
    """부서 하나. 부서 파일은 people(뽑을 수 있는 직원)과 do(화면이 부르는 일), state(화면에 보여 줄 것)만 채운다."""
    name, slug, people = "", "", {}

    def __init__(self, company, rooms):
        self.c, self.rooms, self.do, self._said = company, rooms, {}, ""
        self.dir = company.room(self.name)
        self.path = lambda *a: self.dir.joinpath(*a)

    # ── 직원 ──
    def guide(self, who: str) -> str:
        """처음 지침서에 대표가 나중에 더한 규칙을 붙인다."""
        rules = (load(self.c.data / "회사" / "더한규칙.json", {}) or {}).get(f"{self.name}/{who}", [])
        g = self.people[who]["지침서"].strip()
        return g + ("\n\n[대표가 더한 규칙]\n" + "\n".join(f"- {r}" for r in rules) if rules else "")

    def has(self, who: str) -> bool:
        return f"{self.name}/{who}" in self.c.staff()

    def hire(self, a: dict):
        who = a.get("직원")
        if who not in self.people:
            raise ValueError("이 부서에 없는 자리입니다.")
        p, guide = self.people[who], str(a.get("지침서") or "")[:8000]
        if a.get("모델") not in (None, LUNA, TERRA, ASTRA):
            raise ValueError("모델을 골라 주세요.")
        return self.start("직원 뽑기", lambda say: (say(f"{who}{particle(who, '이')} 첫 출근을 합니다.", who), self.c.hire(self.name, who, guide.strip() or self.guide(who), p.get("도구", ()), a.get("모델") or p.get("모델", LUNA)))[1] and None, who)

    def need(self, who: str) -> None:
        """따로 뽑지 않아도 되는 자리는 처음 일을 시킬 때 기본 지침서로 앉힌다."""
        if not self.has(who):
            self.c.hire(self.name, who, self.guide(who), self.people[who].get("도구", ()), self.people[who].get("모델", LUNA))

    def seated(self, *who) -> None:
        for w in who:
            if not self.has(w):
                raise ValueError(f"{w}이 아직 없습니다. 먼저 {w} 자리의 [직원 뽑기]를 눌러 주세요.")

    def _timed(self, call, who: str, label: str, text: str, k: dict, room: str = ""):
        t, ok = time.time(), False
        try:
            r = call(room or self.name, who, text, **k)
            ok = True
            return r
        finally:  # 10-4의 시간 재기와 시험 기록이 이 줄을 읽는다. 맡긴 글은 적지 않는다
            with _write, open(self.c.room("회사") / "맡긴기록.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"때": now(), "부서": self.name, "직원": who, "일": label, "초": round(time.time() - t, 1), "보낸 글자": len(text), "됨": ok}, ensure_ascii=False) + "\n")

    def ask(self, who: str, text: str, label: str, room: str = "", **k) -> str:
        return self._timed(self.c.ask, who, label, text, k, room)

    def ask_json(self, who: str, text: str, label: str, need=(), room: str = "", **k):
        """JSON으로 받고, 있어야 할 이름이 다 있는지까지 본다."""
        r = self._timed(self.c.ask_json, who, label, text, k, room)
        if need and not (isinstance(r, dict) and all(n in r for n in need)):
            raise RuntimeError(f"{who}의 답에 빠진 곳이 있습니다. 다시 눌러 주세요.")
        return r

    # ── 뒤에서 도는 일 ──
    def start(self, what: str, work, who: str = "") -> dict:
        self.c.start(self.name, what, work, who)
        return {"ok": True}

    def busy(self) -> bool:
        return self.c.jobs.get(self.name, {}).get("상태") == "하는 중"

    def idle(self) -> None:
        if self.busy():
            raise ValueError(f"{self.name} 부서가 '{self.c.jobs[self.name]['일']}'을 하고 있습니다. 끝나면 다시 눌러 주세요.")

    def numbered(self, folder: str) -> list:
        """번호를 이름으로 쓰는 기록들. 쓰다 만 파일은 건너뛰고 몇 개인지 적어 둔다."""
        out, bad = [], 0
        for p in self.path(folder).glob("*.json") if self.path(folder).exists() else []:
            if not p.stem.isdigit():
                continue
            try:
                a = json.loads(p.read_text(encoding="utf-8"))
                assert isinstance(a, dict) and a["번호"] == int(p.stem)
                out.append(a)
            except (ValueError, KeyError, AssertionError, OSError):
                bad += 1
        self.broken = bad
        return sorted(out, key=lambda a: a["번호"])

    def next_no(self, folder: str) -> int:
        d = self.path(folder)
        return 1 + max([int(p.stem) for p in d.glob("*.json") if p.stem.isdigit()] if d.exists() else [0], default=0)

    def tell(self, who: str, text: str) -> None:
        """Slack이 연결돼 있으면 알린다. 사무실 팀의 connect/slack.py가 없거나 끊겼으면 조용히 넘어간다."""
        try:
            f = self.rooms.slack()
            if f:
                f(self.c, self.name, who, text)
        except Exception as exc:
            self.c.log(self.name, who, "Slack에 알리지 못함", f"{exc}", ok=False)

    def state(self) -> dict:
        return {}

    def todo(self) -> list:
        """대표가 볼 일. 회사 지도와 아침 브리핑이 함께 읽는다."""
        return []

    def files(self) -> dict:
        """화면에서 열 수 있는 파일의 폴더와 종류. 여기 없는 것은 열지 않는다."""
        return {}
