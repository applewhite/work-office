"""사무실이 쓰는 Hermes를 다룬다: 직원 자리(프로필) 만들기, 일감 넣고 거두기, 로그인, 켜고 끄기.

화면이나 웹 서버는 모른다. 나중에 Hermes 앱의 플러그인으로 옮겨도 이 파일은 그대로 쓴다.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUIET = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}  # 윈도우에서 검은 명령 창이 뜨지 않게


def end(p) -> None:
    """시간이 지난 Hermes를 끈다. 윈도우에서는 딸린 프로그램까지 꺼야 한다. 하나라도 남으면 출력이 닫히지 않아 사무실도 함께 멈춘다."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], stdin=subprocess.DEVNULL, capture_output=True, **QUIET)
    p.kill()
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        pass
    if os.name != "nt":  # 윈도우에서는 읽는 스레드가 물고 있을 수 있어 닫지 않는다. 닫으려다 여기서 멈춘다
        p.stdout.close(); p.stderr.close()


MARK = "office.json"  # 이 사무실이 만든 직원 폴더라는 표시
CONFIG = """# 사무실이 만든 파일입니다. 직원을 다시 뽑거나 고치면 새로 씁니다.
model:
  provider: {provider}
  default: {model}
agent:
  reasoning_effort: low
platform_toolsets:
  cli: [{toolsets}]
plugins:
  enabled: [office]
  disabled: [google, hermes-mobile-app-connector, qqbot, weixin]
tools:
  tool_search:
    enabled: "off"
memory:
  memory_enabled: false
  user_profile_enabled: false
auxiliary:
  title_generation:
    enabled: false
_config_version: 60
_default_plugins_installed: [google, hermes-mobile-app-connector, qqbot, weixin]
"""



def common(seat: str) -> Path:
    """지침서 뒤에 붙는 글. 접수와 연습용 접수는 같은 글을 읽는다."""
    mine = HERE / "자료" / f"사무실_공통안내_{seat}.md"
    return mine if mine.exists() else HERE / "자료" / "사무실_공통안내.md"


# 직원 폴더에 넣는 것의 지문. 새 판에서 이 가운데 하나라도 바뀌면 이미 출근한 직원도 다시 앉힌다
STAMP = hashlib.sha256(b"".join([CONFIG.encode(), *(p.read_bytes() for p in [*sorted((HERE / "자료").glob("사무실_공통안내*.md")), *sorted((HERE / "plugin" / "office").glob("*.*"))])])).hexdigest()[:16]


