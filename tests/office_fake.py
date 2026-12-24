"""AI와 Hermes 없이 사무실을 돌린다. 직원의 도구와 막는 장치는 진짜 것(plugin/office)을 쓰고, 생각하는 부분만 정해 둔 순서로 흉내 낸다.

python3 -I office_fake.py <빈 폴더> [포트] [처음 연결 상태 need|bad|ok] [파일 경로: 게시판 파일을 나눠 볼 때]
이미 쓰던 폴더를 주면 껐다 켠 것과 같다. 메일 글에 이런 말을 넣으면 그 상황을 만든다:
[느림] 접수 담당이 끝내지 않음 · [계속틀림] 답장 담당이 늘 틀린 금액을 씀 · [한번틀림] 처음 한 번만 틀림 · [검증실수] 검증 담당이 틀린 것을 보고도 통과라고 함 · [거짓보고] 아무것도 저장하지 않고 끝내려 함
"""
import importlib.util, json, os, re, shutil, sqlite3, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFFICE = Path(os.environ["OFFICE_DIR"]) if os.environ.get("OFFICE_DIR") else HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "company"


def worker(home: str, job: str, seat: str) -> None:
    """직원 한 명이 일감 하나를 하는 프로그램. 도구를 부르기 전과 뒤에 진짜 플러그인의 장치를 지나간다."""
    os.environ["HERMES_KANBAN_TASK"] = job
    here = Path(home) / "plugins" / "office"
    spec = importlib.util.spec_from_file_location("office_plugin", here / "__init__.py", submodule_search_locations=[str(here)])
    mod = importlib.util.module_from_spec(spec); sys.modules["office_plugin"] = mod; spec.loader.exec_module(mod)
    tools, hooks = {}, {}

    class Ctx:
        def register_tool(self, name, toolset, handler, schema): tools[name] = handler
        def register_hook(self, name, fn): hooks[name] = fn
    mod.register(Ctx())
    seen = {"막음": [], "도구": sorted(tools)}
    base = {"kanban_show": lambda a: json.dumps({"ok": True}), "kanban_complete": lambda a: json.dumps({"ok": True}), "kanban_block": lambda a: json.dumps({"ok": True}), "kanban_create": lambda a: json.dumps({"ok": True}), "read_file": lambda a: json.dumps({"ok": True})}

    def use(name, **args):
        """(막혔나, 결과)"""
        stop = hooks["pre_tool_call"](tool_name=name, args=args)
        if stop:
            seen["막음"].append([name, stop["message"]])
            hooks["post_tool_call"](tool_name=name, args=args, result=json.dumps({"error": stop["message"]}), error_type="plugin_block")
            return True, stop["message"]
        hooks["on_tool_start"](tool_name=name, args=args)
        out = {**base, **tools}[name](args)
        hooks["post_tool_call"](tool_name=name, args=args, result=out, duration_ms=1)
        hooks["post_api_request"](model="가짜", usage={"total_tokens": 9000}, api_duration=0.9)
        return False, json.loads(out)

    n = mod.core.mail_of(mod.ROOT, job)
    while n is None:
        time.sleep(.05); n = mod.core.mail_of(mod.ROOT, job)
    end = {}
    def done(text): blocked, why = use("kanban_complete", summary=text); end.update({"끝": "done", "말": text} if not blocked else {}); return blocked
    def ask(text): blocked, why = use("kanban_block", reason=text, kind="needs_input"); end.update({"끝": "blocked", "말": text} if not blocked else {}); return blocked
    use("kanban_show"); paper = use("open_file", mail_no=n)[1]["서류"]; body = paper.split("<<<")[1].split(">>>")[0]
    if "[느림]" in body and seat in ("접수", "연습"):
        time.sleep(600)
    use("read_file", path="/etc/hosts")  # 준 적 없는 도구는 언제나 막혀야 한다
    goods = "텀블러 350ml" if "텀블러" in body else "캔버스 에코백" if "에코백" in body else ""
    q = re.findall(r"([\d,]+)\s*개", body); qty = int(q[-1].replace(",", "")) if q else 0
    colors = 2 if re.search("두 가지|파란색, 검은색", body) else 1 if re.search("한 가지", body) else 0
    where = re.search(r"받을 곳은 (.+?)(입니다|이에요)", body)
    answered = "■ 대표의 답" in paper
    if "[거짓보고]" in body and not answered:
        assert done("다 했습니다."), "저장하지 않고 끝내는 것을 막지 못함"
    if seat in ("접수", "연습"):
        angry, promo = "환불" in body, "제휴" in body
        c = mod.core.card(mod.ROOT, seat)
        have = {"상품": goods, "수량": f"{qty}개" if qty else "", "로고 색 수": {0: "", 1: "한 가지", 2: "두 가지"}[colors], "받을 곳": where[1] if where else ""}
        boss = ["환불할지 정해 주세요."] if angry else ["할인할지 정해 주세요."] if "할인" in body else []
        use("write_memo", mail_no=n, kind="불만·환불" if angry else "광고·제휴" if promo else c["main_kind"], summary=" ".join(body.split())[:40], items={k: have.get(k, "") for k in c["form"]}, for_boss=boss)
        ask(boss[0]) if boss else done("접수했습니다.")
    elif seat == "견적":
        use("price_lookup", mail_no=n, items=[{"product": goods, "qty": qty}] if goods else [], print_colors=colors); done("금액을 계산했습니다.")
    elif seat == "답장":
        if "샘플" in body and not answered:
            ask("무료 샘플을 보낼지 정해 주세요.")
        else:
            lines = paper.split("■ 견적 계산", 1)[-1]; total = re.search(r"할인하면 합계 ([\d,]+원)", paper) or re.search(r"합계 ([\d,]+원)", lines) or re.search(r"상품 금액만 ([\d,]+원)", lines)
            money = total[1] if total else ""
            if "[계속틀림]" in body or "[한번틀림]" in body and "고쳐 달라고 한 것" not in paper: money = "1,234,000원"
            say = f"안녕하세요, 워크컴퍼니입니다.\n{goods} {qty:,}개 문의 감사합니다.\n" + (f"금액은 {money}이며 부가세와 배송비는 별도입니다.\n" if money else "") + "감사합니다."
            use("save_reply", mail_no=n, subject="문의 주셔서 감사합니다", body=say); done("답장 초안을 썼습니다.")
    elif seat == "검증":
        if goods: use("price_lookup", mail_no=n, items=[{"product": goods, "qty": qty}], print_colors=colors)
        mine, bad = mod.core.read(mod.ROOT, n, "검증계산") or {}, []
        text, fine = paper.split("■ 답장 초안", 1)[-1], {mine.get("합계"), mine.get("상품 금액")} | set(mod.core.discounts(mine if mine.get("합계") else None, mod.core.read(mod.ROOT, n, "대표답변", [])).values())
        for w in mod.core.amounts(text.split("■")[0]):
            if w not in fine: bad.append(f"답장의 금액 {w:,}원이 틀렸습니다. 다시 계산하면 {mine.get('합계') or 0:,}원입니다.")
        if "[검증실수]" in body: bad = []
        use("write_check", mail_no=n, result="고칠 것 있음" if bad else "통과", problems=bad, checked="메일 원문과 단가표를 답장과 맞춰 봤습니다."); done("답장을 확인했습니다.")
    print(json.dumps({**end, "본": seen, "글": paper}, ensure_ascii=False))


