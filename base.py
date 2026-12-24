"""부서가 함께 쓰는 바탕: 열쇠 보관, 일한 기록, 대표가 정할 일, 모두 멈추기, 뒤에서 도는 일, 예약, 직원 부르기.

부서 파일(departments/*.py)과 메일·Slack 연결이 이 파일만 보고 쓴다. 화면이나 웹 서버는 모른다.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import traceback
from datetime import datetime, timedelta
from pathlib import Path

ROOMS = ["고객 응대", "블로그", "영상", "자산관리", "기업분석", "내 부서"]
DAYS = "월화수목금토일"


class Stopped(RuntimeError):
    """대표가 [모두 멈추기]를 눌렀다."""


def save(path: Path, value) -> None:
    """쓰다가 꺼져도 앞의 파일이 남게, 옆에 쓴 다음 바꿔 끼운다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".쓰는중_")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1))
    for i in range(20):  # 윈도우에서는 다른 프로그램이 그 파일을 읽는 동안 바꾸지 못한다
        try:
            os.replace(name, path)
            return
        except PermissionError:
            time.sleep(0.05 * (i + 1))
    os.unlink(name)
    raise RuntimeError(f"{path.name} 파일을 다른 프로그램이 쓰고 있습니다. 닫고 다시 눌러 주세요.")


