"""영상 뽑기. 이 컴퓨터의 엣지나 크롬을 화면 없이 띄워 장면을 한 장씩 찍고, FFmpeg로 묶는다. 더 설치하는 파이썬 묶음은 없다.

브라우저와는 DevTools 통로(웹소켓)로 말한다. 사용자가 쓰는 브라우저 창과 섞이지 않게 임시 폴더로 따로 띄우고, 끝나면 그 브라우저만 닫는다.
"""
from __future__ import annotations

import array
import base64
import json
import math
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.parse
import wave
from pathlib import Path

from .common import QUIET, WEB, tool

FPS, TABS, W, H = 30, 3, 1920, 1080


def browser() -> str:
    pick = os.environ.get("WORK_OFFICE_BROWSER")
    if os.name == "nt":
        roots = [Path(os.environ[k]) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA") if os.environ.get(k)]
        spots = [r / t for t in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe") for r in roots]
    elif sys.platform == "darwin":
        spots = [Path(f"/Applications/{n}.app/Contents/MacOS/{n}") for n in ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser")]
    else:
        spots = [Path(p) for n in ("microsoft-edge", "google-chrome", "chromium") if (p := shutil.which(n))]
    hit = pick or next((str(p) for p in spots if p.exists()), "")
    if not hit:
        raise RuntimeError("영상을 뽑으려면 엣지나 크롬이 있어야 합니다. 둘 중 하나를 설치한 뒤 다시 눌러 주세요.")
    return hit


def ffmpeg(*args, timeout=600) -> str:
    exe = tool("ffmpeg")
    if not exe:
        raise RuntimeError("FFmpeg가 없습니다. 실습 페이지의 'FFmpeg 설치'를 마치고 다시 눌러 주세요.")
    r = subprocess.run([exe, "-hide_banner", "-nostdin", *map(str, args)], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, **QUIET)
    if r.returncode:
        raise RuntimeError("소리나 영상 파일을 다루지 못했습니다. " + r.stderr.strip()[-300:])
    return r.stderr


class Socket:
    """웹소켓으로 글을 주고받는 데 꼭 필요한 것만. 상대는 이 컴퓨터 안의 브라우저뿐이다."""

    def __init__(self, url: str):
        u = urllib.parse.urlsplit(url)
        self.s, self.buf = socket.create_connection((u.hostname, u.port), timeout=60), b""
        key = base64.b64encode(os.urandom(16)).decode()
        self.s.sendall(f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n".encode())
        while b"\r\n\r\n" not in self.buf:
            self._more()
        head, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise RuntimeError("브라우저와 이어지지 않았습니다.")

    def _more(self):
        b = self.s.recv(1 << 20)
        if not b:
            raise RuntimeError("브라우저가 도중에 닫혔습니다. 다시 눌러 주세요.")
        self.buf += b

    def _take(self, n: int) -> bytes:
        parts, have = [self.buf], len(self.buf)
        while have < n:
            b = self.s.recv(1 << 20)
            if not b:
                raise RuntimeError("브라우저가 도중에 닫혔습니다. 다시 눌러 주세요.")
            parts.append(b)
            have += len(b)
        whole = b"".join(parts)
        self.buf = whole[n:]
        return whole[:n]

    def _frame(self, op: int, b: bytes) -> None:
        n, mask = len(b), os.urandom(4)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0xFE]) + struct.pack(">H", n) if n < 65536 else bytes([0xFF]) + struct.pack(">Q", n))
        k = (mask * (n // 4 + 1))[:n]
        self.s.sendall(head + mask + (int.from_bytes(b, "big") ^ int.from_bytes(k, "big")).to_bytes(n, "big"))

    def send(self, text: str) -> None:
        self._frame(1, text.encode())

    def recv(self) -> str:
        out = b""
        while True:
            a, b = self._take(2)
            n = b & 127
            n = struct.unpack(">H", self._take(2))[0] if n == 126 else struct.unpack(">Q", self._take(8))[0] if n == 127 else n
            data, op = self._take(n), a & 15
            if op == 9:
                self._frame(10, data)
            elif op == 8:
                raise RuntimeError("브라우저가 도중에 닫혔습니다. 다시 눌러 주세요.")
            elif op in (0, 1, 2):
                out += data
                if a & 0x80:
                    return out.decode()


class Camera:
    """with Camera(대본) as cam: cam.shot(초) → JPEG. 쓰고 나면 띄운 브라우저를 반드시 닫는다."""

    def __init__(self, script: dict, tabs: int = 1):
        self.script, self.n, self.id, self.kept = script, tabs, 0, {}

    def __enter__(self):
        self.dir = tempfile.mkdtemp(prefix="work-office-film-")
        mac = {} if os.name == "nt" else {"start_new_session": True}
        self.p = subprocess.Popen([browser(), "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.dir}", "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--force-device-scale-factor=1",
                                   "--disable-extensions", "--disable-sync", "--mute-audio", "--use-mock-keychain", "about:blank"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **mac, **QUIET)
        try:
            port, end = Path(self.dir) / "DevToolsActivePort", time.time() + 30
            while True:
                try:
                    where = port.read_text(encoding="utf-8").split("\n")
                    if len(where) > 1 and where[1].strip():
                        break
                except OSError:
                    pass
                if time.time() > end or self.p.poll() is not None and not port.exists() and time.time() > end - 20:
                    raise RuntimeError("화면을 찍을 브라우저가 열리지 않았습니다. 엣지를 한 번 열었다 닫은 뒤 다시 눌러 주세요.")
                time.sleep(0.1)
            self.ws = Socket(f"ws://127.0.0.1:{where[0].strip()}{where[1].strip()}")
            self.tabs = [self._tab() for _ in range(self.n)]
            return self
        except BaseException:
            self.__exit__()
            raise

    def _tab(self) -> str:
        t = self.call("Target.createTarget", {"url": "about:blank"})["targetId"]
        s = self.call("Target.attachToTarget", {"targetId": t, "flatten": True})["sessionId"]
        self.call("Emulation.setDeviceMetricsOverride", {"width": W, "height": H, "deviceScaleFactor": 1, "mobile": False}, s)
        self.call("Page.navigate", {"url": (WEB / "scene.html").as_uri()}, s)
        for _ in range(200):
            try:
                if self.js('typeof setup=="function"&&document.readyState=="complete"', s):
                    break
            except RuntimeError:
                pass
            time.sleep(0.05)
        self.js(f"setup({json.dumps(self.script, ensure_ascii=False)});document.fonts.ready.then(()=>1)", s)
        return s

    def post(self, method: str, params: dict, session: str = "") -> int:
        self.id += 1
        self.ws.send(json.dumps({"id": self.id, "method": method, "params": params, **({"sessionId": session} if session else {})}))
        return self.id

    def wait(self, n: int) -> dict:
        while n not in self.kept:
            m = json.loads(self.ws.recv())
            if "id" in m:
                self.kept[m["id"]] = m
        m = self.kept.pop(n)
        if "error" in m:
            raise RuntimeError(m["error"].get("message", "브라우저 오류"))
        return m["result"]

    def call(self, method: str, params: dict | None = None, session: str = "") -> dict:
        return self.wait(self.post(method, params or {}, session))

    def js(self, code: str, session: str = ""):
        r = self.call("Runtime.evaluate", {"expression": code, "returnByValue": True, "awaitPromise": True}, session or self.tabs[0])
        if "exceptionDetails" in r:
            raise RuntimeError("장면을 그리지 못했습니다. " + str(r["exceptionDetails"].get("exception", {}).get("description", ""))[:200])
        return r["result"].get("value")

    def shots(self, times: list) -> list:
        """탭마다 한 장씩 나눠 찍는다. 그리기와 찍기를 이어 보내 기다리는 시간을 줄인다."""
        go = [(self.post("Runtime.evaluate", {"expression": f"draw({t:.4f})"}, s), self.post("Page.captureScreenshot", {"format": "jpeg", "quality": 92, "optimizeForSpeed": True}, s)) for t, s in zip(times, self.tabs)]
        out = []
        for a, b in go:
            if "exceptionDetails" in self.wait(a):
                raise RuntimeError("장면을 그리지 못했습니다.")
            out.append(base64.b64decode(self.wait(b)["data"]))
        return out

    def __exit__(self, *_):
        try:
            self.post("Browser.close", {})
            self.p.wait(5)
        except Exception:
            pass
        if self.p.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.p.pid)], capture_output=True, **QUIET)
            else:
                import signal
                try:
                    os.killpg(self.p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                pass
        try:
            self.ws.s.close()
        except Exception:
            pass
        for _ in range(10):
            shutil.rmtree(self.dir, ignore_errors=True)
            if not Path(self.dir).exists():
                break
            time.sleep(0.2)


def measure(script: dict) -> list:
    with Camera(script) as c:
        return [b for x in script["장면"] for b in c.js(f"measure({x['끝'] - 0.3})")]


def stills(script: dict, folder: Path) -> list:
    """장면마다 끝나기 바로 전의 한 장."""
    folder.mkdir(parents=True, exist_ok=True)
    out = []
    with Camera(script) as c:
        for i, x in enumerate(script["장면"], 1):
            p = folder / f"{i}.jpg"
            p.write_bytes(c.shots([x["끝"] - 0.3])[0])
            out.append(p)
    return out


def captions_of(mp4: Path, script: dict, out: Path) -> Path:
    """다 만든 영상에서 장면마다 한 장씩 뽑아 자막만 크게 잘라 붙인다."""
    with tempfile.TemporaryDirectory() as d:
        for i, x in enumerate(script["장면"], 1):
            ffmpeg("-y", "-v", "error", "-ss", f"{x['끝'] - 0.3:.3f}", "-i", mp4, "-frames:v", "1", "-q:v", "2", Path(d) / f"{i}.jpg")
        return tile([Path(d) / f"{i}.jpg" for i in range(1, len(script["장면"]) + 1)], out)


def tile(pics: list, out: Path) -> Path:
    ins = [a for p in pics for a in ("-i", p)]
    cut = "".join(f"[{i}:v]crop={W}:150:0:{H - 180},scale=1440:-2[a{i}];" for i in range(len(pics)))
    stack = "".join(f"[a{i}]" for i in range(len(pics))) + (f"vstack=inputs={len(pics)}" if len(pics) > 1 else "null")
    ffmpeg("-y", "-v", "error", *ins, "-filter_complex", cut + stack, "-frames:v", "1", "-q:v", "2", "-update", "1", out)
    return out


def render(script: dict, sound: Path | None, out: Path, say=lambda p: None) -> dict:
    """영상 한 편을 뽑는다. 소리가 없으면 조용한 소리를 넣는다(유튜브가 소리 없는 파일을 이상하게 다루지 않게)."""
    exe = tool("ffmpeg")
    if not exe:
        raise RuntimeError("FFmpeg가 없습니다. 실습 페이지의 'FFmpeg 설치'를 마치고 다시 눌러 주세요.")
    total = script["장면"][-1]["끝"]
    n, t0, part = round(total * FPS), time.time(), out.with_name("." + out.name)
    snd = ["-i", str(sound)] if sound else ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono"]
    log = tempfile.TemporaryFile()
    ff = subprocess.Popen([exe, "-y", "-hide_banner", "-v", "error", "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(FPS), "-i", "-", *snd, "-map", "0:v", "-map", "1:a", "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p",
                           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-t", f"{total:.3f}", "-movflags", "+faststart", "-f", "mp4", str(part)],
                          stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log, **QUIET)
    try:
        with Camera(script, TABS) as cam:
            for i in range(0, n, TABS):
                for pic in cam.shots([j / FPS for j in range(i, min(i + TABS, n))]):
                    ff.stdin.write(pic)
                if i % (FPS * 1) < TABS:
                    say(i / n)  # 멈추기를 누르면 여기서 멈춘다
        ff.stdin.close()
        if ff.wait(120):
            raise OSError
    except OSError:
        log.seek(0)
        raise RuntimeError("영상으로 묶지 못했습니다. " + log.read().decode("utf-8", "replace")[-300:])
    finally:
        if ff.poll() is None:
            ff.kill()
            ff.wait()
        try:
            ff.stdin.close()
        except OSError:
            pass
        log.close()
        if ff.returncode:
            part.unlink(missing_ok=True)
    os.replace(part, out)
    return {"초": round(total, 1), "만든 초": round(time.time() - t0, 1), "크기": out.stat().st_size}


# ── 소리 ──
def seconds(p: Path) -> float:
    exe = tool("ffmpeg")
    if not exe:
        raise RuntimeError("FFmpeg가 없습니다. 실습 페이지의 'FFmpeg 설치'를 마치고 다시 눌러 주세요.")
    r = subprocess.run([exe, "-hide_banner", "-nostdin", "-i", str(p), "-f", "null", "-"], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, **QUIET).stderr
    m = re.findall(r"time=(\d+):(\d+):([\d.]+)", r)
    if not m:
        raise ValueError("소리 파일을 읽지 못했습니다. mp3, m4a, wav 파일을 골라 주세요.")
    return int(m[-1][0]) * 3600 + int(m[-1][1]) * 60 + float(m[-1][2])


def align(p: Path, says: list, speed: float, lead: float = 0.3, tail: float = 1.0) -> tuple:
    """쉬는 곳을 찾아 문장마다 시작 시각을 정한다. 쉬는 곳이 모자라면 글자 수로 나누고 그렇게 했다고 알린다."""
    n, size = len(says), [max(1, len(re.sub(r"[^\w]", "", s))) for s in says]
    total = seconds(p)
    said = ffmpeg("-i", p, "-af", "silencedetect=n=-38dB:d=0.1", "-f", "null", "-")
    rest = [(float(e) - float(d), float(e)) for e, d in re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", said)]
    end = rest.pop()[0] if rest and total - rest[-1][1] < 0.05 else total
    begin = rest.pop(0)[1] if rest and rest[0][0] < 0.05 else 0.0
    if end - begin < 1:
        raise ValueError("목소리가 들리지 않습니다. 소리 크기를 확인하고 다시 넣어 주세요.")
    talk = end - begin - sum(b - a for a, b in rest)
    one = talk / sum(size)
    voiced = lambda a, b: b - a - sum(max(0, min(b, y) - max(a, x)) for x, y in rest)
    sure = len(rest) >= n - 1
    if sure and n > 1:  # 글자 수에 맞는 길이로 나뉘면서, 쉼이 긴 곳을 고른다
        best = {(0, -1): (0.0, None)}
        for i in range(1, n):
            for j, (a, b) in enumerate(rest):
                c = [(best[i - 1, k][0] + (voiced(rest[k][1] if k >= 0 else begin, a) - size[i - 1] * one) ** 2 - 0.6 * min(b - a, 0.8), k) for k in range(-1, j) if (i - 1, k) in best]
                if c:
                    best[i, j] = min(c)
        j, cut = min((best[n - 1, j][0] + (voiced(b, end) - size[-1] * one) ** 2, j) for j, (a, b) in enumerate(rest) if (n - 1, j) in best)[1], []
        for i in range(n - 1, 0, -1):
            cut.append(j)
            j = best[i, j][1]
        starts = [begin] + [rest[j][1] for j in reversed(cut)]
        sure = all(0.55 < voiced(starts[i], starts[i + 1] if i < n - 1 else end) / (size[i] * one) < 1.6 for i in range(n))
    else:
        starts, at = [], begin
        for s in size:
            starts.append(at)
            at += (end - begin) * s / sum(size)
    L = [round(max(0, lead + s / speed - (0.05 if i else 0)), 3) for i, s in enumerate(starts)]
    L[0] = 0.0
    return [(a, L[i + 1] if i < n - 1 else round(lead + end / speed + tail, 3)) for i, a in enumerate(L)], sure


def guess(says: list) -> list:
    """목소리가 없을 때는 1초에 6.2글자로 어림한다."""
    out, t = [], 0.0
    for i, s in enumerate(says):
        d = max(2.2, len(re.sub(r"[\s,.?!]", "", s)) / 6.2 + 0.55) + (1.0 if i == len(says) - 1 else 0)
        out.append((round(t, 3), round(t + d, 3)))
        t += d
    return out


def mix(voice: Path, speed: float, total: float, out: Path, music: bool, lead: float = 0.3) -> Path:
    """목소리를 고른 속도로 바꾸고 크기를 맞춘다. 배경 소리는 말보다 훨씬 작게 깐다."""
    v = f"[0:a]atempo={speed},loudnorm=I=-15:TP=-1.5,adelay={int(lead * 1000)}:all=1,apad=pad_dur=3[v]"
    if music:
        back = out.with_name("배경소리.wav")
        tune(total, back)
        ffmpeg("-y", "-v", "error", "-i", voice, "-i", back, "-filter_complex", v + ";[1:a]volume=0.10[m];[v][m]amix=2:duration=first:normalize=0,alimiter=limit=0.9:level=0", "-t", f"{total:.3f}", "-ar", "48000", "-ac", "1", out)
    else:
        ffmpeg("-y", "-v", "error", "-i", voice, "-filter_complex", v.replace("[v]", ""), "-t", f"{total:.3f}", "-ar", "48000", "-ac", "1", out)
    return out


def tune(total: float, out: Path, rate: int = 16000) -> None:
    """네 화음을 돌리는 잔잔한 소리를 프로그램이 직접 만든다. 남의 곡이 아니다."""
    n, buf, beat, r, k = int(total * rate), array.array("d", bytes(8 * int(total * rate))), 60 / 84, random.Random(3), 0
    chords = [(220, 261.63, 329.63, 392), (174.61, 220, 261.63, 329.63), (261.63, 329.63, 392, 493.88), (196, 246.94, 293.66, 440)]

    def note(at, hz, dur, amp, fade):
        s, w, m = int(at * rate), 2 * math.pi * hz / rate, int(dur * rate)
        for j in range(min(m, n - s)):
            buf[s + j] += amp * min(1, j / 300, (m - j) / 400) * math.exp(-j / rate * fade) * (math.sin(w * j) + 0.25 * math.sin(2 * w * j))
    while k * beat < total:
        c = chords[k // 4 % 4]
        if k % 4 == 0:
            note(k * beat, c[0] / 2, beat * 4, 0.5, 0.5)
        for h in (0, 0.5):
            note((k + h) * beat, c[r.randrange(4)] * 2, 0.7, 0.22, 4)
        k += 1
    top, edge = max(map(abs, buf), default=1) or 1, rate * 1.2
    write(out, (v / top * min(1, i / edge, (n - i) / edge) for i, v in enumerate(buf)), rate)


def write(out: Path, wave_, rate: int) -> None:
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(array.array("h", (int(max(-1, min(1, v)) * 30000) for v in wave_)).tobytes())


def beeps(says: list, out: Path, rate: int = 16000) -> None:
    """마이크가 없을 때 쓰는 연습 소리. 문장 길이만큼 낮은 소리가 나고 문장 사이에 쉰다."""
    data = array.array("d")
    for k, s in enumerate(says):
        m = int(rate * len(re.sub(r"[^\w]", "", s)) / 6.2)
        hz = (262, 294, 330, 349, 392)[k % 5]
        data.extend(0.35 * min(1, i / 800, (m - i) / 800) * (0.75 + 0.25 * math.sin(2 * math.pi * 5 * i / rate)) * math.sin(2 * math.pi * hz * i / rate) for i in range(m))
        data.extend([0.0] * int(rate * 0.5))
    write(out, data, rate)
