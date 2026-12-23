"""AI를 부르지 않고 사무실 화면을 시험한다. 가짜 직원이 정해진 대로 일하거나 실패한다.

python3 -I fake_office.py <빈 폴더> [포트] [처음 연결 상태 need|bad|ok]
이미 쓰던 폴더를 주면 껐다 켠 것과 같다. 지침서에 [준비느림]이 있거나 hermes 폴더에 준비느림 파일이 있으면 자리에 앉는 데 3초가 걸린다.
메일 글에 [느림] [멈춤] [포기] [한도] [메모없음] [늦게시작] [계정] [느린일감] [안멈춤] [기록빠짐]이 들어 있으면 그 상황을 만든다.
"""
import importlib.util, json, re, sqlite3, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
OFFICE = HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "office"  # 공개 저장소에서는 tests/ 바로 위가 프로그램 폴더다
spec = importlib.util.spec_from_file_location("office_server", OFFICE / "server.py")
S = importlib.util.module_from_spec(spec); spec.loader.exec_module(S)
core = S.core


class Fake:
    is_trial = False

    def __init__(self, home: Path, link: str):
        self.home, self.db, self.logs, self.link, self.sign, self.first = home, home / "kanban.db", home, link, None, link
        home.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self.db)
        c.executescript("CREATE TABLE IF NOT EXISTS tasks(id TEXT, title TEXT, assignee TEXT, status TEXT); CREATE TABLE IF NOT EXISTS task_events(id INTEGER PRIMARY KEY, task_id TEXT, kind TEXT, payload TEXT)")
        c.commit(); c.close()
        self.tries, self.said, self.lock = {}, [], threading.Lock()

    def q(self, sql, *a):
        with self.lock:
            c = sqlite3.connect(self.db, timeout=5); r = c.execute(sql, a).fetchall(); c.commit(); c.close(); return r

    def event(self, job, kind, status=None, **data):
        if status: self.q("UPDATE tasks SET status=? WHERE id=?", status, job)
        self.q("INSERT INTO task_events(task_id,kind,payload) VALUES(?,?,?)", job, kind, json.dumps(data, ensure_ascii=False))

    def profile(self, pid): return self.home / "profiles" / pid
    def ours(self, pid, data): return not (self.profile(pid) / "남의것").exists()
    def ensure(self, pid, what, data, model): self.profile(pid).mkdir(parents=True, exist_ok=True)

    def seat(self, pid, root, seat, model, toolsets, guide):
        if "[준비느림]" in guide or (self.home / "준비느림").exists(): time.sleep(3)
        (self.profile(pid) / "자리.json").write_text(json.dumps([str(root), seat]), encoding="utf-8")
        (self.profile(pid) / "SOUL.md").write_text(guide.strip() + "\n" + (OFFICE / "자료/사무실_공통안내.md").read_text(encoding="utf-8"), encoding="utf-8")
        (self.profile(pid) / "config.yaml").write_text("model:\n  default: " + model + "\n", encoding="utf-8")

    def seated(self, pid): return (self.profile(pid) / "SOUL.md").exists()

    def ask(self, pid, text):
        self.said.append((pid, text)); time.sleep(.3)
        if "실패" in text and not self.tries.get("인사"):
            self.tries["인사"] = 1; raise RuntimeError("가짜 실패")
        return "대표님, 안녕하세요. 오늘부터 접수를 맡았습니다."

    def where(self, pid): root, seat = json.loads((self.profile(pid) / "자리.json").read_text(encoding="utf-8")); return Path(root), seat
    def text(self, title, pid): root, _ = self.where(pid); return core.read(root, int(re.search(r"\d+", title)[0]), "메일")["본문"]

    def add(self, title, body, pid):
        if "[느린일감]" in self.text(title, pid): time.sleep(2)
        job = f"t_{int(time.time() * 1000) % 10 ** 9}"
        self.q("INSERT INTO tasks VALUES(?,?,?,'ready')", job, title, pid); self.event(job, "created"); return job

    def next(self):
        for job, title, pid in self.q("SELECT id,title,assignee FROM tasks WHERE status='ready'"):
            n = int(re.search(r"\d+", title)[0]); root, seat = self.where(pid); text = core.read(root, n, "메일")["본문"]; k = self.tries[job] = self.tries.get(job, 0) + 1
            if "[늦게시작]" in text and k == 1: continue
            self.q("UPDATE tasks SET status='running' WHERE id=?", job)
            threading.Thread(target=self.work, args=(job, pid, root, seat, n, text, k), daemon=True).start()

    def work(self, job, pid, root, seat, n, text, k):
        alive = lambda: self.q("SELECT status FROM tasks WHERE id=?", job)[0][0] == "running"
        log = lambda kind, **d: core.log(root, kind, seat=seat, card=job, mail=n, **d)
        end = lambda tool, args={}, result={}: log("tool_end", tool=tool, ok=True, ms=1, args=args, stopped=False, result=result)
        self.event(job, "claimed"); time.sleep(.2)
        log("api", sec=1.2, usage={"total_tokens": 9000}); end("kanban_show"); log("tool_start", tool="open_file"); end("open_file"); time.sleep(.2)
        if "[느림]" in text:
            while alive(): time.sleep(.1)
            return
        if "[멈춤]" in text and k == 1: return self.event(job, "crashed", "ready")
        if "[포기]" in text: self.event(job, "crashed", "blocked"); return self.event(job, "gave_up")
        if "[계정]" in text: return self.event(job, "gave_up", "blocked", terminal_provider=True)
        if "[한도]" in text and k == 1:
            self.event(job, "rate_limited", "ready"); time.sleep(2); return self.next()
        if "[메모없음]" in text and not core.read(root, n, "일감", {}).get("또"):
            end("kanban_block", {"reason": "메모 도구가 없어 접수하지 못했습니다."}); return self.event(job, "blocked", "blocked", reason="메모 도구가 없어 접수하지 못했습니다.")
        c = core.card(root, seat); angry = "환불" in text
        memo = core.make_memo(c["form"], c["main_kind"], "불만·환불" if angry else c["main_kind"], text[:30], {c["form"][0]: "있음"}, ["환불할지 정해 주세요."] if angry else [])
        core.write(root, n, "접수메모", memo); end("write_memo", {"kind": memo["종류"]}, {"접수 메모": memo}); time.sleep(.2)
        if not alive(): return
        if angry: "[기록빠짐]" in text or end("kanban_block", {"reason": "환불할지 정해 주세요."}); self.event(job, "blocked", "blocked", reason="환불할지 정해 주세요.")
        else: end("kanban_complete", {"summary": "접수했습니다."}); self.event(job, "completed", "done", summary="접수했습니다.")
        log("api", sec=.9, usage={"total_tokens": 9000})

    def finish(self, job, why): self.event(job, "completed", "done", summary=why)
    def stop(self, job):
        time.sleep(.2); title, pid = self.q("SELECT title,assignee FROM tasks WHERE id=?", job)[0]
        if "[안멈춤]" in self.text(title, pid) and not self.tries.get(("안멈춤", job)): self.tries["안멈춤", job] = 1; raise RuntimeError("가짜로 시간 초과")
        self.event(job, "archived", "archived")
    def look(self, job):
        r = self.q("SELECT status FROM tasks WHERE id=?", job); p = self.q("SELECT payload FROM task_events WHERE task_id=? AND kind IN ('completed','blocked') ORDER BY id DESC LIMIT 1", job)
        d = json.loads(p[0][0]) if p else {}
        return (r[0][0] if r else ""), d.get("summary") or d.get("reason") or ""

    def logged_in(self): return not (self.home / "로그아웃").exists()
    def stop_login(self): pass

    def connect(self, pid):
        if not self.logged_in(): self.link = "need"; return
        if self.first != "ok": self.link, self.first = self.first, "ok"; return
        self.link = "checking"; time.sleep(1.2); self.link = "ok"

    def login(self, start=False, change=False):
        if start or change:
            self.link = "need"
            class Done:  # 0.5초 뒤에 로그인이 끝난 것처럼
                at = time.time() + .5
                poll = lambda s: 0 if time.time() > s.at else None
            self.sign = Done()
        return {"state": self.link, "open": bool(self.sign and self.sign.poll() is None)}


if __name__ == "__main__":
    root, port = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 8950
    httpd, stop = S.open_house(Fake(root / "hermes", sys.argv[3] if len(sys.argv) > 3 else "ok"), root / "사무실", port, spare=7)
    print("open", httpd.server_port, flush=True); httpd.serve_forever()
