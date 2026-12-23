"""AI와 브라우저 없이 사무실 프로그램을 시험한다. 맥, 윈도우, 리눅스에서 똑같이 돈다: python tests/smoke.py

가짜 직원(fake_office.py)이 일하고, 이 파일은 화면이 보내는 것과 같은 요청을 보낸다.
"""
import json, multiprocessing, os, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.stdout.reconfigure(encoding="utf-8")
bad = []


def ok(what, v, more=""):
    print("  됨" if v else "✗ 안 됨", what, "" if v else more, flush=True)
    v or bad.append(what)


def write_many(root, who):
    import importlib.util
    office = HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "office"
    spec = importlib.util.spec_from_file_location("core", office / "plugin/office/core.py"); core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
    for i in range(60):
        core.log(Path(root), "시험", who=who, i=i, text="한글" * 200)


class House:
    def __init__(self, home, port, link="ok"):
        self.p = subprocess.Popen([sys.executable, "-I", "-B", str(HERE / "fake_office.py"), str(home), str(port), link], stdout=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        self.port = int(self.p.stdout.readline().split()[1])
        threading.Thread(target=self.p.stdout.read, daemon=True).start()

    def get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{urllib.parse.quote(path, safe='/?=&')}", timeout=20) as r:
            b = r.read()
            return b if "json" not in r.headers["Content-Type"] else json.loads(b)

    def post(self, path, **d):
        q = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(d).encode(), {"X-Office": "1"})
        try:
            with urllib.request.urlopen(q, timeout=20) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    def last(self, n, *types):
        return next((e for e in reversed(self.get("/record")) if e.get("n") == n and e["type"] in types), {})

    def until(self, f, sec=15):
        end = time.time() + sec
        while time.time() < end:
            if f():
                return True
            time.sleep(0.1)
        return False

    def ends(self, n, how, sec=15):
        return self.until(lambda: self.last(n, "done", "hold", "boss").get("type") == how, sec)

    def close(self):
        self.p.kill(); self.p.wait(10)


def as_plugin(root):
    """Hermes가 플러그인을 켜고, 끄고, 다시 켜는 것처럼 부른다. 한글과 빈칸이 든 폴더에 복사해 놓고 한다."""
    import importlib.util, shutil, types, webbrowser
    office = HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "office"
    spot = root / ".hermes" / "plugins" / "work-office"
    shutil.copytree(office, spot, ignore=shutil.ignore_patterns(".git", "__pycache__", "tests"))
    cli, launch, opened, closers = types.ModuleType("hermes_cli"), types.ModuleType("hermes_cli.chat_launch"), [], []
    launch.hermes_command = lambda: [sys.executable, "-c", "raise SystemExit('가짜 Hermes')"]
    sys.modules.update({"hermes_cli": cli, "hermes_cli.chat_launch": launch}); webbrowser.open = opened.append
    os.environ.update(WORK_OFFICE_FOLDER=str(root / "AI사무실"), WORK_OFFICE_PORT="8980"); argv, sys.argv = sys.argv, ["hermes", "gateway", "run"]
    ctx = types.SimpleNamespace(on_unload=closers.append)

    def up():
        try: return urllib.request.urlopen("http://127.0.0.1:8980/login", timeout=2).status == 200
        except OSError: return False

    def wait(want):
        end = time.time() + 15
        while time.time() < end and up() != want: time.sleep(0.2)
        return up() == want

    def load(i):
        spec = importlib.util.spec_from_file_location(f"work_office_{i}", spot / "__init__.py", submodule_search_locations=[str(spot)])
        m = importlib.util.module_from_spec(spec); sys.modules[spec.name] = m; spec.loader.exec_module(m); m.register(ctx)
    load(1); ok("플러그인을 켜면 사무실이 열림", wait(True)); ok("처음 깐 날 브라우저에 한 번 띄움", opened == ["http://127.0.0.1:8980"], opened)
    closers.pop()(); ok("플러그인을 끄면 닫힘", wait(False))
    load(2); ok("다시 켜면 같은 통로에 다시 열림", wait(True)); ok("두 번째부터는 저절로 띄우지 않음", len(opened) == 1, opened)
    closers.pop()(); wait(False); sys.argv = argv


