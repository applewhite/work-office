"""Hermes가 켜질 때 사무실 화면을 함께 연다. 화면 주소는 http://127.0.0.1:8942 이고 이 컴퓨터 안에서만 열린다."""
from __future__ import annotations

import os
import sys
import threading
import traceback
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent


def register(ctx):
    # 직원이 일할 때와 터미널에서 명령을 쓸 때도 플러그인을 읽는다. 사무실은 게이트웨이에서만 연다.
    if "gateway" not in sys.argv or os.environ.get("HERMES_KANBAN_TASK"):
        return
    from hermes_cli.chat_launch import hermes_command

    from . import server

    data = Path(os.environ.get("WORK_OFFICE_FOLDER") or Path.home() / "AI사무실")
    leave, door, house = threading.Event(), threading.Lock(), {}

    def run():
        try:
            key = server.core.only_one(data / ".열림", leave)  # 게이트웨이를 다시 켤 때는 앞의 것이 닫히기를 기다린다
            if not key:
                return
            first = not (data / "워크컴퍼니").exists()
            h = server.Hermes.inside(HERE.parents[1], hermes_command(), data)
            httpd, stop = server.open_house(h, data, int(os.environ.get("WORK_OFFICE_PORT") or 8942), "office-", spare=7)

            def shut():
                stop.set()
                httpd.server_close()
                h.stop_login()
                key.close()
            with door:  # 여는 도중에 Hermes가 꺼졌으면 여기서 닫는다
                if leave.is_set():
                    return shut()
                house.update(httpd=httpd, shut=shut)
            url = f"http://127.0.0.1:{httpd.server_port}"
            print("AI 사무실:", url, flush=True)
            if first and not os.environ.get("WORK_OFFICE_QUIET"):  # 처음 깐 날 한 번만 브라우저에 띄운다
                webbrowser.open(url)
            httpd.serve_forever()
        except Exception:
            (data / "열지못함.log").write_text(traceback.format_exc(), encoding="utf-8")
            raise
    threading.Thread(target=run, name="work-office", daemon=True).start()

    def close():
        with door:
            leave.set()
        if house:
            house["httpd"].shutdown()
            house["shut"]()
    ctx.on_unload(close)
