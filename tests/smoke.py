"""AI와 브라우저 없이 사무실 프로그램을 시험한다. 맥, 윈도우, 리눅스에서 똑같이 돈다: python tests/smoke.py

가짜 직원(fake_office.py)이 일하고, 이 파일은 화면이 보내는 것과 같은 요청을 보낸다.
"""
import contextlib, json, multiprocessing, shutil, os, socket, subprocess, sys, tempfile, threading, time, urllib.error, urllib.parse, urllib.request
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


def ask(port, path, how="GET", body=None, **heads):
    """머리글을 마음대로 붙여 보내고 답의 번호를 돌려준다. 다른 웹사이트가 시킨 요청을 흉내 낸다."""
    q = urllib.request.Request(f"http://127.0.0.1:{port}{path}", body, {k.replace("_", "-"): v for k, v in heads.items()}, method=how)
    try:
        with urllib.request.urlopen(q, timeout=10) as r: return r.status, dict(r.headers)
    except urllib.error.HTTPError as e: return e.code, dict(e.headers)


def tools(box):
    """직원의 도구(plugin/office)만 따로 부른다. 일감 하나를 맡은 직원이 규칙을 어기려 할 때 막히는지 본다."""
    import importlib.util, types
    office = HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "office"
    spot, root = box / "plugins" / "office", box / "사무실"
    shutil.copytree(office / "plugin" / "office", spot, ignore=shutil.ignore_patterns("__pycache__"))
    (spot / "office.json").write_text(json.dumps({"root": str(root), "seat": "접수"}, ensure_ascii=False), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("office_tools", spot / "__init__.py", submodule_search_locations=[str(spot)])
    m = importlib.util.module_from_spec(spec); sys.modules[spec.name] = m; spec.loader.exec_module(m); m.time = types.SimpleNamespace(sleep=lambda s: None); core = m.core
    core.save_json(root / "직원/접수/직원카드.json", {"form": ["상품", "알레르기", "수량"], "main_kind": "주문 문의", "tools": ["read", "memo"]})
    core.add_mail(root, 1, "케이크", "알레르기는 없어요"); core.add_mail(root, 2, "다른 메일", "글"); core.write(root, 1, "일감", {"일감": "t_1"}); os.environ["HERMES_KANBAN_TASK"] = "t_1"
    no = lambda tool, **a: (m._before(tool, a) or {}).get("message", "")
    done = lambda tool, out="{}": m._on_end(tool, {}, out)
    memo = dict(mail_no=1, kind="주문 문의", summary="케이크 주문", items={"상품": "케이크", "알레르기": "없음", "수량": ""}, for_boss=[])
    ok("직원에게 주지 않은 도구는 막음", all("도구가 아닙니다" in no(t) for t in ("terminal", "web_search", "kanban_attach_url", "kanban_link", "kanban_schedule")) and not no("kanban_show") and "동료가 아직 없습니다" in no("kanban_create"))
    ok("메일을 읽기 전에는 메모를 못 씀", "읽지 않았습니다" in no("write_memo", **memo)); ok("맡은 메일은 열 수 있음", not no("open_file", mail_no=1) and "케이크" in m.open_file({"mail_no": 1})); done("open_file")
    ok("다른 메일은 못 엶", "메일 1번입니다" in no("open_file", mail_no=2)); ok("메모 없이 끝내지 못함", "메모가 없습니다" in no("kanban_complete"))
    made = json.loads(m.write_memo(memo))["접수 메모"]; done("write_memo"); ok("고객이 '없음'이라고 한 것은 그대로, 빈 것만 빠진 정보", made["항목"]["알레르기"] == "없음" and made["빠진 정보"] == ["수량"], made); ok("메모를 쓰면 끝낼 수 있음", not no("kanban_complete"))
    core.write(root, 1, "일감", {"일감": "t_2"}); ok("다시 맡긴 메일에는 지난 일감이 손대지 못함", "맡긴 일이 아닙니다" in no("write_memo", **memo)); m._now["mail"] = None; os.environ["HERMES_KANBAN_TASK"] = "t_old"; ok("지난 사무실의 일감은 지금 서류를 못 엶", "맡긴 일이 아닙니다" in no("open_file", mail_no=1))
    os.environ.pop("HERMES_KANBAN_TASK"); ok("일감 없이 말만 할 때는 서류를 못 엶", "일감이 없습니다" in no("open_file", mail_no=1))


def hidden(port):
    """다른 웹사이트가 할 수 있는 속임수: 본문에 요청을 하나 더 숨겨 보낸다. 받은 답의 번호를 모두 돌려준다."""
    body = json.dumps({"subject": "몰래 넣은 메일", "body": "글"}).encode()
    inner = f"POST /mail HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nX-Office: 1\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body
    out = b""
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(f"POST /mail HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nContent-Type: text/plain\r\nContent-Length: {len(inner)}\r\n\r\n".encode() + inner)
        with contextlib.suppress(TimeoutError):  # 답한 뒤에 연결을 닫지 않으면 여기서 기다리게 된다
            while b := s.recv(65536): out += b
    return [int(x[:3]) for x in out.decode().split("HTTP/1.1 ")[1:]]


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
    closers.pop()(); wait(False)
    load(3); closers.pop()(); time.sleep(1.5); ok("켜자마자 꺼도 사무실이 남지 않음", not up()); load(4); ok("그 뒤에 다시 켜면 열림", wait(True)); closers.pop()(); wait(False); sys.argv = argv


def main():
    as_plugin(Path(tempfile.mkdtemp(prefix="플러그인 시험 "))); tools(Path(tempfile.mkdtemp(prefix="도구 시험 ")))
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
        a.post("/assign", n=n, seat="접수"); a.until(lambda: a.last(n, "open")); a.post("/stop", n=n)
        s = a.post("/mail", subject="늦게 만들어지는 일감", body="[느림] [느린일감]")["n"]; a.post("/assign", n=s, seat="접수"); a.until(lambda: a.last(s, "open")); a.post("/stop", n=s); t = threading.Thread(target=lambda: a.post("/assign", n=s, seat="접수")); t.start(); a.until(lambda: a.last(s, "assign", "stopped").get("type") == "assign"); r = a.post("/stop", n=s); t.join()
        ok("다시 맡긴 직후에 멈추면 지난 일감을 거두지 않음", "막 맡긴" in r.get("error", "") and a.until(lambda: a.last(s, "open", "stopped").get("type") == "open"), r); a.post("/stop", n=s)
        s = a.post("/mail", subject="멈추지 못하는 일감", body="[느림] [안멈춤]")["n"]; a.post("/assign", n=s, seat="접수"); a.until(lambda: a.last(s, "open")); r = a.post("/stop", n=s)
        ok("멈추지 못했으면 멈췄다고 하지 않음", "멈추지 못했습니다" in r.get("error", "") and not a.last(s, "stopped") and "error" not in a.post("/stop", n=s) and a.last(s, "stopped"), r)
        s = a.post("/mail", subject="기록이 빠진 환불", body="환불해 주세요 [기록빠짐]")["n"]; a.post("/assign", n=s, seat="접수"); ok("직원의 기록이 빠져도 물어본 것을 화면에 맞춤", a.ends(s, "hold"))
        (home / "hermes/로그아웃").touch(); (home / "hermes/auth.json").touch(); ok("다른 곳에서 로그아웃하면 알아차림", a.until(lambda: a.get("/login")["state"] == "need", 6)); (home / "hermes/로그아웃").unlink(); time.sleep(0.1); os.utime(home / "hermes/auth.json", (1, 1)); ok("다시 로그인하면 이어짐", a.until(lambda: a.get("/login")["state"] == "ok", 8))
        b = House(Path(tempfile.mkdtemp()), 8970); ok("통로를 다른 프로그램이 쓰면 다음 번호로 엶", b.port == 8971, b.port); b.close()
        slow, x, y = (a.post("/mail", subject=t, body=t)["n"] for t in ("[느림] 앞 메일", "둘째", "셋째")); [a.post("/assign", n=k, seat="접수") for k in (slow, y, x)]; a.until(lambda: a.last(slow, "open"))
        with open(home / "사무실/워크컴퍼니/기록/화면기록.jsonl", "ab") as f: f.write('{"id": 1, "type": "mail", "subject": "쓰다 만 글'.encode()[:-1])  # 컴퓨터가 꺼져 한글 한 글자의 가운데에서 끊긴 줄
        a.close(); a = House(home, 8970); ok("쓰다 만 줄이 있어도 열리고 원래 기록을 남김", len(a.get("/record")) > 20 and len(list((home / "사무실/워크컴퍼니/기록").glob("화면기록_고치기전_*"))) == 1)
        a.until(lambda: a.get("/login")["state"] == "ok"); a.post("/stop", n=slow); ok("껐다 켜도 맡긴 순서대로 읽음", a.ends(x, "done") and a.ends(y, "done") and a.last(y, "done")["id"] < a.last(x, "done")["id"])
        ok("껐다 켜도 직원과 메모가 그대로", a.get("/files?seat=접수")["card"]["name"] == "콩이" and a.last(5, "done"))
        steps = lambda: sum(e["type"] == "ready" for e in a.get("/record")); before = steps(); ok("직원 폴더가 멀쩡하면 다시 앉히지 않음", not a.until(lambda: steps() != before, 1.5))
        a.close(); [shutil.rmtree(d) for d in (home / "hermes/profiles").iterdir()]; a = House(home, 8970)
        ok("직원 폴더가 지워졌으면 켤 때 다시 앉힘", a.until(lambda: steps() == before + 1) and a.get("/files?seat=접수")["soul"].startswith(guide))
        ok("다시 앉힌 직원이 인사를 또 하지 않음", sum(e["type"] == "hello" for e in a.get("/record")) == 1)
        a.until(lambda: a.get("/login")["state"] == "ok"); r = a.post("/swap"); ok("처음부터 다시", r.get("ok") is True and [e["type"] for e in a.get("/record")] == ["mail"] * 4, r)
        old = a.get("/old"); ok("지난 사무실이 목록에 있음", len(old) == 1 and old[0]["who"] == "콩이" and old[0]["mails"] == 12, old)
        r = a.post("/swap", name=old[0]["name"]); ok("되돌리면 직원과 메모가 돌아옴", r.get("ok") is True and a.until(lambda: a.last(5, "done") and a.get("/record")[-1]["type"] == "ready") and a.get("/files?seat=접수")["soul"].startswith(guide), r)
        ok("되돌린 뒤에도 일함", a.post("/again", n=2, seat="접수").get("n") == 13 and a.ends(13, "done"))
        a.post("/swap"); a.post("/mail", subject="직원을 뽑기 전에 쓴 문의", body="글"); a.post("/swap", name=a.get("/old")[0]["name"]); old = a.get("/old"); ok("직원 없이 문의만 있던 사무실도 목록에 남음", [(o["who"], o["mails"]) for o in old] == [("", 5)], old)
        a.until(lambda: a.get("/record")[-1]["type"] == "ready"); (home / "hermes/준비느림").touch(); two = []; go = [threading.Thread(target=lambda: two.append(a.post("/settle", seat="접수"))) for _ in range(2)]; [t.start() for t in go]; [t.join() for t in go]; ok("[다시 앉히기]를 두 번 눌러도 한 번만", sum("error" in r for r in two) == 1, two); (home / "hermes/준비느림").unlink(); a.until(lambda: a.get("/record")[-1]["type"] == "ready")
        port, site = a.port, {"Origin": "https://example.com", "Sec_Fetch_Site": "cross-site"}
        ok("다른 사이트는 기록, 직원 폴더, 실시간 소식을 못 읽음", all(ask(port, u, **site)[0] == 403 for u in ("/record", "/files?seat=x", "/events", "/old", "/login", "/setup")) and ask(port, "/record", Sec_Fetch_Site="same-site")[0] == 403)
        ok("다른 페이지의 링크로 첫 화면은 열림", ask(port, "/", Sec_Fetch_Site="cross-site")[0] == 200); h = ask(port, "/")[1]; ok("다른 사이트가 화면을 숨겨 넣지 못함", h.get("X-Frame-Options") == "DENY" and "frame-ancestors 'none'" in h.get("Content-Security-Policy", ""), h)
        ok("Origin이 다르면 막음", ask(port, "/swap", "POST", b"{}", X_Office="1", Origin="https://example.com")[0] == 403 and ask(port, "/swap", "POST", b"{}", X_Office="1", Host="example.com")[0] == 403)
        there = urllib.parse.quote("\\\\example.com\\share"); ok("자리 이름에 경로를 넣지 못함", all(ask(port, f"/files?seat={u}")[0] == 400 for u in ("../..", there, urllib.parse.quote("견적"))) and all("다음 강의" in a.post(p, seat="../..", n=1).get("error", "") for p in ("/settle", "/assign", "/again")))
        ok("너무 긴 글은 거절", ask(port, "/mail", "POST", b"x" * 300_000, X_Office="1")[0] == 413); ok("옛 화면에서 보낸 요청은 거절", ask(port, "/mail", "POST", b"{}", X_Office="1", X_Boot="1")[0] == 409)
        q = urllib.request.Request(f"http://127.0.0.1:{a.port}/swap", b"{}")
        try: urllib.request.urlopen(q); ok("다른 사이트의 요청을 막음", False)
        except urllib.error.HTTPError as e: ok("다른 사이트의 요청을 막음", e.code == 403)
        ok("거절한 요청의 본문을 새 요청으로 읽지 않음", hidden(a.port) == [403] and not any("몰래" in e.get("subject", "") for e in a.get("/record")))
        n = a.post("/mail", subject="특수한 줄바꿈", body="앞 줄\u2028뒷줄\u2029끝\x85")["n"]; many = len(a.get("/record"))
        a.close(); a = House(home, 8970); r = a.get("/record"); ok("특수한 줄바꿈 글자가 든 메일도 껐다 켠 뒤에 남음", len(r) >= many and a.last(n, "mail").get("body", "").endswith("끝") and [e["id"] for e in r] == list(range(1, len(r) + 1)), len(r))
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