def main():
    as_plugin(Path(tempfile.mkdtemp(prefix="플러그인 시험 ")))
    home = Path(tempfile.mkdtemp(prefix="사무실 시험 "))  # 한글과 빈칸이 든 폴더
    guide = "당신은 워크컴퍼니의 접수 담당입니다. 메일을 읽고 접수 메모를 씁니다."
    hire = dict(seat="접수", name="콩이", owner="김대표", guide=guide, model="gpt-6-luna", form=["상품", "수량"], tools=["read", "memo"], main_kind="견적 문의")
    a = House(home, 8970)
    try:
        ok("사무실이 열림", a.port == 8970 and b"<title>" in a.get("/")); ok("글꼴이 프로그램 안에 있음", a.get("/font")[:4] == b"wOF2")
        ok("연습 메일 네 통이 와 있음", [e["n"] for e in a.get("/record") if e["type"] == "mail"] == [1, 2, 3, 4])
        ok("ChatGPT 연결을 확인", a.until(lambda: a.get("/login")["state"] == "ok"))
        a.post("/hire", **hire); ready = lambda: any(e["type"] == "ready" for e in a.get("/record")); ok("직원을 뽑으면 준비를 마침", a.until(ready))
        ok("지침서가 직원 폴더에 들어감", a.get("/files?seat=접수")["soul"].startswith(guide))
        for n in (1, 2, 3, 4): a.post("/assign", n=n, seat="접수")
        ok("네 통을 차례로 끝냄", all(a.ends(n, "hold" if n == 3 else "done") for n in (1, 2, 3, 4)))
        ok("대표가 답하면 일이 닫힘", "error" not in a.post("/boss", n=3, card=a.last(3, "hold")["card"], text="다시 만들어 드릴게요") and a.last(3, "boss"))
        n = a.post("/again", n=1, seat="접수")["n"]; ok("같은 메일을 다시 맡김", n == 5 and a.ends(5, "done"))
        n = a.post("/mail", subject="느린 메일", body="[느림] 천천히 읽는 메일")["n"]; a.post("/assign", n=n, seat="접수"); a.until(lambda: a.last(n, "open"))
        ok("읽는 중에 멈춤", "error" not in a.post("/stop", n=n) and a.last(n, "stopped"))
        b = House(Path(tempfile.mkdtemp()), 8970); ok("통로를 다른 프로그램이 쓰면 다음 번호로 엶", b.port == 8971, b.port); b.close()
        a.close(); a = House(home, 8970); ok("껐다 켜도 직원과 메모가 그대로", a.get("/files?seat=접수")["card"]["name"] == "콩이" and a.last(5, "done"))
        a.until(lambda: a.get("/login")["state"] == "ok"); r = a.post("/swap"); ok("처음부터 다시", r.get("ok") is True and [e["type"] for e in a.get("/record")] == ["mail"] * 4, r)
        old = a.get("/old"); ok("지난 사무실이 목록에 있음", len(old) == 1 and old[0]["who"] == "콩이" and old[0]["mails"] == 6, old)
        r = a.post("/swap", name=old[0]["name"]); ok("되돌리면 직원과 메모가 돌아옴", r.get("ok") is True and a.until(lambda: a.last(5, "done") and a.get("/record")[-1]["type"] == "ready") and a.get("/files?seat=접수")["soul"].startswith(guide), r)
        ok("되돌린 뒤에도 일함", a.post("/again", n=2, seat="접수").get("n") == 7 and a.ends(7, "done"))
        q = urllib.request.Request(f"http://127.0.0.1:{a.port}/swap", b"{}")
        try: urllib.request.urlopen(q); ok("다른 사이트의 요청을 막음", False)
        except urllib.error.HTTPError as e: ok("다른 사이트의 요청을 막음", e.code == 403)
    finally:
        a.close()
    logs = Path(tempfile.mkdtemp()); ps = [multiprocessing.Process(target=write_many, args=(str(logs), i)) for i in range(5)]
    [p.start() for p in ps]; [p.join(60) for p in ps]
    lines = (logs / "기록" / "도구기록.jsonl").read_text(encoding="utf-8").splitlines()
    ok("다섯이 함께 적어도 줄이 섞이지 않음", len(lines) == 300 and all(json.loads(x)["text"] for x in lines), len(lines))
    print(f"안 된 것 {len(bad)}건" if bad else "모두 됨")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
