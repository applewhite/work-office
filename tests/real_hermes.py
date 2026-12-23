"""진짜 Hermes에 사무실을 깔고 수업 순서대로 돌려 본다. AI 대신 fake_ai.py가 답하므로 로그인과 비용이 없다.

python real_hermes.py <hermes 명령> [플러그인: 주인/저장소 또는 폴더] [--here]
Hermes의 자료는 새 임시 폴더에 따로 두고, 원래 쓰던 Hermes는 건드리지 않는다.
--here는 GitHub의 빈 컴퓨터에서만 쓴다. 수강생 컴퓨터처럼 원래 Hermes 폴더에서 돌리고, 쓰던 흔적이 있으면 시작하지 않는다.
"""
import json, os, shutil, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE, PORT = Path(__file__).resolve().parent, 8960
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
bad, begin = [], time.time()


def ok(what, v, more=""):
    print(f"[{time.time() - begin:5.1f}초]", "됨" if v else "✗ 안 됨", what, more if more != "" else "", flush=True)
    v or bad.append(what)
    return v


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{urllib.parse.quote(path, safe='/?=&')}", timeout=20) as r:
        b = r.read()
        return json.loads(b) if "json" in r.headers["Content-Type"] else b


def post(path, **d):
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", json.dumps(d).encode(), {"X-Office": "1"}), timeout=60) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())


def until(f, sec):
    end = time.time() + sec
    while time.time() < end:
        try:
            if v := f():
                return v
        except OSError:
            pass
        time.sleep(0.3)
    return None


last = lambda n, *t: next((e for e in reversed(get("/record")) if e.get("n") == n and (not t or e["type"] in t)), {})


