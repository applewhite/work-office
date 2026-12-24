"""회사 지도만 띄워 보는 서버. 사무실 팀의 서버 없이 http://127.0.0.1:8975/company 를 연다.

python3 map_dev.py            시험용 Hermes의 진짜 AI로
python3 map_dev.py --fake     가짜 직원으로(AI를 부르지 않는다)
--data 폴더, --port 번호를 바꿀 수 있다."""
import argparse
import glob
import importlib.util
import json
import os
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
CO = HERE.parent if (HERE.parent / "server.py").exists() else HERE.parent / "company"
T = Path(os.environ.get("OFFICE_TRIAL") or Path.home() / ("wai_" + "office_trial"))
sys.dont_write_bytecode = True


def bring(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def shell():
    """영상 뽑기 시험에는 사용자의 크롬이 아니라 따로 받아 둔 화면 없는 브라우저를 쓴다."""
    return (sorted(glob.glob(str(Path.home() / "Library/Caches/ms-playwright/chromium_headless_shell-*/chrome-headless-shell-*/chrome-headless-shell"))) or [""])[-1]


def company(data: Path, prefix="cob-", trial=T):
    if shell():
        os.environ.setdefault("WORK_OFFICE_BROWSER", shell())
    base, box = bring("map_base", CO / "base.py"), bring("map_hermes", CO / "hermes_box.py")
    h = box.Hermes.trial(trial)
    h.prefix, h.data = prefix, data
    c = base.Company(data, h)
    return c, base


def serve(c, rooms, port):
    folders = bring("map_folders", CO / "folders.py")

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_):
            pass

        def out(self, code, body, kind="application/json; charset=utf-8"):
            b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in {"Content-Type": kind, "Content-Length": str(len(b)), "Cache-Control": "no-store", "Connection": "close"}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):
            u = urlparse(self.path)
            try:
                if u.path == "/font":
                    return self.out(200, (CO / "web/font/Galmuri11.woff2").read_bytes(), "font/woff2")
                if u.path == "/" or u.path == "/settings":
                    f = CO / "web" / ("office.html" if u.path == "/" else "settings.html")
                    return self.out(200, f.read_bytes() if f.exists() else b"<!doctype html><meta charset=utf-8><a href=/company>company</a>", "text/html; charset=utf-8")
                if u.path == "/look":
                    return self.out(200, folders.look(c.data) if (c.data / "꾸미기.json").exists() else {"look": folders.LOOK})
                r = rooms.get(u.path, {k: v[0] for k, v in parse_qs(u.query).items()})
                self.out(*r)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception:
                traceback.print_exc()
                self.out(500, {"error": "서버 오류"})

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(min(size, 60_000_000))
            if self.headers.get("X-Office") != "1" or size > 60_000_000:
                return self.out(403, {"error": "막음"})
            try:
                self.out(200, rooms.post(urlparse(self.path).path, json.loads(body or b"{}")))
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                if not isinstance(exc, (ValueError, RuntimeError)):
                    traceback.print_exc()
                self.out(400, {"error": f"{exc}"})
    s = ThreadingHTTPServer(("127.0.0.1", port), H)
    s.daemon_threads = True
    return s


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=T / "co_map")
    ap.add_argument("--port", type=int, default=8975)
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--wait", type=float, default=0.4)
    a = ap.parse_args()
    os.environ["WORK_OFFICE_QUIET"] = "1"
    c, _ = company(a.data, "cobf-" if a.fake else "cob-", a.data.with_name(a.data.name + "_hermes") if a.fake else T)
    rooms = bring("map_departments", CO / "departments/__init__.py").open_rooms(c)
    if a.fake:
        from map_fake import Fake
        f = Fake(c, a.wait)

        def seen():
            v = rooms.by["영상"]
            d = v.numbered("대본")[-1]
            says = [x["말"].rstrip(".,") for x in d["장면"]]
            if c.jobs["영상"]["일"] == "틀린 자막으로 시험하기":
                says = v.spoil(says, len(d.get("틀린 자막 시험") or []) + d["번호"])[0]
            return says
        f.captions = seen
    stop = threading.Event()
    threading.Thread(target=c.clock, args=(stop,), daemon=True).start()
    print(f"회사 지도: http://127.0.0.1:{a.port}/company  (자료 {a.data}, {'가짜 직원' if a.fake else '진짜 AI'})", flush=True)
    serve(c, rooms, a.port).serve_forever()
