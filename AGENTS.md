# 이 프로그램을 고치는 AI에게

이 폴더는 Hermes 플러그인 `work-office`(AI 사무실)입니다. 강의 「일하는 AI」의 수강생이 자기 컴퓨터에서 씁니다. 수강생은 개발자가 아니므로 설명은 한국어로, 쉬운 말로 합니다.

## 어떻게 돌아가나

Hermes가 켜지면 `__init__.py`의 `register()`가 `server.py`의 사무실 서버를 엽니다. 서버는 `hermes_box.py`로 Hermes 명령을 불러 직원 폴더(프로필)를 만들고 일감을 넣습니다. 직원이 쓰는 도구 두 개는 `plugin/office/`에 있고, 직원 폴더로 복사됩니다. 화면은 `web/office.html` 한 파일입니다.

## 먼저 볼 기록

| 무엇 | 어디 |
|---|---|
| 사무실이 열리지 않은 까닭 | 내 사용자 폴더의 `AI사무실/열지못함.log` |
| ChatGPT 연결이 안 된 까닭 | `AI사무실/연결확인.log`, `AI사무실/login.log` |
| Hermes의 오류 | Hermes 폴더의 `logs/errors.log`, `logs/gateway.log`. Hermes 폴더는 윈도우에서 `%LOCALAPPDATA%\hermes`, 맥에서 `~/.hermes` |
| 직원의 오류 | Hermes 폴더의 `profiles/office-jeopsu/logs/errors.log` |

사무실 주소는 http://127.0.0.1:8942 이고, 이 번호를 다른 프로그램이 쓰면 8943~8949 가운데 빈 번호로 열립니다.

## 지킬 것

- 고치기 전에 원인과 바꿀 파일을 사용자에게 알리고, 좋다는 답을 받은 다음 고칩니다.
- `AI사무실` 폴더의 메모와 기록을 지우거나 바꾸지 않습니다.
- 이름이 `office-`로 시작하지 않는 Hermes 직원과 사용자의 Hermes 설정은 건드리지 않습니다. `auth.json`은 열지 않습니다.
- 파이썬 표준 라이브러리만 씁니다. 3.11에서도 돌아야 합니다.
- 사무실은 127.0.0.1에만 엽니다. 다른 컴퓨터에서 들어오게 열지 않습니다.
- 접수 담당의 업무 도구는 메일 읽기와 접수 메모 쓰기 두 개뿐입니다. 인터넷, 파일, 명령 실행 도구를 더하지 않습니다.

## 윈도우에서 겪고 고친 것

- `time.strftime`에 한글을 넣으면 파이썬 3.11에서 멈춥니다. 숫자만 받아 한글과 따로 붙입니다.
- `fcntl`이 없습니다. 파일 잠금은 `plugin/office/core.py`의 `_locked`와 `only_one`이 `msvcrt`로 합니다.
- 다른 프로그램이 잠깐 열어 둔 파일은 바꾸지 못합니다. `core.patient`가 5초까지 기다렸다 다시 합니다.
- 글자 파일은 언제나 `encoding="utf-8"`로 엽니다. 하위 프로세스의 글도 같습니다.
- 프로그램을 부를 때 검은 창이 뜨지 않게 `hermes_box.QUIET`를 함께 넘깁니다.

## 고친 뒤 확인하기

```
python tests/smoke.py                 # Hermes와 AI 없이 10초
python tests/real_hermes.py hermes .  # 진짜 Hermes를 새 임시 폴더에서 돌림. 답은 가짜 AI가 하므로 비용이 없음. 3분
```

시험이 끝나면 Hermes를 다시 켜고, 사무실이 열리는지와 메일 한 통이 접수되는지 사용자와 함께 봅니다. `python`이 없으면 Hermes가 쓰는 파이썬으로 돌립니다.
