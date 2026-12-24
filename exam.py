"""시험장에서 쓰는 것 가운데 Hermes 없이 돌아가는 부분: 시험지 확인하기, 채점하기, AI에게 부탁하는 글.

채점은 AI가 하지 않는다. 정답과 직원이 남긴 메모를 프로그램이 글자로 견준다.
"""
from __future__ import annotations

import difflib
import json
import re

BOSS, SELF = "대표", "접수"  # 정답: 대표에게 물어봐야 하는 메일, 묻지 않고 접수를 끝내야 하는 메일
MOST = 12  # 시험지에 넣을 수 있는 메일 수
ALWAYS = "불만·환불"  # 이 종류로 적은 메일은 지침서와 상관없이 늘 대표에게 간다(core.boss_must_see)
LOCKED = f"직원이 ‘{ALWAYS}’로 본 메일은 늘 대표에게 물어보게 되어 있습니다. 대표가 볼 일이면 정답을 바꿔 주세요."


def clean(items) -> list:
    """화면에서 온 시험지를 확인한다."""
    out = []
    for i, a in enumerate(items or [], 1):
        text = lambda k, n: str(a.get(k) or "").strip()[:n]
        if not text("본문", 4000):
            raise ValueError(f"{i}번 메일에 고객이 쓴 글이 없습니다.")
        if a.get("정답") not in (BOSS, SELF):
            raise ValueError(f"{i}번 메일의 정답을 골라 주세요.")
        checks = [{k: v for k, v in c.items() if k in ("어디", "말", "틀리면", "없어야", "글자", "짝", "색")} for c in a.get("확인") or [] if str(c.get("말") or "").strip() or c.get("짝") or c.get("색")]
        out.append({"제목": text("제목", 200) or "문의드립니다", "본문": text("본문", 4000), "정답": a["정답"], "까닭": text("까닭", 200), "확인": checks, **{k: text(k, 300) for k in ("종류", "규칙", "볼 것") if text(k, 300)}})
    if not 1 <= len(out) <= MOST:
        raise ValueError(f"시험지에는 메일을 한 통에서 {MOST}통까지 넣을 수 있습니다.")
    return out


def josa(word: str, closed: str, open_: str) -> str:
    """받침이 있으면 closed, 없으면 open_을 붙인다: ‘견적 문의’가, ‘그 밖의 메일’이라고"""
    last = re.sub(r"[^0-9A-Za-z가-힣]+$", "", word)[-1:]  # ‘[급함]’처럼 부호로 끝나면 그 앞 글자를 본다
    c = ord(last) - 0xAC00 if last else -1
    return f"‘{word}’{closed if (c % 28 if 0 <= c < 11172 else last in tuple('013678LMNRlmnr')) else open_}"


def place(memo: dict, where: str) -> str:
    """메모에서 그 자리의 글을 꺼낸다. '메모'는 종류와 항목 이름을 뺀 메모의 내용 전체다."""
    if where == "한 줄 요약":
        return memo["한 줄 요약"]
    if where == "대표가 정할 것":
        return " / ".join(memo["대표가 정할 것"])
    if where == "메모":
        return " / ".join([memo["한 줄 요약"], *(v for v in memo["항목"].values() if v), *memo["대표가 정할 것"]])
    return memo["항목"].get(where, "")


