"""서버 시작 스크립트: 그냥 켜면 폰에서도 접속되고(LAN), 폰 전용 명령은 없다. 스크립트를 실행하지 않고 내용·문법만 본다. 실행:
    python3 -m unittest discover -s tests -v
"""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START = ROOT / "start.command"


class StartScriptTest(unittest.TestCase):
    def test_syntax_is_valid(self):
        self.assertEqual(subprocess.run(["bash", "-n", str(START)], capture_output=True, text=True).returncode, 0)

    def test_default_opens_the_server_to_the_lan_and_local_closes_it(self):
        text = START.read_text(encoding="utf-8")
        self.assertIn('HOST="0.0.0.0"', text)                      # 기본: 폰(같은 Wi-Fi)에서도 접속
        self.assertIn("export AYM_LAN=1", text)                    # 백엔드가 사설 IP 의 화면 요청을 받는다
        self.assertIn('if [ "$1" = "--local" ]', text)             # 이 컴퓨터에서만: 닫는 쪽만 옵션
        local = text.split('if [ "$1" = "--local" ]; then', 1)[1].split("else", 1)[0]
        self.assertIn('HOST="127.0.0.1"', local)
        self.assertNotIn("AYM_LAN", local)
        self.assertNotIn("--lan", text)

    def test_the_phone_only_command_and_script_are_gone(self):
        self.assertFalse((ROOT / "start_phone.command").exists())
        scripts = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))["scripts"]
        self.assertNotIn("dev:lan", scripts)
        for doc in ("README.md", "CLAUDE.md"):
            self.assertNotIn("start_phone", (ROOT / doc).read_text(encoding="utf-8"), doc)

    def test_both_servers_bind_to_the_chosen_host(self):
        text = START.read_text(encoding="utf-8")
        self.assertIn('--host "$HOST" --port 8000', text)
        self.assertIn('--host "$HOST" --port 5173', text)


if __name__ == "__main__":
    unittest.main()