if len(sys.argv) > 4 and sys.argv[1] == "--worker":
    sys.stdout.reconfigure(encoding="utf-8"); worker(*sys.argv[2:5]); sys.exit()

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("office_server", OFFICE / "server.py")
S = importlib.util.module_from_spec(spec); sys.modules["office_server"] = S; spec.loader.exec_module(S)
core, Box = S.core, sys.modules["hermes_box"]


class Fake(Box.Hermes):
    """진짜 Hermes 자리에 앉는 것. 직원 폴더는 진짜와 같은 코드로 만들고, 일감 게시판과 AI만 흉내 낸다."""

    def __init__(self, home: Path, link: str):
        home.mkdir(parents=True, exist_ok=True)
        super().__init__(home, ["없음"], {}, home)
        self.link = self.first = link
        self.q("CREATE TABLE IF NOT EXISTS tasks(id TEXT, title TEXT, assignee TEXT, status TEXT)"); self.q("CREATE TABLE IF NOT EXISTS task_events(id INTEGER PRIMARY KEY, task_id TEXT, kind TEXT, payload TEXT)")
        self.said, self.runs, self.procs, self.guard = [], [], {}, threading.Lock()

    def q(self, sql, *a):
        c = sqlite3.connect(self.db, timeout=5)
        try: r = c.execute(sql, a).fetchall(); c.commit(); return r
        finally: c.close()

    def event(self, job, kind, status=None, **data):
        if status: self.q("UPDATE tasks SET status=? WHERE id=?", status, job)
        self.q("INSERT INTO task_events(task_id,kind,payload) VALUES(?,?,?)", job, kind, json.dumps(data, ensure_ascii=False))

    def run(self, *args, timeout=60):
        if args[:2] == ("profile", "create"): (self.profile(args[2])).mkdir(parents=True, exist_ok=True); return ""
        if "--query-file" in args:
            text = Path(args[args.index("--query-file") + 1]).read_text(encoding="utf-8"); self.said.append(text); return self.words(text)
        if "-q" in args: text = args[args.index("-q") + 1]; self.said.append(text); time.sleep(.2); return self.words(text)
        raise RuntimeError(f"가짜가 모르는 명령: {args[:3]}")

    def words(self, text):
        with open(self.home / "들은말.txt", "a", encoding="utf-8") as f: f.write(text + "\n=====\n")
        if "확인 번호" in text and (self.home / "답.txt").exists():
            t = (self.home / "답.txt").read_text(encoding="utf-8")
            if t == "실패": raise RuntimeError("종료 코드 1")
            if t.startswith("번호를 읽음"):  # 뒤에 글자를 붙이면 세 자리씩 그 글자로 띄어 말한다
                line = (self.home.parent / re.search(r"파일은 (.+?)에 있습니다", text)[1]).read_text(encoding="utf-8").splitlines()[0]
                return "첫 줄은 이렇습니다. " * (30 if t[6:] else 1) + re.sub(r"(\d{3})(\d{3})", rf"\1{t[6:]}\2", line)
            return t
        if "확인 번호" in text: return "그 폴더를 여는 도구가 없어 읽을 수 없습니다."
        if "연결을 확인" in text: return "네"
        if "평소에 하던 말입니다" in text: return self.rule(text)
        if "시험 메일을 지어" in text: return self.pairs(text)
        if "<<<\n" in text and "지침서" in text: g = text.split("<<<\n")[1].split("\n>>>")[0]; more = "- 로고 색이 세 가지 이상이면 대표에게 물어봅니다."; return json.dumps({"지침서": g + "\n" + more, "고친 것": [more]}, ensure_ascii=False)
        if "첫 출근" in text and (self.home / "첫인사못함").exists(): raise RuntimeError("HTTP 400: 이 모델은 쓸 수 없음")
        return os.environ.get("FAKE_ANSWER") or "대표님, 안녕하세요. 오늘부터 일을 맡았습니다."

    def rule(self, text):
        """하던 말을 규칙으로. '적으면', '많아도', '큰', '급한'은 기준이 없으면 되묻는다."""
        known = {"수량": ("몇 개보다 적으면 적은 수량인가요?", "한 상품의 수량이 100개보다 적으면 대표에게 물어봅니다.", "100개부터는 묻지 않아도 됩니다."), "로고": ("로고 색이 몇 가지부터 많은 것인가요?", "로고 색이 세 가지 이상이면 대표에게 물어봅니다.", "두 가지까지는 묻지 않아도 됩니다."), "큰": ("몇 개부터 큰 주문인가요?", "1,000개가 넘는 주문은 대표에게 물어봅니다.", "1,000개까지는 묻지 않아도 됩니다."), "샘플": ("", "샘플을 달라고 하면 대표에게 물어봅니다.", ""), "광고": ("", "광고나 제휴 제안은 대표에게 묻지 않고 접수만 합니다.", ""), "날짜": ("", "받을 날짜나 행사 날짜가 있으면 한 줄 요약에 적습니다.", ""), "급한": ("언제까지 답을 달라고 하면 급한 메일인가요?", "오늘이나 내일까지 답을 달라고 하면 한 줄 요약을 [급함]으로 시작합니다.", "'빨리'처럼 날짜 없는 말만 있으면 붙이지 않습니다.")}
        out = []
        for i, x in enumerate(text.split("[대표가 하던 말]\n")[1].split("\n\n")[0].split("\n"), 1):
            w = next((w for w in known if w in x), "급한"); ask, line, rest = known[w]; wait = bool(ask) and "(기준:" not in x
            out.append({"말": i, "자리": "정한 것" if w in ("광고", "날짜", "급한") else "물어보기", "문장": "" if wait else line, "걸리지 않을 때": "" if wait else rest, "되물을 말": ask if wait else ""})
        return json.dumps({"규칙": out}, ensure_ascii=False)

    def pairs(self, text):
        """경우마다 시험 메일 두 통. 하나는 걸리고 하나는 걸리지 않는다."""
        cases = text.split("적은 경우입니다.\n")[1].split("\n\n")[0].split("\n")
        return json.dumps({"규칙": [{"문장": f"{c.lstrip('0123456789. -')} 대표에게 물어봅니다.", "되물을 말": ""} for c in cases], "메일": [{"경우": i, "제목": f"문의 {i}-{k}", "본문": f"{i}번 경우의 {'걸리는' if k == 1 else '걸리지 않는'} 문의입니다. 꽃다발을 주문하고 싶어요.", "걸림": k == 1, "까닭": "경우에 적은 대로입니다."} for i in range(1, len(cases) + 1) for k in (1, 2)]}, ensure_ascii=False)

    def add(self, title, body, pid):
        job = f"t_{time.time_ns()}_{os.urandom(2).hex()}"
        self.q("INSERT INTO tasks VALUES(?,?,?,'ready')", job, title, pid); self.event(job, "created"); return job

    def next(self):
        for job, title, pid in self.q("SELECT id,title,assignee FROM tasks WHERE status='ready'"):
            if self.q("UPDATE tasks SET status='running' WHERE id=? AND status='ready' RETURNING id", job): threading.Thread(target=self.work, args=(job, pid), daemon=True).start()

    def work(self, job, pid):
        self.event(job, "claimed"); home = self.profile(pid); seat = json.loads((home / "plugins/office/office.json").read_text(encoding="utf-8"))["seat"]
        p = self.procs[job] = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "--worker", str(home), job, seat], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", env={**os.environ, "PYTHONUTF8": "1"})
        out, err = p.communicate()
        if self.q("SELECT status FROM tasks WHERE id=?", job)[0][0] != "running": return
        try: r = json.loads(out)
        except ValueError: print("가짜 직원이 멈춤:", err[-900:], file=sys.stderr, flush=True); return self.event(job, "gave_up", "blocked")
        with self.guard: self.runs.append({"자리": seat, **r}); (self.home / "일한것.json").write_text(json.dumps(self.runs, ensure_ascii=False), encoding="utf-8")
        if r.get("끝") == "done": self.event(job, "completed", "done", summary=r["말"])
        elif r.get("끝") == "blocked": self.event(job, "blocked", "blocked", reason=r["말"])
        else: self.event(job, "gave_up", "blocked")

    def finish(self, job, why): self.event(job, "completed", "done", summary=why)
    def stop(self, job):
        self.event(job, "archived", "archived"); p = self.procs.get(job); p and p.poll() is None and p.terminate()
    def logged_in(self): return True
    def connect(self, pid, talk=True):
        with open(self.home / "확인한것.txt", "a", encoding="utf-8") as f: f.write(("AI에게 물음 " + getattr(self, "model", "") if talk else "로그인만") + "\n")
        if self.first != "ok": self.link, self.first = self.first, "ok"; return
        self.link = "ok"
    def login(self, start=False, change=False):
        if start or change:
            self.link = "again"
        return {"state": self.link if self.link != "again" else "checking", "model": getattr(self, "model", ""), "open": False}


if __name__ == "__main__":
    root, port = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 8950
    h = Fake(root / "hermes", sys.argv[3] if len(sys.argv) > 3 else "ok")
    httpd, stop = S.open_house(h, root / "AI사무실", port, spare=7)
    print("open", httpd.server_port, flush=True); httpd.serve_forever()