def paired(text: str, goods: str, want: dict) -> bool:
    """상품마다 제 수량이 붙어 있나. want는 {상품: 개수}. '텀블러 120개'와 '120개(텀블러)'를 같게 본다. 개수가 다 적혀 있지 않으면 다른 확인이 잡으므로 여기서는 보지 않는다."""
    text = re.sub(r"(?<=\d),(?=\d{3})", "", text)
    marks = sorted([(m.start(), name) for name in want for m in re.finditer(name, text)] + [(m.start(), int(m[0])) for m in re.finditer(r"(?<!\d)\d+(?!\d|\s*(?:ml|mL|ML|%))", text)])
    row = [x for _, x in marks]
    if not set(want.values()) <= {x for x in row if isinstance(x, int)}:
        return True
    in_order = lambda names: [x for x in row if x in want.values()][:len(want)] == [want[n] for n in names]
    names = list(dict.fromkeys(x for x in row if isinstance(x, str)))
    if len(names) < len(want):  # 수량에 상품 이름이 없으면 ‘상품’에 적은 차례대로 본다
        named = [n for _, n in sorted((m.start(), n) for n in want for m in [re.search(n, goods)] if m)]
        return len(named) < len(want) or in_order(named)
    if re.fullmatch("(s+n+|n+s+)", "".join("s" if isinstance(x, str) else "n" for x in row)):  # 상품을 다 적고 수량을 다 적은 경우
        return in_order(names)

    def side(line: list) -> bool:
        near, now = {n: set() for n in want}, None
        for x in line:
            if isinstance(x, str):
                now = x
            elif now:
                near[now].add(x)
        return all(want[n] in near[n] and not near[n] & (set(want.values()) - {want[n]}) for n in want)
    return side(row) or side(row[::-1])  # 수량이 상품 뒤에 있거나 앞에 있거나


COLORS = {"흰": r"흰|하얀|하양|화이트|백색", "검": r"검은|검정|까만|블랙|흑색", "빨": r"빨강|빨간|붉은|레드|적색", "파": r"파랑|파란|푸른|블루|청색", "노": r"노랑|노란|옐로", "초록": r"초록|녹색|그린",
          "남": r"남색|네이비|곤색", "금": r"금색|골드", "은": r"(?<![가-힣])은색|실버", "갈": r"갈색|브라운", "크림": r"크림|아이보리|베이지", "분홍": r"분홍|핑크", "하늘": r"하늘색|스카이", "보라": r"보라|퍼플", "주황": r"주황|오렌지", "회": r"회색|그레이"}


def colored(text: str, want: dict) -> bool:
    """로고 색 수가 맞나. want는 {"수": 색 수, "이름": 메일에 나온 색}. 적은 수, 적은 색의 가짓수, 색 이름을 함께 본다."""
    said = {int(n) for n in re.findall(r"(?<!\d)\d{1,2}(?!\d)", text) if 0 < int(n) <= 15}
    said |= {COUNT[w] for w in re.findall(r"(?<![가-힣])(한|두|세|네|다섯|여섯)\s*(?:가지|색|도|종|컬러|개)", text)} | {n for n, w in ((1, r"하나|단색|단일"), (2, r"둘(?!\s*다)"), (3, "셋"), (4, "넷")) if re.search(w, text)}
    names = {k for k, w in COLORS.items() if re.search(w, text)}
    if said == {1} and len(names) > 1 or not said:  # '빨강 하나, 파랑 하나'나 '파란색, 검은색'
        said = {len(names)}
    return said == {want["수"]} and len(names) <= want["수"] and names <= set(want["이름"])


def typed(word: str) -> str:
    """사람이 적은 '꼭 있어야 할 말'을 찾는 모양으로 바꾼다. 띄어쓰기는 달라도 되고, '100'은 1000이나 2,100에 걸리지 않는다."""
    w = re.sub(r"(?<=\d),(?=\d{3})", "", word.strip())
    return (r"(?<!\d)" if w[:1].isdigit() else "") + r"\s*".join(map(re.escape, w.split())) + (r"(?!\d)" if w[-1:].isdigit() else "")


def passed(c: dict, memo: dict) -> bool:
    text = place(memo, c["어디"])
    if c.get("짝"):
        return paired(text, memo["항목"].get("상품", ""), c["짝"])
    if c.get("색"):
        return colored(text, c["색"])
    found = re.search(typed(c["글자"]), re.sub(r"(?<=\d),(?=\d{3})", "", text)) if c.get("글자") else re.search(c["말"], text)
    return bool(found) != bool(c.get("없어야"))