def main():
    here, args = "--here" in sys.argv, [a for a in sys.argv[1:] if a != "--here"]
    hermes, plugin = shutil.which(args[0]) or args[0], args[1] if len(args) > 1 else "applewhite/work-office"
    box = Path(tempfile.mkdtemp(prefix="hermes 시험 ")); home = box / ".hermes"
    if here:
        home = Path(os.environ["LOCALAPPDATA"], "hermes") if os.name == "nt" else Path.home() / ".hermes"
        if (home / "auth.json").exists() or any((home / "profiles").glob("*")):
            sys.exit("쓰던 Hermes가 있는 컴퓨터입니다. --here를 빼고 다시 돌리세요.")
    home.mkdir(exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERMES_")} | ({} if here else {"HERMES_HOME": str(home)}) | {
        "WORK_OFFICE_TEST_AI": "http://127.0.0.1:8990/v1", "WORK_OFFICE_FOLDER": str(box / "AI사무실"), "WORK_OFFICE_PORT": str(PORT),
        "WORK_OFFICE_QUIET": "1", "PYTHONUTF8": "1", "NO_COLOR": "1"}
    run = lambda *a, t=240: subprocess.run([hermes, *a], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=t)
    ai = subprocess.Popen([sys.executable, "-B", str(HERE / "fake_ai.py"), "8990"], stdout=open(box / "ai.log", "wb"), stderr=subprocess.STDOUT)
    gate = None

    def start():
        return subprocess.Popen([hermes, "gateway", "run"], env=env, stdin=subprocess.DEVNULL, stdout=open(box / "gateway.log", "ab"), stderr=subprocess.STDOUT)

    def close(p):
        run("gateway", "stop", t=60); p.poll() is None and p.terminate()
        try: p.wait(20)
        except subprocess.TimeoutExpired: p.kill()
        until(lambda: not alive(), 20)

    def alive():
        try: return bool(get("/login"))
        except OSError: return False
    try:
        v = run("--version"); line = (v.stdout.strip().splitlines() or [""])[0]
        if not ok("Hermes 판", v.returncode == 0 and line, line or f"종료 코드 {v.returncode}\n{(v.stdout + v.stderr)[-3000:]}"):
            return
        if Path(plugin).exists():
            shutil.copytree(plugin, home / "plugins" / "work-office", ignore=shutil.ignore_patterns(".git", "__pycache__")); r = run("plugins", "enable", "work-office")
        else:
            r = run("plugins", "install", plugin, "--enable")
        if not ok("플러그인 설치", r.returncode == 0 and (home / "plugins/work-office/server.py").exists(), (r.stdout + r.stderr).strip()[-300:] if r.returncode else ""):
            return
        gate = start()
        if not ok("Hermes를 켜면 사무실이 열림", until(alive, 90)):
            return
        ok("가짜 AI와 이어짐", until(lambda: get("/login")["state"] == "ok", 120), get("/login")["state"])
        setup = get("/setup"); guide = setup["guide"]
        r = post("/hire", seat="접수", name="콩이", owner="김대표", guide=guide, model=setup["models"][0]["id"], form=["상품", "수량", "로고 색 수", "받을 곳"], tools=["read", "memo"], main_kind="견적 문의")
        ok("직원을 뽑음", "error" not in r, r.get("error", ""))
        hello = until(lambda: next((e for e in get("/record") if e["type"] in ("hello", "ready") and e.get("text")), None) or any(e["type"] == "ready" for e in get("/record")), 90)
        ok("출근해서 준비를 마침", hello, hello.get("text", "") if isinstance(hello, dict) else "")
        ok("지침서가 SOUL.md에 들어감", get("/files?seat=접수")["soul"].startswith(guide.strip()[:40]))
        for n, how in ((1, "done"), (2, "done"), (3, "hold"), (4, "done")):
            t = time.time(); r = post("/assign", n=n, seat="접수"); until(lambda: last(n, "done", "hold", "trouble"), 120); e = last(n, "done", "hold", "trouble")
            ok(f"메일 {n}번", e.get("type") == how, f"{time.time() - t:.1f}초 {e.get('type')} {r.get('error', '')}")
        ok("대표가 답하면 닫힘", "error" not in post("/boss", n=3, card=last(3, "hold").get("card", ""), text="다시 만들어 드릴게요") and until(lambda: last(3, "boss"), 30))
        post("/hire", seat="접수", name="콩이", owner="김대표", guide=guide.replace("[하지 않는 일]", "4. 1,000개가 넘는 주문은 대표가 직접 챙깁니다. 접수 메모를 쓰고 대표에게 물어봅니다.\n\n[하지 않는 일]"), model=setup["models"][0]["id"], form=["상품", "수량", "로고 색 수", "받을 곳"], tools=["read", "memo"], main_kind="견적 문의")
        ok("고친 지침서가 SOUL.md에 들어감", until(lambda: "1,000개가 넘는" in get("/files?seat=접수")["soul"], 60))
        r = post("/again", n=1, seat="접수"); ok("같은 메일 다시 맡기기", r.get("n") and until(lambda: last(r["n"], "done"), 120), r.get("error", ""))
        r = post("/again", n=2, seat="접수"); until(lambda: last(r["n"], "start", "open"), 60); s = post("/stop", n=r["n"]); ok("일하는 중에 멈춤", "error" not in s and until(lambda: last(r["n"], "stopped"), 30), s.get("error", ""))
        close(gate); ok("Hermes를 끄면 사무실도 닫힘", not alive()); gate = start()
        ok("다시 켜도 직원과 메모가 그대로", until(alive, 90) and get("/files?seat=접수")["card"]["name"] == "콩이" and last(4, "done"))
        until(lambda: get("/login")["state"] == "ok", 120); r = post("/again", n=4, seat="접수"); ok("다시 켠 뒤에도 일함", r.get("n") and until(lambda: last(r["n"], "done"), 120), r.get("error", ""))
    except Exception as exc:
        ok("시험이 끝까지 돌아감", False, f"{type(exc).__name__}: {exc}")
    finally:
        if gate: close(gate)
        time.sleep(4); run("gateway", "stop", t=60)  # 막 끝난 직원이 게이트웨이를 다시 깨우는 일이 있어 한 번 더 끈다
        ai.terminate()
        for f in ("gateway.log", "ai.log"):
            if bad and (box / f).exists(): print(f"--- {f}\n" + (box / f).read_text(encoding="utf-8", errors="replace")[-3500:])
        if bad:
            for f in [box / "AI사무실/열지못함.log", box / "AI사무실/연결확인.log", *home.glob("logs/errors.log"), *home.glob("profiles/*/logs/errors.log")]:
                if f.exists(): print(f"--- {f.name} ({f.parent.parent.name})\n" + f.read_text(encoding="utf-8", errors="replace")[-3000:])
        print(f"안 된 것 {len(bad)}건: {bad}" if bad else f"모두 됨 ({time.time() - begin:.0f}초)")


if __name__ == "__main__":
    main(); sys.exit(1 if bad else 0)
