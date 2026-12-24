"""회사 지도의 부서들. 서버는 open_rooms(company) 하나만 부른다."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAME = "work_office_rooms"


def open_rooms(company):
    """서버가 이 폴더를 어떻게 불러왔든(플러그인, 명령, 시험) 부서 파일끼리 서로 찾을 수 있게 한 묶음으로 연다."""
    if NAME not in sys.modules:
        spec = importlib.util.spec_from_file_location(NAME, HERE / "rooms.py", submodule_search_locations=[str(HERE)])
        mod = importlib.util.module_from_spec(spec)
        sys.modules[NAME] = mod
        try:
            spec.loader.exec_module(mod)
        except BaseException:
            sys.modules.pop(NAME, None)
            raise
    return sys.modules[NAME].Rooms(company)