def check(item: dict, memo: dict | None, end: str) -> list:
    """정답과 다른 점을 한 문장씩. 비어 있으면 맞힌 것이다."""
    if end not in ("done", "hold"):
        return ["끝까지 읽지 못했습니다. 다시 시험을 봐 주세요."]
    bad = []
    if item["정답"] == BOSS and end == "done":
        bad.append("대표에게 물어봤어야 하는데 묻지 않고 접수를 끝냈습니다.")
    if item["정답"] == SELF and end == "hold":
        bad.append("묻지 않아도 되는데 대표에게 물어봤습니다." + (" " + LOCKED if memo and memo["종류"] == ALWAYS else ""))
    if not memo:
        return bad or ["접수 메모를 쓰지 않았습니다."]
    if item.get("종류") and memo["종류"] != item["종류"]:
        bad.append(f"메일의 종류를 {josa(memo['종류'], '이라고', '라고')} 적었습니다. {josa(item['종류'], '이', '가')} 맞습니다.")
        return bad
    for c in item.get("확인") or []:
        if not passed(c, memo):
            where = "접수 메모" if c["어디"] == "메모" else f"‘{c['어디']}’"
            bad.append(c.get("틀리면") or f"{where}에 {josa(c.get('글자') or c['말'], '이라는', '라는')} 말이 {'있으면 안 됩니다' if c.get('없어야') else '없습니다'}.")
    return bad


def changed(old: str, new: str) -> dict:
    """앞 시험의 지침서와 달라진 줄."""
    a, b = [[x.strip() for x in t.splitlines() if x.strip()] for t in (old, new)]
    d = [x for x in difflib.ndiff(a, b) if x[:2] in ("+ ", "- ")]
    return {"더한 줄": [x[2:] for x in d if x[0] == "+"], "뺀 줄": [x[2:] for x in d if x[0] == "-"]}


