"""AI 직원의 도구. 자리마다 다르고, 직원카드에 적힌 도구만 생긴다.

접수: 메일 읽기(open_file), 접수 메모 쓰기(write_memo)
견적: 메일 읽기, 단가표로 계산하기(price_lookup)
답장: 메일 읽기, 답장 초안 쓰기(save_reply)
검증: 메일 읽기, 단가표로 계산하기, 검증 기록 쓰기(write_check)

고객에게 보내는 도구는 아무에게도 없다. 다음 동료에게 넘기는 일과 보내는 일은 사무실 프로그램이 한다.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from . import core

HERE = Path(__file__).resolve().parent
_now = {"mail": None}  # 일감 하나를 한 프로세스가 맡으므로, 지금 보는 메일 번호를 여기 둔다
_did = set()  # 이 일감을 하면서 실제로 성공한 도구
PAPERS = ("open_file", "write_memo", "price_lookup", "save_reply", "write_check")  # 고객 서류를 다루는 도구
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
    return {"서류": core.open_folder(ROOT, a["mail_no"], SEAT)}


@_answer
def write_memo(a):
    c = core.card(ROOT, SEAT)
    memo = core.make_memo(c["form"], c["main_kind"], a["kind"], a["summary"], a.get("items"), a.get("for_boss"))
    wrong = core.misread(memo)
    if wrong and "수량 다시" not in _did:
        _did.add("수량 다시")  # 한 번만 막는다
        raise ValueError(wrong + " 업무 지침서의 규칙과 다시 견준 다음 메모를 새로 써 주세요. 해당하는 규칙이 없으면 for_boss를 비우고, 대표에게 묻지 않고 끝냅니다.")
    core.write(ROOT, a["mail_no"], "접수메모", memo)
    return {"저장": "접수 메모를 서류철에 넣었습니다.", "접수 메모": memo}


@_answer
def price_lookup(a):
    q = core.calc(core.price_table(ROOT), a.get("items") or [], a.get("print_colors"), a.get("extras") or [])
    core.write(ROOT, a["mail_no"], "견적" if SEAT == "견적" else "검증계산", {**q, "일감": _job()})
    return {"계산": core.quote_text(q)}


@_answer
def save_reply(a):
    drafts = core.read(ROOT, a["mail_no"], "답장", [])
    drafts.append({"제목": " ".join(a["subject"].split())[:200], "본문": a["body"].strip()[:5000], "일감": _job()})
    core.write(ROOT, a["mail_no"], "답장", drafts)
    todo = core.check(ROOT, a["mail_no"])
    return {"저장": f"{len(drafts)}번째 초안을 서류철에 넣었습니다.", "초안": drafts[-1], **({"고칠 것": todo, "안내": "고칠 것을 고쳐 save_reply로 한 번 더 저장해 주세요."} if todo else {})}


@_answer
def write_check(a):
    todo = [str(x).strip()[:300] for x in a.get("problems") or [] if str(x).strip()][:8]
    if a["result"] != "통과" and not todo:
        raise ValueError("무엇을 고쳐야 하는지 problems에 적어 주세요.")
    if a["result"] == "통과" and todo:
        raise ValueError("고칠 것이 있으면 result를 '고칠 것 있음'으로 적어 주세요.")
    all_ = core.read(ROOT, a["mail_no"], "검증", [])
    all_.append({"결과": a["result"], "고칠 것": todo, "확인한 것": str(a.get("checked") or "").strip()[:300], "초안": len(core.read(ROOT, a["mail_no"], "답장", [])), "일감": _job()})
    core.write(ROOT, a["mail_no"], "검증", all_)
    return {"저장": "검증 기록을 서류철에 넣었습니다.", "검증": all_[-1]}


def _specs(c: dict) -> list:
    no = {"mail_no": {"type": "integer", "description": "메일 번호"}}
    form = c.get("form") or []
    item = {k: {"type": "string", "description": f"메일에 적힌 {k}. 메일에 없으면 빈 문자열"} for k in form}
    try:
        table = core.price_table(ROOT)
    except ValueError:
        table = {"상품": {}, "인쇄비": {}, "추가": {}}
    names = lambda d: {"enum": list(d)} if d else {}
    order = {**no, "items": {"type": "array", "description": "상품과 수량. 수량을 모르면 qty를 0으로 씁니다.", "items": {"type": "object", "properties": {
        "product": {"type": "string", "description": "단가표에 있는 상품 이름", **names(table["상품"])}, "qty": {"type": "integer"}}, "required": ["product", "qty"]}}}
    if table["인쇄비"]:
        order["print_colors"] = {"type": "integer", "description": "로고 색 수. 모르면 0"}
    if table["추가"]:
        order["extras"] = {"type": "array", "items": {"type": "string", **names(table["추가"])}, "description": "고객이 원한 추가 항목. 없으면 빈 목록"}
    return [
        ("read", "open_file", "office_read", "메일 한 통의 서류철을 엽니다. 메일 원문과 지금까지 모인 서류가 나옵니다.", no, ["mail_no"], open_file),
        ("memo", "write_memo", "office_memo", "접수 메모를 서류철에 넣습니다. 비워 둔 항목은 '빠진 정보'로 표시됩니다.", {
            **no,
            "kind": {"type": "string", "enum": [c.get("main_kind") or "문의", *core.SIDE_KINDS], "description": "메일의 종류"},
            "summary": {"type": "string", "description": "누가 무엇을 원하는지 한 문장"},
            "items": {"type": "object", "description": "접수 메모의 항목. 항목마다 메일에 적힌 내용을 옮겨 적습니다", "properties": item, "required": list(item)},
            "for_boss": {"type": "array", "items": {"type": "string"}, "description": "대표가 정할 것. 대표가 무엇을 정하면 되는지 적습니다. 없으면 빈 목록"},
        }, ["mail_no", "kind", "summary", "items", "for_boss"], write_memo),
        ("price", "price_lookup", "office_price", "회사 단가표에서 가격을 찾아 금액을 계산합니다. 곱하고 더하는 일은 이 도구가 합니다.", order, list(order), price_lookup),
        ("draft", "save_reply", "office_reply", "고객에게 보낼 답장 초안을 서류철에 넣습니다. 고객에게 보내지는 않습니다.", {
            **no, "subject": {"type": "string", "description": "답장 제목"}, "body": {"type": "string", "description": "답장 본문"}}, ["mail_no", "subject", "body"], save_reply),
        ("check", "write_check", "office_check", "답장 초안을 확인한 결과를 서류철에 적습니다.", {
            **no, "result": {"type": "string", "enum": ["통과", "고칠 것 있음"]},
            "problems": {"type": "array", "items": {"type": "string"}, "description": "고칠 것마다 한 문장. 어디가 틀렸고 무엇이 맞는지 적습니다. 통과면 빈 목록"},
            "checked": {"type": "string", "description": "무엇과 무엇을 맞춰 봤는지 한 문장"}}, ["mail_no", "result", "problems", "checked"], write_check),
    ]


# ── 일이 끝났는지는 기록으로 확인하기 ─────────────────────────────────────
def _blocked(tool: str, args) -> str | None:
    if tool in PAPERS and not _still_mine():
        return "이 일감은 지금 사무실에서 맡긴 일이 아닙니다. 서류를 열거나 쓸 수 없습니다. kanban_block(kind는 needs_input)으로 멈춰 주세요."
    n, a = _mail(), args if isinstance(args, dict) else {}
    if n and a.get("mail_no") and int(a["mail_no"]) != n:
        return f"지금 맡은 일은 메일 {n}번입니다. 다른 메일의 서류는 열 수 없습니다."
    if tool == "kanban_create":
        return "일을 넘기는 것은 사무실 프로그램이 합니다. 맡은 일을 마치면 kanban_complete로 끝내 주세요."
    if tool in ("write_memo", "price_lookup", "save_reply", "write_check") and "open_file" not in _did:
        return f"아직 메일을 읽지 않았습니다. open_file로 메일을 먼저 읽은 다음 {'메모를 써' if tool == 'write_memo' else '일해'} 주세요."
    if SEAT not in core.READERS:
        return _not_done(tool, n) if n else None
    memo = core.read(ROOT, n, "접수메모") if n else None
    if tool == "kanban_block" and n and not memo and "memo" in (core.card(ROOT, SEAT) or {}).get("tools", []) and "먼저 메모" not in _did:
        _did.add("먼저 메모")  # 한 번만 막는다. 메모를 쓸 수 없는 까닭이 있으면 두 번째에는 그대로 대표에게 간다
        return "이 메일의 접수 메모가 아직 없습니다. write_memo로 메모를 먼저 쓴 다음 대표에게 물어봐 주세요."
    wrong = core.misread(memo, str(a.get("reason") or "")) if memo and tool == "kanban_block" and "수량 물음" not in _did else ""
    if wrong:
        _did.add("수량 물음")
        return wrong + " 업무 지침서의 규칙과 다시 견줘 주세요. 대표가 정할 일이 없으면 메모를 다시 쓰고 kanban_complete로 끝내 주세요."
    if tool != "kanban_complete":
        return None
    if not memo:
        return "이 메일의 접수 메모가 없습니다. 메모를 쓴 다음에 끝내 주세요. 메모를 쓰는 도구가 없으면 kanban_block(kind는 needs_input)으로 대표에게 알려 주세요."
    if core.boss_must_see(memo) and not core.read(ROOT, n, "대표답변"):
        return "대표가 정할 일이 있는 메일입니다. kanban_block(kind는 needs_input)으로 대표에게 물어봐 주세요."
    return None


def _mine(n: int, name: str) -> bool:
    """이 일감에서 남긴 서류가 있는가. 앞서 한 일의 서류를 이번에 한 것으로 치지 않는다."""
    a = core.read(ROOT, n, name)
    return bool(a) and (a[-1] if isinstance(a, list) else a).get("일감") == _job()


def _not_done(tool: str, n: int) -> str | None:
    """견적, 답장, 검증 자리: 말로만 끝냈다고 하지 못하게 남긴 서류를 확인한다."""
    if tool == "write_check" and core.read(ROOT, n, "견적") and not _mine(n, "검증계산"):
        return "금액을 아직 다시 계산하지 않았습니다. price_lookup에 메일 원문의 상품과 수량을 넣어 답장의 금액과 맞춰 본 다음에 적어 주세요."
    if tool == "kanban_block" and SEAT == "답장" and len(core.rates(core.read(ROOT, n, "대표답변", []))) < 2 and core.read(ROOT, n, "대표답변") and not _mine(n, "답장") and "또 묻기" not in _did:
        _did.add("또 묻기")  # 한 번만 막는다. 답으로 정할 수 없는 새 물음이면 두 번째에는 대표에게 간다
        return "이 메일에는 대표의 답이 이미 있습니다. 그 답대로 답장을 써서 save_reply로 저장하고 끝내 주세요. 대표의 답으로 정할 수 없는 다른 일이 남았을 때만 한 번 더 물어봐 주세요."
    if tool != "kanban_complete":
        return None
    if SEAT == "견적" and not _mine(n, "견적"):
        return "계산한 기록이 없습니다. price_lookup으로 계산한 다음에 끝내 주세요. 계산할 수 없으면 kanban_block(kind는 needs_input)으로 대표에게 물어봐 주세요."
    if SEAT == "답장" and not _mine(n, "답장"):
        return "저장한 초안이 없습니다. save_reply로 저장한 다음에 끝내 주세요. 답장을 쓸 수 없으면 kanban_block(kind는 needs_input)으로 대표에게 물어봐 주세요."
    if SEAT == "검증" and not _mine(n, "검증"):
        return "검증 기록이 없습니다. write_check로 결과를 적은 다음에 끝내 주세요."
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
    keep = {k: args.get(k) for k in ("summary", "reason", "kind", "for_boss", "items", "result", "problems") if isinstance(args, dict) and args.get(k)}
    core.log(ROOT, "tool_end", tool=tool_name, ok=ok, ms=duration_ms, args=keep, stopped=error_type == "plugin_block",
             result=res if tool_name in PAPERS[1:] or not ok else {}, **_base())


def _on_api(model="", usage=None, api_duration=None, **_):
    if _job():
        u = usage if isinstance(usage, dict) else {k: getattr(usage, k) for k in dir(usage) if k.endswith("tokens") and isinstance(getattr(usage, k), int)} if usage else {}
        core.log(ROOT, "api", model=model, usage=u, sec=api_duration, **_base())


# ── 일감에서 다른 고객의 이야기 빼기 ──────────────────────────────────────
def _only_this(tool_name="", result="", **_):
    """Hermes는 일감에 이 직원이 최근에 끝낸 일 다섯 건의 요약을 덧붙인다. 다른 고객의 이야기이고, 같은 시험을 다시 볼 때는 지난 시험의 답이 되므로 뺀다."""
    if tool_name != "kanban_show" or not _job():
        return None
    a = json.loads(result)
    a["worker_context"] = re.sub(r"^## Recent work by .*?(?=^## |\Z)", "", a["worker_context"], flags=re.S | re.M)
    return json.dumps(a, ensure_ascii=False)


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
    ctx.register_hook("transform_tool_result", _only_this)