def load(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


class Keys:
    """열쇠는 사무실 폴더 밖에 둔다. 값은 연결 프로그램만 읽고, 화면·기록·직원에게는 넣었는지만 알린다."""

    def __init__(self, data: Path):
        self.path = data.parent / f"{data.name}_열쇠" / "열쇠.json"
        self.lock = threading.Lock()

    def get(self, card: str) -> dict:
        return (load(self.path, {}) or {}).get(card, {})

    def put(self, card: str, values: dict) -> None:
        with self.lock:
            now = load(self.path, {}) or {}
            now[card] = {**now.get(card, {}), **{k: v.strip() for k, v in values.items() if v.strip()}}
            save(self.path, now)
            if os.name != "nt":
                self.path.parent.chmod(0o700)
                self.path.chmod(0o600)

    def drop(self, card: str) -> None:
        with self.lock:
            now = load(self.path, {}) or {}
            if now.pop(card, None) is not None:
                save(self.path, now)

    def has(self, card: str) -> list:
        """넣은 항목의 이름만 돌려준다."""
        return sorted(self.get(card))

    def hide(self, text: str) -> str:
        """오류 글이나 기록에 열쇠가 섞여 나가지 않게 지운다."""
        for card in (load(self.path, {}) or {}).values():
            for v in card.values():
                if len(v) >= 6:
                    text = text.replace(v, "●●●●")
        return text


class Company:
    def __init__(self, data: Path, h):
        self.data, self.h, self.keys = data, h, Keys(data)
        self.cv, self.jobs, self.turn = threading.Condition(), {}, 0  # turn은 화면이 새로 그릴 때를 안다
        self.plans = {}  # 예약할 수 있는 일: 이름 → 함수
        data.mkdir(parents=True, exist_ok=True)

    def room(self, name: str) -> Path:
        p = self.data / name
        p.mkdir(parents=True, exist_ok=True)
        return p

    def touch(self) -> None:
        with self.cv:
            self.turn += 1
            self.cv.notify_all()

    # ── 일한 기록. 한 줄에 하나씩 쌓고 고치지 않는다 ──
    def log(self, room: str, who: str, what: str, result: str = "", ok: bool = True, **more) -> dict:
        row = {"때": datetime.now().isoformat(timespec="seconds"), "부서": room, "직원": who, "일": what, "결과": self.keys.hide(str(result))[:2000], "됨": ok, **more}
        with self.cv, open(self.data / "일한기록.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.touch()
        return row

    def logs(self, room: str = "", days: int = 0) -> list:
        path = self.data / "일한기록.jsonl"
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []
        since = (datetime.now() - timedelta(days=days)).isoformat() if days else ""
        return [r for r in rows if (not room or r["부서"] == room) and r["때"] >= since]

    # ── 대표가 정할 일. 답이 오면 on_answer에 걸어 둔 함수를 부른다 ──
    def asks(self, open_only: bool = True) -> list:
        return [a for a in load(self.data / "대표책상.json", []) if not (open_only and a.get("답"))]

    def ask_boss(self, room: str, who: str, question: str, choices: list = (), ref: dict | None = None) -> int:
        with self.cv:
            all_ = load(self.data / "대표책상.json", [])
            n = max([a["번호"] for a in all_], default=0) + 1
            all_.append({"번호": n, "때": datetime.now().isoformat(timespec="seconds"), "부서": room, "직원": who, "물음": question, "고를 것": list(choices), "가리키는 것": ref or {}, "답": ""})
            save(self.data / "대표책상.json", all_)
        self.touch()
        return n

    def answer(self, n: int, text: str) -> dict:
        with self.cv:
            all_ = load(self.data / "대표책상.json", [])
            a = next(x for x in all_ if x["번호"] == n)
            if a["답"]:
                raise ValueError("이미 답한 일입니다.")
            a["답"], a["답한 때"] = text.strip()[:2000], datetime.now().isoformat(timespec="seconds")
            save(self.data / "대표책상.json", all_)
        self.log(a["부서"], "대표", "답함", text)
        return a

    # ── 모두 멈추기 ──
    @property
    def stopped(self) -> bool:
        return bool((load(self.data / "멈춤.json") or {}).get("멈춤"))

    def halt(self, on: bool) -> None:
        save(self.data / "멈춤.json", {"멈춤": on, "때": datetime.now().isoformat(timespec="seconds")})
        self.log("회사 전체", "대표", "모두 멈춤" if on else "다시 켬")

    def halted_at(self) -> str:
        return (load(self.data / "멈춤.json") or {}).get("때", "")

    def check(self) -> None:
        """AI를 부르기 전, 밖으로 내보내기 바로 전에 부른다."""
        if self.stopped:
            raise Stopped("모두 멈춘 상태입니다. 회사 지도에서 [다시 켜기]를 누르면 이어서 할 수 있습니다.")

    # ── 뒤에서 도는 일. 부서마다 한 번에 하나 ──
    def start(self, room: str, what: str, do, who: str = "") -> dict:
        self.check()
        with self.cv:
            if self.jobs.get(room, {}).get("상태") == "하는 중":
                raise ValueError(f"{room} 부서는 '{self.jobs[room]['일']}'을 하고 있습니다. 끝나면 다시 눌러 주세요.")
            job = self.jobs[room] = {"일": what, "직원": who, "상태": "하는 중", "시작": time.time(), "지금": "", "결과": None, "오류": ""}

        def go():
            try:
                job["결과"] = do(lambda now, who="": self._say(job, now, who))
                job["상태"] = "끝남"
                self.log(room, job["직원"], what, job["지금"], 초=round(time.time() - job["시작"], 1))
            except Exception as exc:
                job["상태"], job["오류"] = "멈춤" if isinstance(exc, Stopped) else "못 함", self.keys.hide(f"{exc}")[:900]
                save(self.data / "마지막오류.log", self.keys.hide(traceback.format_exc()))
                self.log(room, job["직원"], what, job["오류"], ok=False, 초=round(time.time() - job["시작"], 1))
            self.touch()
        threading.Thread(target=go, daemon=True, name=f"{room}:{what}").start()
        self.touch()
        return job

    def _say(self, job: dict, now: str, who: str) -> None:
        self.check()
        job["지금"], job["직원"] = now, who or job["직원"]
        self.touch()

    # ── 예약. 사무실이 켜져 있을 때만 돈다 ──
    def plan(self, name: str, do) -> None:
        self.plans[name] = do

    def timetable(self) -> dict:
        return load(self.data / "예약.json", {}) or {}

    def book(self, name: str, at: str, days: str = DAYS, on: bool = True) -> dict:
        if name not in self.plans:
            raise ValueError("예약할 수 없는 일입니다.")
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at) or not days or set(days) - set(DAYS):
            raise ValueError("시각은 07:30처럼, 요일은 월화수목금처럼 적어 주세요.")
        with self.cv:
            t = self.timetable()
            t[name] = {"시각": at, "요일": days, "켬": on, "정한 때": datetime.now().isoformat(timespec="seconds"), "마지막": t.get(name, {}).get("마지막", "")}
            save(self.data / "예약.json", t)
        self.touch()
        return t[name]

    @staticmethod
    def due(p: dict, now: datetime) -> str:
        """now까지 돌았어야 하는 가장 가까운 때. 없으면 빈 글."""
        for back in range(8):
            d = now - timedelta(days=back)
            at = datetime.combine(d.date(), datetime.strptime(p["시각"], "%H:%M").time())
            if at <= now and DAYS[at.weekday()] in p["요일"]:
                return at.isoformat(timespec="minutes") if at.isoformat() > p["정한 때"] else ""
        return ""

    def missed(self, now: datetime | None = None, late: int = 10) -> list:
        """꺼져 있어서 건너뛴 예약의 이름. 저절로 돌리지 않고 대표가 [지금 돌리기]를 누르게 한다."""
        now = now or datetime.now()
        return [k for k, p in self.timetable().items() if p["켬"] and (d := self.due(p, now)) and d > p["마지막"] and now - datetime.fromisoformat(d) > timedelta(minutes=late)]

    def run_plan(self, name: str, at: str = "") -> None:
        with self.cv:
            t = self.timetable()
            if name in t:
                t[name]["마지막"] = at or datetime.now().isoformat(timespec="minutes")
                save(self.data / "예약.json", t)
        self.plans[name]()

    def clock(self, stop: threading.Event, every: float = 20) -> None:
        while not stop.wait(every):
            now = datetime.now()
            for name, p in self.timetable().items():
                d = p["켬"] and name in self.plans and self.due(p, now)
                if d and d > p["마지막"] and now - datetime.fromisoformat(d) <= timedelta(minutes=10) and not self.stopped:
                    try:
                        self.run_plan(name, d)
                    except Exception as exc:
                        self.log("회사 전체", "예약", name, f"{exc}", ok=False)

    # ── 직원. 고객 응대 부서의 네 자리는 server.py가 따로 다룬다 ──
    def staff(self) -> dict:
        return load(self.data / "직원명부.json", {}) or {}

    def hire(self, room: str, who: str, guide: str, tools: list = (), model: str = "gpt-6-luna") -> dict:
        """tools는 Hermes 도구 묶음 이름. 부서 직원에게는 web만 줄 수 있다(파일과 명령은 프로그램이 대신 다룬다)."""
        if set(tools) - {"web"}:
            raise ValueError("줄 수 없는 도구입니다.")
        if not guide.strip():
            raise ValueError("업무 지침서가 비어 있습니다.")
        with self.cv:
            all_ = self.staff()
            old = all_.get(f"{room}/{who}", {})
            used = {x["자리"] for x in all_.values()}
            pid = old.get("자리") or next(p for i in range(1, 200) if (p := f"{self.h.prefix}d{i}") not in used and self.h.ours(p, self.data))
            all_[f"{room}/{who}"] = {"자리": pid, "부서": room, "직원": who, "지침서": guide.strip(), "도구": list(tools), "모델": model, "뽑은 때": old.get("뽑은 때") or datetime.now().isoformat(timespec="seconds")}
            save(self.data / "직원명부.json", all_)
        new = all_[f"{room}/{who}"]
        try:
            self._seat(new)
        except Exception:  # 자리를 못 만들었으면 앉은 것으로 남기지 않는다. 다시 누르면 처음부터 한다
            with self.cv:
                all_ = self.staff()
                all_.update({f"{room}/{who}": old}) if old else all_.pop(f"{room}/{who}", None)
                save(self.data / "직원명부.json", all_)
            raise
        self.log(room, who, "지침서를 고침" if old else "출근함")
        return new

    def _seat(self, s: dict) -> None:
        self.h.ensure(s["자리"], f"{s['부서']} {s['직원']}", self.data, s["모델"])
        home = self.h.profile(s["자리"])
        (home / "SOUL.md").write_text(s["지침서"] + "\n", encoding="utf-8")
        (home / "config.yaml").write_text(self.h.config(s["모델"], s["도구"]).replace("enabled: [office]", "enabled: []"), encoding="utf-8")

    def ask(self, room: str, who: str, text: str, image: Path | None = None, timeout: int = 420) -> str:
        """직원 한 명에게 일을 시키고 답을 글로 받는다. 저장은 부른 쪽이 한다."""
        self.check()
        s = self.staff().get(f"{room}/{who}")
        if not s:
            raise ValueError(f"{who} 자리가 비어 있습니다. 먼저 [직원 뽑기]를 눌러 주세요.")
        if not (self.h.profile(s["자리"]) / "office.json").exists():
            self._seat(s)
        with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as f:
            f.write(text)
        try:
            out = self.h.run("-p", s["자리"], "chat", "-Q", "--query-file", f.name, *(["--image", str(image)] if image else []), timeout=timeout)
        finally:
            Path(f.name).unlink(missing_ok=True)
        self.check()  # 기다리는 동안 멈췄으면 답을 쓰지 않는다
        return "\n".join(x for x in out.splitlines() if not x.startswith("session_id:")).strip()

    def ask_json(self, room: str, who: str, text: str, **k):
        for again in ("", "\n\n앞의 답은 JSON 형식이 아니었습니다. JSON만 다시 써 주세요."):
            s = re.sub(r"^```(?:json)?|```$", "", self.ask(room, who, text + again, **k).strip(), flags=re.M).strip()
            starts = [i for i in (s.find("{"), s.find("[")) if i >= 0]
            if starts:
                try:
                    return json.JSONDecoder().raw_decode(s[min(starts):])[0]
                except ValueError:
                    pass
        raise RuntimeError(f"{who}의 답을 읽지 못했습니다. 다시 눌러 주세요.")