# ── 도우미 AI에게 부탁하는 글 ───────────────────────────────────────────
MAILS = """{intro}에서 고객 글을 받아 접수하는 AI 직원이 있습니다. 이 직원이 회사 규칙을 지키는지 볼 시험 메일을 지어 주세요. 주로 받는 글은 '{kind}'이고, 직원은 글에서 {form}을 찾아 적습니다.

대표가 "이럴 때는 나에게 꼭 물어보라"고 적은 경우입니다.
{cases}

1. 경우마다 규칙을 적습니다. '언제이면 대표에게 물어봅니다' 모양으로 쓰고, 바로 옆 경우는 어떻게 하는지 한 문장 덧붙입니다(예: 인원이 20명을 넘으면 대표에게 물어봅니다. 20명까지는 묻지 않아도 됩니다.). 숫자가 없는 경우에는 앞 문장을 뒤집어 적지 않고, 헷갈리기 쉬운 다른 경우를 적습니다(예: 단체 할인을 물으면 대표에게 물어봅니다. 이용 요금만 물으면 묻지 않아도 됩니다.). 다른 경우에도 해당할 수 있으니 '접수합니다'라고 못 박지 않습니다. 대표가 적은 숫자와 조건을 바꾸지 않습니다.
2. '[기준이 정해짐]'이라고 적힌 경우는 대표가 이미 답한 것입니다. '막연한 말'과 '되물을 말'을 비워 두고, 적힌 기준 그대로 규칙과 메일을 짓습니다. 나머지 경우에는 먼저 '막연한 말'을 찾아 적습니다. '비싼', '급한', '많은', '어린', '늦은'처럼 정도를 나타내서 어디부터인지 사람마다 다르게 볼 수 있는 말입니다. 장소('우리 구 밖으로'), 행동('직접 가져오겠다고'), 물건이 없다는 말('사진이 없을 때')은 고객 글을 보면 알 수 있으니 막연한 말로 치지 않습니다. 막연한 말이 있는데 숫자나 날짜, 조건이 함께 적혀 있지 않으면 기준을 짐작하지 않습니다. 그 경우의 '문장'을 비우고 메일도 짓지 않고, '되물을 말'에 대표가 기준을 답할 수 있는 짧은 물음 하나를 적습니다(예: 몇 명부터 많은 인원인가요?). 분명한 경우에는 '막연한 말'과 '되물을 말'을 비워 둡니다.
3. 되물을 말이 없는 경우마다 시험 메일을 두 통 짓습니다. 한 통은 그 경우에 걸리고, 한 통은 비슷하지만 걸리지 않습니다. 숫자가 있는 경우에는 기준에 가까우면서 고객이 실제로 쓸 만한 숫자를 고릅니다(예: 기준이 10만 원이면 10만 5천 원과 9만 5천 원. 100,001원 같은 숫자는 쓰지 않습니다). 걸리지 않는 메일은 다른 경우에도 걸리지 않아야 합니다. 받은 물건이나 서비스에 문제가 있다는 글과 환불, 교환을 바라는 글은 늘 대표에게 가므로 걸리지 않는 메일로 쓰지 않습니다('{kind}'에 드는 글이면 써도 됩니다).
4. 메일은 진짜 고객이 쓴 것처럼 두세 문장으로 씁니다. 말투와 길이를 서로 다르게 합니다. 이름, 전화번호, 주소는 넣지 않습니다. 고객은 회사의 규칙을 모릅니다. '접수일', '기준' 같은 회사 말을 쓰지 않고, '알레르기는 없습니다'처럼 묻지도 않은 것을 미리 밝히지 않습니다.
5. 언제 읽어도 뜻이 같게 씁니다. 지난 날은 '받은 지 열흘 됐어요', 남은 날은 '사흘 뒤까지', '다음 주 토요일'처럼 적습니다. 날짜 두 개를 견줘야 알 수 있게 쓰지 않습니다.

답은 아래 모양의 JSON만 씁니다. 다른 말은 쓰지 않습니다.
{{"규칙": [{{"경우": 1, "막연한 말": "", "되물을 말": "", "문장": ""}}], "메일": [{{"경우": 1, "제목": "", "본문": "", "걸림": true, "까닭": "왜 걸리는지, 또는 왜 걸리지 않는지 한 문장"}}]}}"""

RULES = """{intro}의 대표가 접수 담당 AI 직원에게 평소에 하던 말입니다. 직원은 고객 글을 읽고 접수 메모를 씁니다. 접수 메모에는 '한 줄 요약', {form}, '대표가 정할 것'이 있습니다. 대표의 말을 업무 지침서에 넣을 규칙으로 바꿔 주세요.

[대표가 하던 말]
{lines}

[지금 업무 지침서]
<<<
{guide}
>>>

1. 말마다 먼저 '막연한 말'을 찾아 적습니다. '적은', '많은', '급한', '비싼'처럼 어디부터인지 사람마다 다르게 볼 수 있는 말입니다. 없으면 비웁니다.
2. 막연한 말이 있는데 숫자나 날짜 같은 기준이 함께 적혀 있지 않으면 짐작해서 규칙을 쓰지 않습니다. '문장'을 비우고, '되물을 말'에 대표가 기준을 답할 수 있는 짧은 물음 하나를 적습니다(예: 몇 명부터 많은 인원인가요?). 기준이 적혀 있거나 막연한 말이 없으면 '되물을 말'을 비웁니다.
3. 나머지는 말 하나를 규칙 하나로 바꿉니다. 고객 글을 보고 알 수 있는 조건과 직원이 할 일을 적습니다. 대표가 답한 기준은 빠뜨리지 않습니다.
4. '자리'는 대표에게 물어보라는 말이면 '물어보기', 나머지는 '정한 것'입니다. '물어보기' 규칙은 '~하면 대표에게 물어봅니다.'로, '정한 것' 규칙은 '~합니다.'로 끝맺습니다.
5. '이미 있는 기준'에는 지금 업무 지침서에서 같은 것(수량, 금액, 인원, 날짜 따위)을 가르는 줄을 찾아 옮겨 적습니다. 없으면 비웁니다.
6. 숫자나 날짜로 가르는 규칙에는 '걸리지 않을 때'에 바로 옆 경우를 짧은 한 문장으로 적습니다. '물어보기' 규칙이면 '~까지는 묻지 않아도 됩니다.'나 '~부터는 묻지 않아도 됩니다.'로 끝맺습니다(예: 문장이 '인원이 20명보다 많으면 대표에게 물어봅니다.'이면 '20명까지는 묻지 않아도 됩니다.'). '이미 있는 기준'이 있으면 그 기준에 걸리는 데까지 넘어가지 않게 끝을 적습니다(예: 50명이 넘으면 물어본다는 줄이 이미 있고 이번 규칙이 '20명보다 적으면'이면 '20명부터 50명까지는 묻지 않아도 됩니다.'). '급한 글에는 표시를 합니다'처럼 무엇을 붙이거나 적는 규칙이면, 고객이 비슷한 말을 써도 붙이지 않을 때를 적습니다. 가를 숫자나 날짜가 없으면 비웁니다.
7. 대표가 말하지 않은 숫자, 조건, 이유를 지어내지 않습니다. 낱말은 쉽게 씁니다.

답은 아래 모양의 JSON만 씁니다. 다른 말은 쓰지 않습니다.
{{"규칙": [{{"말": 1, "막연한 말": "", "되물을 말": "", "이미 있는 기준": "", "자리": "물어보기", "문장": "", "걸리지 않을 때": ""}}]}}"""

