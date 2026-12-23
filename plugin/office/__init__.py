"""AI 직원의 도구. 직원카드에서 고른 도구만 생긴다.

2강에서 쓰는 도구는 둘이다: 메일 읽기(open_file), 접수 메모 쓰기(write_memo).
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import core

HERE = Path(__file__).resolve().parent
_now = {"mail": None}  # 일감 하나를 한 프로세스가 맡으므로, 지금 보는 메일 번호를 여기 둔다
_did = set()  # 이 일감을 하면서 실제로 성공한 도구
PAPERS = ("open_file", "write_memo")  # 고객 서류를 다루는 도구
STEPS = ("kanban_show", "kanban_complete", "kanban_block", "kanban_comment", "kanban_heartbeat", "kanban_create")  # 일감을 보고 끝맺는 기본 도구. create는 _blocked가 까닭을 알려 주고 막는다


def _me() -> tuple:
    """이 직원이 앉은 사무실 폴더와 자리. 뽑을 때 server.py가 office.json에 적어 둔다."""
    a = json.loads((HERE / "office.json").read_text(encoding="utf-8"))
    return Path(a["root"]), a["seat"]


ROOT, SEAT = _me()


def _job() -> str:
    """지금 맡은 일감의 번호. 인사나 대화만 할 때는 비어 있다."""
    return os.environ.get("HERMES_KANBAN_TASK", "")


def _mail() -> int | None:
    """맡은 메일 번호. 사무실이 서류철에 적어 둔 것만 믿으므로 AI가 다른 번호를 대도 바뀌지 않는다."""
    if _now["mail"] is None and _job():
        _now["mail"] = core.mail_of(ROOT, _job())
    return _now["mail"]


def _still_mine() -> bool:
    """서류를 읽고 쓰기 직전에 다시 본다. 사무실을 치웠거나 메일을 새로 맡겼으면 이 일감의 서류가 아니다."""
    for _ in range(20):  # 일감이 만들어지자마자 시작했으면 사무실이 번호를 적을 때까지 잠깐 기다린다
        if core.mail_of(ROOT, _job()) is not None:
            return core.mail_of(ROOT, _job()) == _mail()
        if _now["mail"] is not None:
            return False
        time.sleep(0.25)
    return False


def _answer(fn):
    """도구는 항상 JSON을 돌려주고, 잘못되면 이유를 알려 준다."""
    def run(args, **_):
        try:
            return json.dumps(fn(args), ensure_ascii=False)
        except Exception as exc:
            return json.dumps({"error": f"{exc}"}, ensure_ascii=False)
    return run


@_answer
def open_file(a):
    return {"서류": core.open_folder(ROOT, a["mail_no"], with_boss=SEAT != "접수")}  # 대표의 답은 5강의 답장 담당부터 읽는다


@_answer
def write_memo(a):
    c = core.card(ROOT, SEAT)
    memo = core.make_memo(c["form"], c["main_kind"], a["kind"], a["summary"], a.get("items"), a.get("for_boss"))
    core.write(ROOT, a["mail_no"], "접수메모", memo)
    return {"저장": "접수 메모를 서류철에 넣었습니다.", "접수 메모": memo}


def _specs(c: dict) -> list:
    no = {"mail_no": {"type": "integer", "description": "메일 번호"}}
    item = {k: {"type": "string", "description": f"메일에 적힌 {k}. 메일에 없으면 빈 문자열"} for k in c["form"]}
    return [
        ("read", "open_file", "office_read", "메일 한 통의 서류철을 엽니다. 메일 원문과 지금까지 쓴 접수 메모, 대표의 답이 나옵니다.", no, ["mail_no"], open_file),
        ("memo", "write_memo", "office_memo", "접수 메모를 서류철에 넣습니다. 비워 둔 항목은 '빠진 정보'로 표시됩니다.", {
            **no,
            "kind": {"type": "string", "enum": [c["main_kind"], *core.SIDE_KINDS], "description": "메일의 종류"},
            "summary": {"type": "string", "description": "누가 무엇을 원하는지 한 문장"},
            "items": {"type": "object", "description": "접수 메모의 항목. 항목마다 메일에 적힌 내용을 옮겨 적습니다", "properties": item, "required": list(item)},
            "for_boss": {"type": "array", "items": {"type": "string"}, "description": "대표가 정할 것. 대표가 무엇을 정하면 되는지 적습니다. 없으면 빈 목록"},
        }, ["mail_no", "kind", "summary", "items", "for_boss"], write_memo),
    ]


# ── 일이 끝났는지는 기록으로 확인하기 ─────────────────────────────────────
def _blocked(tool: str, args) -> str | None:
    if tool in PAPERS and not _still_mine():
        return "이 일감은 지금 사무실에서 맡긴 일이 아닙니다. 서류를 열거나 쓸 수 없습니다. kanban_block(kind는 needs_input)으로 멈춰 주세요."
    n, a = _mail(), args if isinstance(args, dict) else {}
    if n and a.get("mail_no") and int(a["mail_no"]) != n:
        return f"지금 맡은 일은 메일 {n}번입니다. 다른 메일의 서류는 열 수 없습니다."
    if tool == "kanban_create":
        return "일을 넘길 동료가 아직 없습니다. 맡은 일을 마치면 kanban_complete로 끝내 주세요."
    if tool == "write_memo" and "open_file" not in _did:
        return "아직 메일을 읽지 않았습니다. open_file로 메일을 먼저 읽은 다음 메모를 써 주세요."
    memo = core.read(ROOT, n, "접수메모") if n else None
    if tool == "kanban_block" and n and not memo and "memo" in (core.card(ROOT, SEAT) or {}).get("tools", []) and "먼저 메모" not in _did:
        _did.add("먼저 메모")  # 한 번만 막는다. 메모를 쓸 수 없는 까닭이 있으면 두 번째에는 그대로 대표에게 간다
        return "이 메일의 접수 메모가 아직 없습니다. write_memo로 메모를 먼저 쓴 다음 대표에게 물어봐 주세요."
    if tool != "kanban_complete":
        return None
    if not memo:
        return "이 메일의 접수 메모가 없습니다. 메모를 쓴 다음에 끝내 주세요. 메모를 쓰는 도구가 없으면 kanban_block(kind는 needs_input)으로 대표에게 알려 주세요."
    if core.boss_must_see(memo) and not core.read(ROOT, n, "대표답변"):
        return "대표가 정할 일이 있는 메일입니다. kanban_block(kind는 needs_input)으로 대표에게 물어봐 주세요."
    return None


def _before(tool_name="", args=None, **_):
    if tool_name not in PAPERS + STEPS:  # 다른 도구는 처음부터 주지 않는다. Hermes가 일감 도구에 함께 넣어 주는 것(인터넷 주소에서 파일 붙이기 등)도 여기서 막는다
        why = "이 직원이 쓰는 도구가 아닙니다. 업무 지침서에 적힌 일만 해 주세요."
    elif _job():
        why = _blocked(tool_name, args)
    else:  # 첫인사처럼 일감 없이 말만 할 때는 서류를 열지 못한다
        why = "지금은 맡은 일감이 없습니다. 일감을 맡았을 때 쓰는 도구입니다." if tool_name in PAPERS else None
    return {"action": "block", "message": why} if why else None


# ── 사무실 화면에 알리기 ─────────────────────────────────────────────────
def _base():
    return {"seat": SEAT, "card": _job(), "mail": _mail()}


def _on_start(tool_name="", args=None, **_):
    if _job():
        core.log(ROOT, "tool_start", tool=tool_name, **_base())


def _on_end(tool_name="", args=None, result="", duration_ms=0, error_type="", **_):
    if not _job():
        return
    try:
        res = json.loads(result) if isinstance(result, str) else (result or {})
    except ValueError:
        res = {"text": str(result)[:400]}
    ok = not (isinstance(res, dict) and (res.get("error") or res.get("ok") is False))
    if ok:
        _did.add(tool_name)
    keep = {k: args.get(k) for k in ("summary", "reason", "kind", "for_boss", "items") if isinstance(args, dict) and args.get(k)}
    core.log(ROOT, "tool_end", tool=tool_name, ok=ok, ms=duration_ms, args=keep, stopped=error_type == "plugin_block",
             result=res if tool_name == "write_memo" or not ok else {}, **_base())


def _on_api(model="", usage=None, api_duration=None, **_):
    if _job():
        u = usage if isinstance(usage, dict) else {k: getattr(usage, k) for k in dir(usage) if k.endswith("tokens") and isinstance(getattr(usage, k), int)} if usage else {}
        core.log(ROOT, "api", model=model, usage=u, sec=api_duration, **_base())


def register(ctx):
    c = core.card(ROOT, SEAT) or {"tools": [], "form": [], "main_kind": "문의"}
    for key, name, toolset, desc, props, need, fn in _specs(c):
        if key in c["tools"]:
            ctx.register_tool(name=name, toolset=toolset, handler=fn, schema={
                "name": name, "description": desc, "parameters": {"type": "object", "properties": props, "required": need}})
    ctx.register_hook("pre_tool_call", _before)
    ctx.register_hook("on_tool_start", _on_start)
    ctx.register_hook("post_tool_call", _on_end)
    ctx.register_hook("post_api_request", _on_api)
