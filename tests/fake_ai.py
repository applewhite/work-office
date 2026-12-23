"""AI 대신 답하는 서버. 진짜 Hermes를 돈을 쓰지 않고 돌려 볼 때 쓴다: python fake_ai.py [포트]

접수 담당이 하는 순서대로 도구를 부른다: 일감 보기 → 메일 읽기 → 접수 메모 쓰기 → 일 마치기(환불 메일이거나, 지침서가 "○개가 넘는 주문"은 물어보라고 했으면 대표에게 묻기).
메모의 내용은 메일에서 골라 적는 흉내만 낸다. AI가 메일을 잘 읽는지는 이 서버로 알 수 없다. 받은 도구 이름과 글은 /seen에서 볼 수 있다.
"""
import json, re, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def flat(x):
    if isinstance(x, list):
        return "\n".join(p.get("text", "") for p in x if isinstance(p, dict))
    return x or ""


SEEN = {"tools": set(), "text": []}


def think(body):
    """(말, 도구 이름, 넣을 값)을 정한다."""
    msgs, tools = body.get("messages", []), {t["function"]["name"]: t["function"] for t in body.get("tools") or [] if "function" in t}
    said = [flat(m.get("content")) for m in msgs if m.get("role") == "tool"]
    SEEN["tools"] |= set(tools); SEEN["text"] = (SEEN["text"] + [flat(m.get("content")) for m in msgs])[-4000:]
    guide = "\n".join(flat(m.get("content")) for m in msgs if m.get("role") in ("system", "developer"))
    called = [c["function"]["name"] for m in msgs for c in m.get("tool_calls") or []]
    user = "\n".join(flat(m.get("content")) for m in msgs if m.get("role") == "user")
    if "kanban_show" not in tools or "첫 출근" in user or "연결을 확인" in user:
        return ("네" if "연결을 확인" in user else "대표님, 안녕하세요. 접수를 맡았습니다."), None, None
    if "kanban_show" not in called:
        return "", "kanban_show", {}
    n = int(re.search(r"메일\s*(\d+)", "\n".join(said) + user)[1])
    if "open_file" not in called and "open_file" in tools:
        return "", "open_file", {"mail_no": n}
    mail = "\n".join(said)
    count, limit = re.search(r"([\d,]+)\s*개", mail), re.search(r"([\d,]+)개가 넘는 주문", guide)
    big = count and limit and int(count[1].replace(",", "")) > int(limit[1].replace(",", ""))
    refund = "환불" in mail.split("서류", 1)[-1]; why = "환불할지 정해 주세요." if refund else "큰 주문을 받을지 정해 주세요." if big else ""
    if "write_memo" not in called and "write_memo" in tools:
        p = tools["write_memo"]["parameters"]["properties"]
        items = {k: "" for k in p["items"]["properties"]}
        if count and "수량" in items:
            items["수량"] = count[1] + "개"
        kind = "불만·환불" if refund else p["kind"]["enum"][0]
        return "", "write_memo", {"mail_no": n, "kind": kind, "summary": f"메일 {n}번을 읽었습니다.", "items": items, "for_boss": [why] if why else []}
    if "kanban_block" in called:
        return "대표님께 여쭤봤습니다.", None, None
    if why and "kanban_block" in tools:
        return "", "kanban_block", {"reason": why, "kind": "needs_input"}
    if "kanban_complete" not in called:
        return "", "kanban_complete", {"summary": f"메일 {n}번을 접수했습니다."}
    return "끝냈습니다.", None, None


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def send(self, b, kind="application/json"):
        self.send_response(200); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self):
        if self.path == "/seen":
            return self.send(json.dumps({"tools": sorted(SEEN["tools"]), "text": "\n".join(SEEN["text"])}, ensure_ascii=False).encode())
        self.send(json.dumps({"object": "list", "data": [{"id": "gpt-6-luna", "object": "model", "context_length": 200000}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        text, tool, args = think(body)
        print(time.strftime("%H:%M:%S"), tool or text, json.dumps(args or {}, ensure_ascii=False)[:160], flush=True)
        call = [{"index": 0, "id": f"call_{time.time_ns()}", "type": "function", "function": {"name": tool, "arguments": json.dumps(args, ensure_ascii=False)}}] if tool else None
        head = {"id": "fake", "created": int(time.time()), "model": body.get("model", "fake")}
        usage, end = {"prompt_tokens": 1000, "completion_tokens": 50, "total_tokens": 1050}, "tool_calls" if tool else "stop"
        if not body.get("stream"):
            msg = {"role": "assistant", "content": text or None, **({"tool_calls": call} if call else {})}
            return self.send(json.dumps({**head, "object": "chat.completion", "choices": [{"index": 0, "message": msg, "finish_reason": end}], "usage": usage}).encode())
        piece = lambda delta, fin=None, **more: b"data: " + json.dumps({**head, "object": "chat.completion.chunk", "choices": [{"index": 0, "delta": delta, "finish_reason": fin}], **more}).encode() + b"\n\n"
        first = {"role": "assistant", "content": text} if not call else {"role": "assistant", "content": None, "tool_calls": call}
        self.send(piece(first) + piece({}, end) + b"data: " + json.dumps({**head, "object": "chat.completion.chunk", "choices": [], "usage": usage}).encode() + b"\n\ndata: [DONE]\n\n", "text/event-stream")


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8990
    sys.stdout.reconfigure(encoding="utf-8")
    print("가짜 AI", port, flush=True); ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