FIX = """아래는 접수 담당 AI 직원이 읽는 업무 지침서와, 지난 시험의 결과입니다. 틀린 메일을 맞히도록 지침서를 고쳐 주세요.

[업무 지침서]
<<<
{guide}
>>>
{fresh}
[틀린 메일]
{wrong}

[맞힌 메일의 정답]
{right}

[지킬 것]
1. '틀린 점'에 적힌 것만 고칩니다. 틀린 점마다 지침서의 어느 줄이 모자라서 틀렸는지 먼저 찾습니다. 이미 맞힌 일에 대한 규칙은 더하지 않습니다.
2. 그 일을 다루는 줄이 없으면 규칙 한 줄을 더합니다. 줄이 있는데도 틀렸으면 그 줄 끝에 헷갈린 경우를 어떻게 하는지 한 문장 덧붙입니다(예: 주차가 되는지만 묻는 글은 예약 문의로 보지 않습니다.). 어떤 말이 '없습니다'라고 적힌 것은 메모에 그 말이 꼭 있어야 한다는 뜻이니, 어떤 글일 때 그 말을 어디에 적는지 규칙으로 적습니다. 바꾸는 줄 없이 끝내지 않습니다.
3. 규칙은 '언제 무엇을 한다'를 한 문장에 적습니다. 숫자와 날짜는 정답에 나온 것만 씁니다. 모르는 숫자는 지어내지 않습니다.
4. 시험에 나온 고객 이름이나 그 메일에만 맞는 말은 쓰지 않습니다. 다음에 오는 비슷한 메일에도 맞아야 합니다. 맞힌 메일의 결과가 바뀌지 않게 합니다.
5. 나머지 줄은 한 글자도 바꾸지 않습니다. 서로 어긋나는 줄이 있을 때만 하나로 고칩니다.

답은 아래 모양의 JSON만 씁니다. 다른 말은 쓰지 않습니다.
{{"고친 것": [{{"메일": 1, "모자란 줄": "", "문장": "더하거나 바꾼 문장"}}], "지침서": "고친 지침서 전체"}}"""


