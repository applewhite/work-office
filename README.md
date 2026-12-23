# AI 사무실 (work-office)

도트 그림 사무실에서 AI 직원을 뽑고 고객 메일을 맡기는 [Hermes](https://hermesagent.com) 플러그인입니다. 강의 「일하는 AI 시즌 1. 사업 자동화의 모든 것」의 수강생이 씁니다.

직원이 문으로 들어와 인사하고, 맡긴 메일을 읽고, 접수 메모를 씁니다. 혼자 정하면 안 되는 일은 대표 책상으로 걸어와 물어봅니다. 로봇의 움직임은 AI가 도구를 쓴 기록에서 나옵니다.

## 설치

Hermes 앱을 먼저 설치합니다. 윈도우는 [Microsoft Store](https://apps.microsoft.com/detail/9PMXK8CZC7KR), 맥은 [공식 사이트](https://hermesagent.com/desktop)에서 받습니다.

그다음 강의 실습 페이지의 [AI 사무실 설치]를 누릅니다. 명령으로 설치하려면 이렇게 적습니다.

```
hermes plugins install applewhite/work-office --enable
```

Hermes가 켜져 있으면 브라우저에서 http://127.0.0.1:8942 를 엽니다. 이 주소는 내 컴퓨터에서만 열립니다.

## 자료가 있는 곳

| 무엇 | 어디에 |
|---|---|
| 메일, 접수 메모, 일한 기록 | 내 컴퓨터의 `AI사무실` 폴더 |
| 직원의 업무 지침서와 도구 | Hermes 폴더 안의 `profiles/office-…` |
| 직원이 읽는 글 | 일할 때마다 OpenAI로 보냄. 내 ChatGPT 요금제로 일함 |

진짜 메일함과는 이어져 있지 않고, 고객에게 답장을 보내는 기능도 없습니다. 실제 고객의 글 대신 지어낸 문의로 연습합니다.

ChatGPT 로그인은 Hermes가 맡습니다. 이 플러그인은 로그인 정보를 읽지 않습니다.

## 지우기

1. Hermes의 Plugins 화면에서 `work-office`를 지웁니다.
2. Profiles 화면에서 `office-`로 시작하는 직원을 지웁니다.
3. 메모까지 지우려면 내 사용자 폴더의 `AI사무실` 폴더를 지웁니다.

## 파일

| 파일 | 하는 일 |
|---|---|
| `server.py` | 직원 뽑기, 메일 맡기기와 순서, 멈추기, 화면에 소식 보내기 |
| `hermes_box.py` | Hermes 다루기: 직원 폴더, 일감, ChatGPT 연결 |
| `plugin/office/` | 직원이 쓰는 도구 두 개(메일 읽기, 접수 메모 쓰기)와 마음대로 끝내지 못하게 막는 장치 |
| `web/office.html` | 사무실 화면 |
| `자료/` | 업무 지침서, 연습 메일, 업종 예시 |
| `tests/` | AI 없이 돌려 보는 시험 |

## 라이선스

코드는 MIT입니다. `web/font/`의 갈무리11은 이민서 님이 만든 글꼴이고 SIL 오픈 폰트 라이선스 1.1을 따릅니다. 고객 메일과 회사는 모두 지어낸 것입니다.
