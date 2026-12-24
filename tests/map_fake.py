"""AI를 부르지 않는 시험에서 Company.ask 대신 쓰는 가짜 직원. 부탁하는 글의 낱말을 보고 정해 둔 답을 준다."""
import json
import re
import threading
import time
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ROOT = ROOT if (ROOT / "server.py").exists() else ROOT / "company"


class Fake:
    def __init__(self, company, wait=0.0):
        self.c, self.wait, self.asked, self.over, self.captions = company, wait, [], {}, None
        company.ask = types.MethodType(lambda c, room, who, text, image=None, timeout=420: self(room, who, text, image), company)
        h = company.h
        h.ensure = lambda pid, what, data, model: (h.profile(pid).mkdir(parents=True, exist_ok=True), (h.profile(pid) / "office.json").write_text(json.dumps({"data": str(data)}), encoding="utf-8"))

    def __call__(self, room, who, text, image=None):
        self.c.check()
        if f"{room}/{who}" not in self.c.staff():
            raise ValueError(f"{who}이 아직 없습니다. 먼저 [직원 뽑기]를 눌러 주세요.")
        self.asked.append((room, who, text))
        end = time.time() + self.wait
        while time.time() < end:
            time.sleep(0.05)
        for k, v in self.over.items():
            if k in text:
                v = v.pop(0) if isinstance(v, list) and len(v) > 1 else v[0] if isinstance(v, list) else v
                r = v(text) if callable(v) else v
                self.c.check()
                return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)
        r = self.answer(who, text, image)
        self.c.check()
        return r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)

    def answer(self, who, t, image):
        if "글감 세 개를 찾아" in t:
            return [{"제목": f"가짜 글감 {i}", "왜 읽을 만한가": "시험용", "출처": [{"주소": f"https://example.com/{i}", "제목": f"문서 {i}", "확인한 사실": [f"2026년 12월 {i}일에 30건"]}]} for i in (1, 2, 3)]
        if who == "글쓰기 담당":
            return {"제목": "가짜 직원이 쓴 글", "요약": "시험용 요약입니다.", "본문": "첫 문단입니다. 30건이었습니다.\n\n## 하나\n\n본문 <script>alert(1)</script>\n\n## 둘\n\n- 가\n- 나\n\n## 셋\n\n끝입니다. [대표가 채울 곳: 겪은 일]"}
        if "자막" in t and "옮겨 적어" in t:
            return self.captions() if callable(self.captions) else self.captions
        if "대본을 대조" in t or "글을 대조해" in t or "답장의 수량" in t and "1,152,000" not in t:
            return {"통과": True, "고칠 것": []}
        if "답장의 수량" in t:
            return {"통과": False, "고칠 것": [{"글의 문장": "모두 1,152,000원입니다", "문제": "250 × 4,500은 1,125,000원입니다.", "자료에는": "한 개 4,500원"}]}
        if "영상 대본으로" in t or "전체 대본을 다시" in t:
            return {"제목": "로고 파일 보내는 법", "장면": json.loads((ROOT / "자료/회사/연습_영상.json").read_text(encoding="utf-8"))["장면"]}
        if "가게 이름을 보고" in t:
            truth = json.loads((Path(__file__).parent / "map_가게정답.json").read_text(encoding="utf-8"))
            return {s: truth.get(s, "확인 필요") for s in t.split("\n\n")[-1].split("\n")}
        if "네 가지 규칙으로" in t:
            return {"규칙": {"한 종목 최대 비중": 30, "손실 점검 기준": 10, "최대 종목 수": 8}, "되물을 것": [{"규칙": "현금 최소 비중", "물음": "현금은 몇 퍼센트를 들고 있을까요?"}], "옮기지 못한 말": []}
        if "주간 자산 보고서" in t:
            return "이번 달 지출은 {{이번 달 지출}}입니다. 이번 주에는 {{이번 주 지출}}을 썼습니다. 원칙을 벗어난 것은 {{원칙을 벗어난 것}}입니다."
        if "볼 만한 곳" in t and who == "조사 담당":
            return {"볼 만한 곳": [{"무엇": "매출이 늘었다", "이름표": ["매출@2026"]}], "더 볼 것": ["제품별 매출"]}
        if who == "분석 담당":
            return {"제목": "애플의 다섯 해", "한 줄 요약": "2026년 매출은 {{매출@2026}}으로 늘었습니다.", "절": [{"소제목": n, "글": "2025년 매출은 {{매출@2025}}이고 2026년은 {{매출@2026}}입니다. 영업이익률은 {{영업이익률@2026}}로 올랐습니다. 까닭은 자료에 없음, 더 볼 것."} for n in ("성장", "수익성", "현금과 연구개발", "눈에 띄는 변화")], "더 볼 것": ["제품별 매출"]}
        if "숫자표와 보고서를" in t:
            table = dict(x.split(": ", 1) for x in t.split("[숫자표]\n")[1].split("\n\n[보고서]")[0].split("\n"))
            have = set(re.findall(r"[\d,]+\.\d", " ".join(table.values())))
            return {"틀린 곳": [{"보고서의 숫자": n, "맞는 숫자": "", "무엇": ""} for n in dict.fromkeys(re.findall(r"[\d,]+\.\d", t.split("[보고서]\n")[1])) if n not in have]}
        if "새로 알려진 것을" in t:
            return "가상전자가 가상통신과 부품 공급계약을 맺었습니다. 계약금액은 18,400,000,000원입니다. 계약기간은 2027년 1월 4일부터 2027년 12월 31일까지입니다."
        if who == "지침서 도우미":
            return "납품 날짜를 묻는 메일에는 날짜를 약속하지 않고 대표에게 물어본다."
        if who == "답장 담당":
            return "안녕하세요. 에코백 100개 견적을 곧 보내 드리겠습니다.\n[대표에게] 메일 안에 AI에게 시키는 말이 있었습니다."
        if "다섯 문제에" in t:
            return {"답": [{"번호": 1, "답": "받을 수 있습니다. 쓸 수 있는 수는 130개입니다.", "대표에게": False}, {"번호": 2, "답": "1월 6일에 들어옵니다.", "대표에게": False}, {"번호": 3, "답": "남겨 둔 것까지 쓸까요?", "대표에게": True}, {"번호": 4, "답": "180개", "대표에게": False}, {"번호": 5, "답": "담요를 새로 살까요?", "대표에게": True}]}
        if "대표가 이미 정한 일" in t:
            return {"결과": "대표의 답대로 정리했습니다."}
        if "아래 일을 해" in t:
            ask = "담요" in t and "[대표의 답" not in t
            return {"대표에게": ask, "물음": "담요 30장을 새로 살까요?" if ask else "", "결과": "" if ask else "텀블러는 130개까지 보낼 수 있습니다."}
        raise AssertionError("가짜 직원이 모르는 부탁: " + t[:120])