class Hermes:
    def __init__(self, home: Path, command: list, env: dict, logs: Path, trial=False):
        self.home, self.db, self.command, self.env, self.logs, self.is_trial = home, home / "kanban.db", command, env, logs, trial
        self.fake = os.environ.get("WORK_OFFICE_TEST_AI", "")  # AI를 부르지 않는 시험(tests/real_hermes.py)에서만 쓰는 가짜 AI의 주소
        self.making, self.sign = threading.Lock(), None
        self.prefix, self.data = "office-", None  # 사무실을 열 때 정해진다
        self.model = "gpt-6-luna"  # 연결을 확인할 때와 도우미가 쓰는 모델. 수강생이 다른 모델로 확인해서 되면 그것으로 바뀐다
        self.link = "checking"  # ChatGPT 연결: checking 확인 중, need 로그인 필요, ok 연결됨, bad 이 계정으로는 안 됨

    @classmethod
    def trial(cls, root: Path):
        """강의 제작용 시험판. 원래 쓰는 Hermes와 섞이지 않게 홈 폴더부터 따로 쓴다."""
        t = root.expanduser().resolve()
        env = {"HOME": str(t / "home"), "HERMES_HOME": str(t / "hermes"), "PATH": f"{t}/home/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
               "SHELL": "/bin/zsh", "LANG": "en_US.UTF-8", "TERM": "dumb", "NO_COLOR": "1", "PYTHONUNBUFFERED": "1",
               "USER": os.environ.get("USER", ""), "TMPDIR": os.environ.get("TMPDIR", "/tmp")}
        return cls(t / "hermes", [str(t / "home/.local/bin/hermes")], env, t / "logs", trial=True)

    @classmethod
    def inside(cls, home: Path, command: list, logs: Path):
        """Hermes가 플러그인으로 이 사무실을 켰을 때. 그 Hermes의 폴더와 실행 명령을 그대로 쓴다."""
        drop = ("HERMES_KANBAN", "HERMES_PROFILE", "HERMES_SESSION")
        env = {k: v for k, v in os.environ.items() if not k.startswith(drop)}
        return cls(home, command, {**env, "HERMES_HOME": str(home), "NO_COLOR": "1", "PYTHONUNBUFFERED": "1", "PYTHONUTF8": "1"}, logs)

    def run(self, *args, timeout=60) -> str:
        r = subprocess.Popen([*self.command, *args], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace", **QUIET)
        try:
            out, err = r.communicate(timeout=timeout)
        except BaseException:
            end(r)
            raise
        if r.returncode:
            raise RuntimeError("\n".join(x.strip()[-700:] for x in (err, out) if x.strip()) or f"종료 코드 {r.returncode}")  # 까닭이 어느 쪽에 적힐지 몰라 둘 다 본다
        return out

    # ── 직원 한 명 = Hermes 프로필 하나 ──
    def profile(self, pid: str) -> Path:
        return self.home / "profiles" / pid

    def ours(self, pid: str, data: Path) -> bool:
        """이 이름의 직원 폴더를 써도 되는가. 수강생이 원래 쓰던 Hermes 직원과 이름이 겹치면 건드리지 않는다."""
        mark = self.profile(pid) / MARK
        return not self.profile(pid).exists() or self.note(pid, data).exists() or (mark.exists() and json.loads(mark.read_text(encoding="utf-8")).get("data") == str(data))

    def note(self, pid: str, data: Path) -> Path:
        """이 직원 폴더를 우리가 만들기 시작했다는 쪽지. 만드는 도중에 끊겨도 다음에 이어서 쓸 수 있다."""
        return Path(data) / f".만드는중_{pid}"

    def config(self, model: str, toolsets=()) -> str:
        who = f"custom\n  base_url: {self.fake}\n  api_key: test" if self.fake else "openai-codex"
        return CONFIG.format(provider=who, model=model, toolsets=", ".join(toolsets))

    def ensure(self, pid: str, what: str, data: Path, model: str) -> None:
        """빈 자리(프로필)를 만들어 둔다. 8초쯤 걸리므로 사무실을 열 때 미리 만든다."""
        with self.making:
            home, note = self.profile(pid), self.note(pid, data)
            if not (home / MARK).exists():
                if not home.exists():
                    note.parent.mkdir(parents=True, exist_ok=True); note.write_text("", encoding="utf-8")
                if not (note.exists() and (home / "SOUL.md").exists()):  # 앞에서 만들다 끊긴 폴더가 있으면 그대로 쓴다
                    try:
                        self.run("profile", "create", pid, "--no-alias", "--no-skills", "--description", what, timeout=180)
                    except (RuntimeError, subprocess.TimeoutExpired) as exc:
                        if not (note.exists() and (home / "SOUL.md").exists()):  # 컴퓨터가 느리면 폴더를 다 만들고도 답이 늦게 온다
                            if isinstance(exc, subprocess.TimeoutExpired):
                                raise RuntimeError("직원 자리를 만드는 데 3분이 넘게 걸려 멈췄습니다. 다른 프로그램을 닫고 다시 눌러 주세요.") from exc
                            raise
                (home / "config.yaml").write_text(self.config(model), encoding="utf-8")
                (home / MARK).write_text(json.dumps({"data": str(data)}, ensure_ascii=False), encoding="utf-8")
                note.unlink(missing_ok=True)

    def seat(self, pid: str, office_root: Path, seat: str, model: str, toolsets: list, guide: str) -> None:
        """업무 지침서(SOUL.md), 모델과 도구(config.yaml), 도구 코드(plugins/office)를 직원 폴더에 넣는다."""
        home = self.profile(pid)
        dst = home / "plugins" / "office"
        shutil.rmtree(dst, ignore_errors=True)
        shutil.copytree(HERE / "plugin" / "office", dst, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
        (home / "SOUL.md").write_text(guide.strip() + "\n" + common(seat).read_text(encoding="utf-8"), encoding="utf-8")
        (home / "config.yaml").write_text(self.config(model, toolsets), encoding="utf-8")
        (dst / MARK).write_text(json.dumps({"root": str(office_root), "seat": seat, "stamp": STAMP}, ensure_ascii=False), encoding="utf-8")

    def seated(self, pid: str) -> bool:
        """직원 폴더에 지금 판의 도구가 다 들어 있는가. Hermes에서 직원을 지웠거나 프로그램이 새 판이 됐으면 다시 앉혀야 한다."""
        mark = self.profile(pid) / "plugins" / "office" / MARK
        return mark.exists() and json.loads(mark.read_text(encoding="utf-8")).get("stamp") == STAMP

    def ask(self, pid: str, text: str, tries: int = 1) -> str:
        """직원에게 한마디를 듣는다. -t로 도구를 정하면 켜 둔 게이트웨이가 새 직원의 도구 이름을 몰라 실패한다."""
        end = time.time() + 75
        while True:
            try:
                out = self.run("-p", pid, "chat", "-Q", "-q", text, timeout=90)
                break
            except subprocess.TimeoutExpired:  # 느린 컴퓨터에서 Hermes가 켜지다 멈추는 일이 드물게 있다
                tries -= 1
                if tries < 1:
                    raise
            except RuntimeError as exc:  # 켜진 Hermes가 방금 만든 직원 폴더를 아직 모른다. 30초 안에 알아본다
                if "Gateway" not in f"{exc}" or time.time() > end:
                    raise
                time.sleep(3)
        return " ".join(x.strip() for x in out.splitlines() if x.strip() and not x.startswith("session_id:"))

    def think(self, text: str) -> str:
        """도구 없는 도우미에게 긴 글을 주고 답을 받는다. 시험 메일을 짓거나 지침서를 고칠 때 쓴다."""
        pid, model = self.prefix + "helper", self.model
        self.ensure(pid, "지침서 도우미", self.data, model)
        (self.profile(pid) / "SOUL.md").write_text("당신은 작은 회사의 업무 지침서와 시험 문제를 다루는 도우미입니다. 시킨 모양대로만 답합니다.\n", encoding="utf-8")
        (self.profile(pid) / "config.yaml").write_text(self.config(model), encoding="utf-8")
        with tempfile.NamedTemporaryFile("w", suffix=".txt", encoding="utf-8", delete=False) as f:
            f.write(text)
        try:
            out = self.run("-p", pid, "chat", "-Q", "--query-file", f.name, timeout=240)
        finally:
            Path(f.name).unlink(missing_ok=True)
        return "\n".join(x for x in out.splitlines() if not x.startswith("session_id:")).strip()

    # ── 일감 ──
    def add(self, title: str, body: str, pid: str) -> str:
        """일감을 한 장 만들고 번호를 돌려준다."""
        out = self.run("kanban", "create", title, "--assignee", pid, "--created-by", "사무실", "--body", body, "--max-runtime", "5m", "--json")
        return json.loads(out[out.index("{"):])["id"]

    def next(self) -> None:
        """기다리는 일감을 지금 찾게 한다. Hermes는 기본 설정에서 1분마다 한 번만 찾는다."""
        subprocess.Popen([*self.command, "kanban", "dispatch"], env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **QUIET)

    def finish(self, job: str, why: str) -> None:
        self.run("kanban", "complete", job, "--result", why)

    def stop(self, job: str) -> None:
        """일감을 거둔다. 그 일을 하던 직원이 있으면 Hermes가 멈춘다."""
        self.run("kanban", "archive", job)

    def look(self, job: str) -> tuple:
        """일감이 지금 어떤 상태인지와 마지막으로 남긴 말. 껐다 켠 뒤 화면을 맞출 때 쓴다."""
        if not job or not self.db.exists():
            return "", ""
        con = sqlite3.connect(self.db, timeout=2)
        try:
            row = con.execute("SELECT status FROM tasks WHERE id=?", (job,)).fetchone()
            last = con.execute("SELECT payload FROM task_events WHERE task_id=? AND kind IN ('completed','blocked') ORDER BY id DESC LIMIT 1", (job,)).fetchone()
        finally:
            con.close()
        said = json.loads(last[0] or "{}") if last else {}
        return (row[0] if row else ""), said.get("summary") or said.get("reason") or ""

    # ── ChatGPT 연결. 로그인 정보는 읽지 않고 Hermes에게 묻는다 ──
    def logged_in(self) -> bool:
        return bool(self.fake) or "openai-codex: logged in" in self.run("auth", "status", "openai-codex")

    def connect(self, pid: str, talk: bool = True) -> None:
        """로그인돼 있는지 보고, AI에게 한마디를 시켜 이 계정으로 일할 수 있는지까지 확인한다. talk가 거짓이면 로그인만 보고 AI를 부르지 않는다."""
        self.link, end = "checking", time.time() + 75
        while True:
            try:
                if not self.logged_in():
                    self.link = "need"
                    return
                if not talk:
                    self.link = "ok"
                    return
                if self.model != "gpt-6-luna":  # 직원 폴더의 설정은 건드리지 않고 도우미 자리로 물어본다
                    pid = self.prefix + "helper"
                    self.ensure(pid, "지침서 도우미", self.data, self.model)
                    (self.profile(pid) / "config.yaml").write_text(self.config(self.model), encoding="utf-8")
                if not self.ask(pid, "연결을 확인합니다. '네'라고만 답해 주세요."):
                    raise RuntimeError("AI의 답이 비어 있음")
                self.link = "ok"
                return
            except Exception as exc:
                if "Gateway" in f"{exc}" and time.time() < end:  # 켜진 Hermes가 방금 만든 직원 폴더를 아직 모른다. 30초 안에 알아본다
                    time.sleep(3)
                    continue
                self.link = "bad"
                (self.logs / "연결확인.log").write_text(f"{exc}", encoding="utf-8")
                return

    def login(self, start=False, change=False) -> dict:
        if change and self.is_trial:
            raise RuntimeError("강의 제작용 사무실에서는 계정을 바꾸지 않습니다.")
        if start or change:
            self.stop_login()  # 창을 닫았거나 못 봤으면 처음부터 다시
            with socket.socket() as s:  # 이 통로를 다른 프로그램이 쓰고 있으면 Hermes가 코드 방식으로 바꾸는데, 화면에는 그 코드가 보이지 않는다
                if s.connect_ex(("127.0.0.1", 1455)) == 0:
                    raise RuntimeError("다른 프로그램이 ChatGPT 로그인을 기다리고 있습니다. 그 로그인을 마치거나 창을 닫고 다시 눌러 주세요.")
            if change:
                self.run("auth", "logout", "openai-codex")
            self.link = "need"
            with open(self.logs / "login.log", "wb") as log:
                self.sign = subprocess.Popen([*self.command, "auth", "add", "openai-codex", "--browser"], env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, **QUIET)
        return {"state": self.link, "model": self.model, "open": bool(self.sign and self.sign.poll() is None)}

    def stop_login(self) -> None:
        if self.sign and self.sign.poll() is None:
            self.sign.terminate()
            self.sign.wait(10)

    # ── 켜고 끄기 ──
    def gateway(self) -> None:
        log = open(self.logs / "gateway.log", "ab")
        subprocess.Popen([*self.command, "gateway", "run"], env=self.env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)

    def close(self) -> int:
        """이 사무실이 띄운 게이트웨이와 일꾼만 끈다. 이름이 비슷한 다른 Hermes를 건드리지 않게 폴더 경로로 고른다."""
        mine, jobs = f"{self.home}/tools/", ("kanban_worker_client", "agent.managed_worker", "gateway run")
        for n in range(40):
            ps = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True).stdout
            pids = [int(x.split(None, 1)[0]) for x in ps.splitlines() if mine in x and any(j in x for j in jobs)]
            if not pids:
                return n
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL if n > 24 else signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    pass
            time.sleep(0.5)
        return -1