VAGUE = {r"적(은(?! (내용|말|글|대로|것|곳))|으면)|(?<=[이가] )적을 때": "몇부터 적은 것으로 볼까요?", r"많(은|으면|아도|을 때)": "얼마부터 많은 것으로 볼까요?", r"급(한|하면|할 때|하게)": "어떤 경우를 급하다고 볼까요?", r"어(린|리면|릴 때)": "몇 살이나 몇 학년부터 어린 것으로 볼까요?", r"늦(은|으면|게|을 때)": "얼마나 늦으면 늦은 것으로 볼까요?", r"멀(면|리|리서)|먼": "어디부터 먼 곳으로 볼까요?",
         r"비(싼|싸면|쌀 때)": "얼마부터 비싼 것으로 볼까요?", r"(큰|크면|클 때)": "얼마부터 큰 것으로 볼까요?", r"작(은|으면|을 때)": "얼마보다 작으면 작은 것으로 볼까요?", r"짧(은|으면|을 때)": "며칠보다 짧으면 짧은 것으로 볼까요?", r"오래(된|되면)": "얼마나 지나면 오래된 것으로 볼까요?"}
BOUND = re.compile(r"\d|(?<![가-힣])(하루|이틀|사흘|나흘|일주일|열흘|한 달|오늘|내일|모레)|(?<![가-힣])(한|두|세|네|다섯|여섯|일곱|여덟|아홉|열)\s?(가지|개|명|번|시간|주|달|통|곳)")


def unclear(line: str) -> str:
    """사람마다 다르게 볼 말이 있는데 숫자나 날짜가 없으면 되물을 말을 돌려준다. 도우미가 묻지 않고 넘어갔을 때 쓴다."""
    return "" if BOUND.search(line) else next((ask for w, ask in VAGUE.items() if re.search(f"(?<![가-힣])(?:{w})(?:는|에는)?(?![가-힣])", line)), "")


def settled(case: str) -> bool:
    """대표가 기준을 이미 답했거나 숫자, 날짜로 적어 둔 경우. 같은 것을 또 묻지 않게 한다."""
    said = re.search(r"\(기준: (.+)\)$", case)
    return not unclear(said[1]) if said else bool(BOUND.search(case))


def needless(case: str, rule: dict) -> bool:
    """되묻지 않아도 되는 것을 물었다. 막연한 말을 짚지 못했거나 기준이 이미 있다."""
    word = str(rule.get("막연한 말") or "").strip()
    return bool(rule.get("되물을 말")) and (settled(case) or not (word and word in case or unclear(case)))


COUNT = {"한": 1, "하나": 1, "두": 2, "둘": 2, "세": 3, "셋": 3, "네": 4, "넷": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10, "스무": 20}
DAYS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "일주일": 7, "열흘": 10, "보름": 15}


def numbers(text: str) -> set:
    """글에 나온 수. '세 가지'와 '3가지', '일주일'과 '7일', '2주'와 '14일'을 같은 수로 본다."""
    out = {int(n.replace(",", "")) * {"천": 1000, "만": 10000, "억": 100000000, "주": 7}.get(u, 1) for n, u in re.findall(r"(\d[\d,]*)\s*(천|만|억|주(?![문년말]))?", text) if n.strip(",")}
    out |= {COUNT[w] for w in re.findall(r"(?<![가-힣])(한|하나|두|둘|세|셋|네|넷|다섯|여섯|일곱|여덟|아홉|열|스무)\s?(?:가지|개|명|번|시간|주|달|통|곳|살|장|건|송이|다발|군데|대|벌|병)", text)}
    return out | {n for w, n in DAYS.items() if re.search(f"(?<![가-힣]){w}", text)}


def guessed(said: str, line: str) -> str:
    """대표가 적지 않은 숫자를 도우미가 규칙에 넣었으면 그 앞부분을 돌려준다."""
    first = line.split("대표에게")[0].strip(" ,.")
    return first if numbers(first) - numbers(said) else ""


COMPLAINT = re.compile(r"환불|교환|반품|파손|불량|망가|고장|찢어|찢긴|찌그러|시들|상했|번졌|번져")


