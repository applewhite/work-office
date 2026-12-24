#!/usr/bin/env python3
"""가짜 npx. `wrangler deploy`가 올렸을 파일을 FAKE_CF 폴더에 옮겨 두고 진짜처럼 주소를 알려 준다. 인터넷에 나가지 않는다.
FAKE_CF/계정.txt에 지금 로그인한 계정의 이름을 적는다. 비어 있으면 로그인하지 않은 것으로 친다."""
import json
import os
import shutil
import sys
from pathlib import Path

box = Path(os.environ["FAKE_CF"])
me = (box / "계정.txt").read_text(encoding="utf-8").strip()
if not me:
    sys.exit("You are not authenticated. Please run `wrangler login`.")
assert sys.argv[1:4] == ["--yes", "wrangler", "deploy"], sys.argv
conf = json.loads(Path("wrangler.json").read_text(encoding="utf-8"))
site = box / me / conf["name"]
shutil.rmtree(site, ignore_errors=True)
shutil.copytree(Path(conf["assets"]["directory"]), site)
print(f"Uploaded {conf['name']}\nDeployed {conf['name']} triggers\n  https://{conf['name']}.{me}.workers.dev")
