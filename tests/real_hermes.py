"""진짜 Hermes에 사무실을 깔고 수업 순서대로 돌려 본다. AI 대신 fake_ai.py가 답하므로 로그인과 비용이 없다.

python real_hermes.py <hermes 명령> [플러그인: 주인/저장소 또는 폴더] [--here]
Hermes의 자료와 홈 폴더를 새 임시 폴더에 따로 두고, 원래 쓰던 Hermes와 홈 폴더는 건드리지 않는다. 다 통과하면 임시 폴더를 지운다.
--here는 GitHub의 빈 컴퓨터에서만 쓴다. 수강생 컴퓨터처럼 원래 Hermes 폴더에서 돌리고, 쓰던 흔적이 있으면 시작하지 않는다.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent


def free_port():
    """비어 있는 통로 번호. 번호를 정해 두면 시험 두 개가 함께 돌 때 서로의 사무실에 일을 맡긴다."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


PORT, AI = free_port(), free_port()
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


def forget(box):
    """맥에서 Hermes가 스스로 다시 켜질 때 등록한 작업을 거둔다. 이 시험 폴더의 것만 고른다."""
    if sys.platform != "darwin": return
    do = lambda *a: subprocess.run(["launchctl", *a], capture_output=True, text=True, errors="replace").stdout
    try:
        for name in [x.split("\t")[-1] for x in do("list").splitlines() if "com.nousresearch.hermes.runtime." in x]:
            if box.name.split()[-1] in do("print", f"gui/{os.getuid()}/{name}"): do("bootout", f"gui/{os.getuid()}/{name}")
    except OSError: pass