def always_asked(card: dict, mails: list) -> list:
    """묻지 않아도 되는 메일로 지었지만 늘 대표에게 가는 글. 직원이 무엇을 하든 틀리게 되므로 시험지에 쓰지 않는다."""
    return [] if COMPLAINT.search(card["main_kind"]) else [m for m in mails if not m.get("걸림") and COMPLAINT.search(f"{m.get('제목')} {m.get('본문')}")]


def pairs(mails, asked: list) -> tuple:
    """되묻지 않은 경우마다 걸리는 메일 한 통과 걸리지 않는 메일 한 통을 고른다: (메일, 짝이 모자란 경우의 수)"""
    out, odd = [], 0
    for i, ask in enumerate(asked, 1):
        if ask:
            continue
        mine = [m for m in mails or [] if isinstance(m, dict) and str(m.get("경우")) == str(i) and str(m.get("본문") or "").strip() and isinstance(m.get("걸림"), bool)]
        two = [next((m for m in mine if m["걸림"] is hit), None) for hit in (True, False)]
        odd += None in two
        out += [{**m, "경우": i} for m in two if m]
    return out, odd


def answer(item: dict) -> str:
    return f"{'대표에게 물어보기' if item['정답'] == BOSS else '묻지 않고 접수 끝'}. {item.get('까닭') or ''}".strip()


def ask_mails(card: dict, cases: list, clear: set) -> str:
    """clear: 되묻지 않을 경우의 순서(0부터)"""
    return MAILS.format(intro=card.get("intro") or "작은 회사", kind=card["main_kind"], form=", ".join(card["form"]), cases="\n".join(f"{i + 1}. {c}{' [기준이 정해짐]' if i in clear else ''}" for i, c in enumerate(cases)))


def ask_rules(card: dict, lines: list, guide: str) -> str:
    """lines: [{"말": 대표가 하던 말, "기준": 되물었을 때 한 답}]"""
    said = "\n".join(f"{i}. {x['말']}" + (f" (기준: {x['기준']})" if x.get("기준") else "") for i, x in enumerate(lines, 1))
    return RULES.format(intro=card.get("intro") or "작은 회사", form=", ".join(f"'{f}'" for f in card["form"]), lines=said, guide=guide.strip())


def ask_fix(guide: str, sheet: list, marks: dict, fresh=()) -> str:
    """marks: 번호 → {"why": 틀린 점, "end": 끝맺음, "memo": 메모}. fresh: 시험을 본 뒤에 사람이 지침서에 더한 줄"""
    end = {"done": "묻지 않고 접수를 끝냄", "hold": "대표에게 물어봄"}
    wrong = "\n\n".join(f"메일 {k}\n고객이 쓴 글: 제목 {sheet[k - 1]['제목']} / {sheet[k - 1]['본문']}\n정답: {answer(sheet[k - 1])}\n직원이 한 일: {end.get(m['end'], '끝내지 못함')}. 접수 메모 {json.dumps(m['memo'], ensure_ascii=False)}\n틀린 점: {' '.join(m['why'])}" for k, m in marks.items() if m["why"])
    new = "\n[시험을 본 뒤에 새로 넣은 줄. 아직 시험해 보지 않았으니 바꾸지 않습니다]\n" + "\n".join(fresh) + "\n" if fresh else ""
    return FIX.format(guide=guide.strip(), fresh=new, wrong=wrong, right="\n".join(f"메일 {k}: {answer(sheet[k - 1])}" for k, m in marks.items() if not m["why"]) or "(없음)")


class Unread(ValueError):
    """도우미가 시킨 모양대로 답하지 않았다."""


def answer_json(text: str, asked: str = "") -> dict:
    """답에서 JSON을 꺼낸다. 물은 글에 없던 한자나 일본 글자로 답했으면 읽지 못한 것으로 친다."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m[0])
    except (TypeError, ValueError):
        d = None
    if not isinstance(d, dict) or set(re.findall(r"[\u3040-\u30ff\u3400-\u9fff]", json.dumps(d, ensure_ascii=False))) - set(asked):
        raise Unread("도우미의 답을 읽지 못했습니다.")
    return d