def main():
    here, args = "--here" in sys.argv, [a for a in sys.argv[1:] if a != "--here"]
    hermes, plugin = shutil.which(args[0]) or args[0], args[1] if len(args) > 1 else "applewhite/work-office"
    box = Path(tempfile.mkdtemp(prefix="hermes 시험 ")); home = box / ".hermes"
    if here:
        home = Path(os.environ["LOCALAPPDATA"], "hermes") if os.name == "nt" else Path.home() / ".hermes"
        if (home / "auth.json").exists() or any((home / "profiles").glob("*")):
            sys.exit("쓰던 Hermes가 있는 컴퓨터입니다. --here를 빼고 다시 돌리세요.")
    home.mkdir(exist_ok=True); (box / "home").mkdir()
    # Hermes는 켜질 때 홈 폴더에 hermes 명령을 만들고, 스스로 다시 켜진 게이트웨이는 홈 폴더에 AI사무실을 만든다. 그래서 홈 폴더도 따로 둔다.
    # 이 홈 폴더 안의 .hermes를 HERMES_HOME으로 쓰면 원래 Hermes와 서비스 이름이 같아져 그쪽을 끄게 되므로, 둘을 나란히 둔다
    env = {k: v for k, v in os.environ.items() if not k.startswith("HERMES_")} | ({} if here else {"HERMES_HOME": str(home), "HOME": str(box / "home"), "USERPROFILE": str(box / "home")}) | {
        "WORK_OFFICE_TEST_AI": f"http://127.0.0.1:{AI}/v1", "WORK_OFFICE_FOLDER": str(box / "AI사무실"), "WORK_OFFICE_PORT": str(PORT),
        "WORK_OFFICE_QUIET": "1", "PYTHONUTF8": "1", "NO_COLOR": "1"}
    run = lambda *a, t=240: subprocess.run([hermes, *a], env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=t)
    ai = subprocess.Popen([sys.executable, "-B", str(HERE / "fake_ai.py"), str(AI)], stdout=open(box / "ai.log", "wb"), stderr=subprocess.STDOUT)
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
        setup = get("/setup"); guide = setup["guides"]["접수"]
        r = post("/hire", seat="접수", name="콩이", owner="김대표", guide=guide, model=setup["models"][0]["id"], form=["상품", "수량", "로고 색 수", "받을 곳"], tools=["read", "memo"], main_kind="견적 문의")
        ok("직원을 뽑음", "error" not in r, r.get("error", ""))
        hello = until(lambda: next((e for e in get("/record") if e["type"] in ("hello", "ready") and e.get("text")), None) or any(e["type"] == "ready" for e in get("/record")), 240)
        ok("출근해서 준비를 마침", hello, hello.get("text", "") if isinstance(hello, dict) else "")
        ok("지침서가 SOUL.md에 들어감", get("/files?seat=접수")["soul"].startswith(guide.strip()[:40]))
        for n, how in ((1, "done"), (2, "done"), (3, "hold"), (4, "done")):
            t = time.time(); r = post("/assign", n=n, seat="접수"); until(lambda: last(n, "done", "hold", "trouble"), 120); e = last(n, "done", "hold", "trouble")
            ok(f"메일 {n}번", e.get("type") == how, f"{time.time() - t:.1f}초 {e.get('type')} {r.get('error', '')}")
        ok("대표가 답하면 닫힘", "error" not in post("/boss", n=3, card=last(3, "hold").get("card", ""), text="다시 만들어 드릴게요") and until(lambda: last(3, "boss"), 30))
        post("/hire", seat="접수", name="콩이", owner="김대표", guide=guide.replace("[하지 않는 일]", "4. 1,000개가 넘는 주문은 대표가 직접 챙깁니다. 접수 메모를 쓰고 대표에게 물어봅니다.\n\n[하지 않는 일]"), model=setup["models"][0]["id"], form=["상품", "수량", "로고 색 수", "받을 곳"], tools=["read", "memo"], main_kind="견적 문의")
        ok("고친 지침서가 SOUL.md에 들어감", until(lambda: "1,000개가 넘는" in get("/files?seat=접수")["soul"], 60))
        r = post("/again", n=1, seat="접수"); ok("같은 메일 다시 맡기기: 120개는 그대로 접수", r.get("n") and until(lambda: last(r["n"], "done"), 120), r.get("error", ""))
        n = post("/mail", subject="머그컵", body="머그컵 1,200개 견적 부탁드려요. 로고는 한 가지 색입니다.")["n"]; post("/assign", n=n, seat="접수"); ok("고친 지침서대로 1,200개는 대표에게 물어봄", until(lambda: last(n, "done", "hold"), 120) and last(n, "done", "hold")["type"] == "hold")
        r = post("/again", n=2, seat="접수"); until(lambda: last(r["n"], "start", "open"), 60); s = post("/stop", n=r["n"]); ok("일하는 중에 멈춤", "error" not in s and until(lambda: last(r["n"], "stopped"), 30), s.get("error", ""))
        for seat, name in (("견적", "셈이"), ("답장", "글이"), ("검증", "꼼이")):
            r = post("/hire", seat=seat, name=name, owner="김대표", guide=setup["guides"][seat], model=setup["models"][0]["id"]); ok(f"{seat} 담당을 뽑음", "error" not in r and until(lambda: any(e["type"] == "ready" and e.get("seat") == seat for e in get("/record")), 240), r.get("error", ""))
        n = post("/mail", subject="에코백", body="에코백 300개 견적 부탁드려요. 로고는 한 가지 색이고 받을 곳은 서울 마포구 양화로 45입니다.")["n"]; t = time.time(); post("/assign", n=n, seat="접수"); until(lambda: last(n, "clear", "hold", "trouble"), 240); e = last(n, "clear", "hold", "trouble")
        ok("네 직원이 이어서 일해 보낼 준비를 마침", e.get("type") == "clear", f"{time.time() - t:.1f}초 {e.get('type')} {e.get('error', '')}"); d = json.dumps([x for x in get("/record") if x.get("n") == n], ensure_ascii=False); ok("합계 1,350,000원", "1,350,000원" in d)
        with urllib.request.urlopen(f"http://127.0.0.1:{AI}/seen", timeout=10) as f: seen = json.loads(f.read())
        odd = [t for t in seen["tools"] if t not in ("open_file", "write_memo", "price_lookup", "save_reply", "write_check") and not t.startswith("kanban_")]; ok("AI가 받은 도구는 메일, 메모, 단가표, 답장, 검증, 일감 다루기뿐", "open_file" in seen["tools"] and not odd, odd or seen["tools"])
        ok("책임자 이름과 대표의 답은 AI에게 가지 않음", "워크컴퍼니" in seen["text"] and "김대표" not in seen["text"] and "다시 만들어 드릴게요" not in seen["text"])
        close(gate); ok("Hermes를 끄면 사무실도 닫힘", not alive())
        mark = next(home.glob("profiles/office-jeopsu/plugins/office/office.json")); mark.write_text(json.dumps({**json.loads(mark.read_text(encoding="utf-8")), "stamp": "옛 판"}, ensure_ascii=False), encoding="utf-8"); (mark.parent / "core.py").write_text("옛 판\n", encoding="utf-8"); gate = start()
        ok("다시 켜도 직원과 메모가 그대로", until(alive, 90) and get("/files?seat=접수")["card"]["name"] == "콩이" and last(4, "done"))
        ok("회사 지도가 열림", b"<" in (get("/company") or b"") and isinstance(get("/c/state"), dict))
        ok("새 판이 나오면 출근한 직원의 도구도 새것으로", until(lambda: "def open_folder" in (mark.parent / "core.py").read_text(encoding="utf-8") and any(e["type"] == "ready" for e in get("/record")[-8:]), 60))
        until(lambda: get("/login")["state"] == "ok", 120); r = post("/again", n=4, seat="접수"); ok("다시 켠 뒤에도 고친 지침서대로 일함", r.get("n") and until(lambda: last(r["n"], "done", "hold"), 120) and last(r["n"], "done", "hold")["type"] == "hold", r.get("error", ""))
    except Exception as exc:
        ok("시험이 끝까지 돌아감", False, f"{type(exc).__name__}: {exc}")
    finally:
        if gate: close(gate)
        for _ in range(6):  # 막 끝난 직원이 게이트웨이를 다시 깨우는 일이 있어, 잠잠해질 때까지 끈다
            time.sleep(4); run("gateway", "stop", t=60)
            try: left = os.name != "nt" and str(box) in subprocess.run(["ps", "-axo", "command="], capture_output=True, text=True, errors="replace").stdout
            except OSError: left = False  # AI가 시험을 돌릴 때는 ps를 못 쓰게 막혀 있기도 하다
            if not left: break
        forget(box)
        ai.terminate()
        for f in ("gateway.log", "ai.log"):
            if bad and (box / f).exists(): print(f"--- {f}\n" + (box / f).read_text(encoding="utf-8", errors="replace")[-3500:])
        if bad:
            for f in [box / "AI사무실/열지못함.log", box / "AI사무실/연결확인.log", *home.glob("logs/errors.log"), *home.glob("profiles/*/logs/errors.log")]:
                if f.exists(): print(f"--- {f.name} ({f.parent.parent.name})\n" + f.read_text(encoding="utf-8", errors="replace")[-3000:])
        for _ in range(0 if bad or here else 5):  # 늦게 끝난 프로그램이 기록을 한 줄 더 남기면 폴더가 다시 생긴다
            shutil.rmtree(box, ignore_errors=True); time.sleep(1)
            if not box.exists(): break
        print(f"안 된 것 {len(bad)}건: {bad}" if bad else f"모두 됨 ({time.time() - begin:.0f}초)")


if __name__ == "__main__":
    main(); sys.exit(1 if bad else 0)
