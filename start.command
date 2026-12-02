#!/bin/bash
# Analyse Your Music - 백엔드 + 프론트엔드 서버를 한 번에 띄우는 스크립트
# Finder에서 더블클릭하거나 터미널에서 ./start.command 로 실행
# 기본으로 같은 Wi-Fi의 폰/태블릿에서도 접속할 수 있게 서버를 열고, 접속 주소를 보여 준다.
# 이 컴퓨터에서만 쓰려면: ./start.command --local

set -e

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

# 기본: 같은 Wi-Fi의 폰/태블릿에서도 접속할 수 있게 연다 (인증이 없으니 집 같은 믿을 수 있는 Wi-Fi에서만 쓸 것).
# --local 을 주면 이 컴퓨터(localhost)에서만 접속할 수 있다.
HOST="0.0.0.0"
if [ "$1" = "--local" ]; then
  HOST="127.0.0.1"
else
  export AYM_LAN=1          # 백엔드가 같은 Wi-Fi(사설 IP)에서 온 화면의 요청도 받게 한다 (backend/app/security.py)
fi

if [ ! -f "$DIR/.env" ]; then
  echo "⚠️  .env 파일이 없습니다. .env.example을 복사해서 LASTFM_API_KEY / LASTFM_USERNAME을 채워주세요 (Last.fm 대신 ListenBrainz 를 쓰면 LISTENBRAINZ_TOKEN)."
  echo "   (없어도 서버는 켜지지만 Last.fm 연동 기능은 동작하지 않습니다)"
  echo ""
fi

if [ ! -d "$DIR/data" ] || [ -z "$(ls -A "$DIR/data"/*_scrobbles.csv 2>/dev/null)" ]; then
  echo "⚠️  data/ 폴더에 *_scrobbles.csv 파일이 없습니다. 먼저 스크로블 데이터를 받아주세요."
  echo ""
fi

# 파이썬 패키지는 이 폴더의 .venv(가상환경)에 설치한다. 맥(Homebrew 등)의 시스템 파이썬은 패키지를 직접 설치하지 못하게 막혀 있다(PEP 668).
VENV="$DIR/.venv"
if [ -x "$VENV/bin/python" ] && ! "$VENV/bin/python" -c "pass" 2>/dev/null; then
  echo "가상환경이 깨져 있어 다시 만듭니다 (파이썬이 업데이트되면 이럴 수 있어요)..."
  rm -rf "$VENV"
fi
if [ ! -x "$VENV/bin/python" ]; then
  if ! command -v python3 >/dev/null 2>&1; then
    echo "❌ python3 를 찾지 못했습니다. https://www.python.org 에서 Python 3.10 이상을 설치해 주세요."
    exit 1
  fi
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)'; then
    echo "❌ Python 3.10 이상이 필요합니다 (지금: $(python3 --version 2>&1))."
    exit 1
  fi
  echo "가상환경 만드는 중 (.venv)..."
  python3 -m venv "$VENV"
fi
PYTHON="$VENV/bin/python"

# requirements.txt 가 바뀌었을 때만 설치한다 (매번 설치하면 시작이 느리다)
REQ_STAMP="$VENV/.requirements.sha"
REQ_NOW="$(shasum "$DIR/backend/requirements.txt" | cut -d' ' -f1)"
if [ ! -f "$REQ_STAMP" ] || [ "$(cat "$REQ_STAMP")" != "$REQ_NOW" ]; then
  echo "백엔드 의존성 설치 중..."
  if ! "$PYTHON" -m pip install -q -r "$DIR/backend/requirements.txt"; then
    echo "❌ 백엔드 의존성 설치에 실패했습니다. 인터넷 연결을 확인하고 다시 실행해 주세요."
    exit 1
  fi
  echo "$REQ_NOW" > "$REQ_STAMP"
fi

echo "프론트엔드 의존성 확인 중..."
(cd "$DIR/frontend" && npm install --silent)

cleanup() {
  echo ""
  echo "서버 종료 중..."
  kill "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null
  wait "$BACKEND_PID" "$FRONTEND_PID" 2>/dev/null
  exit 0
}
trap cleanup INT TERM HUP

echo "백엔드 서버 시작 → http://localhost:8000"
(cd "$DIR/backend" && exec "$PYTHON" -m uvicorn app.main:app --reload --host "$HOST" --port 8000) &
BACKEND_PID=$!

echo "프론트엔드 서버 시작 → http://localhost:5173"
(cd "$DIR/frontend" && exec ./node_modules/.bin/vite --host "$HOST" --port 5173) &
FRONTEND_PID=$!

if [ "$HOST" = "0.0.0.0" ]; then
  LAN_IP="$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null || true)"
  echo ""
  if [ -n "$LAN_IP" ]; then
    echo "📱 폰에서 접속: http://$LAN_IP:5173  (같은 Wi-Fi에 연결돼 있어야 합니다)"
    echo "   ※ 인증이 없으니 집 같은 믿을 수 있는 Wi-Fi에서만 쓰세요. 이 컴퓨터에서만 쓰려면 ./start.command --local"
    if command -v qrencode >/dev/null 2>&1; then
      qrencode -t ANSIUTF8 "http://$LAN_IP:5173"   # brew install qrencode 가 있으면 QR 코드로도 보여 준다
    fi
  else
    echo "📱 Wi-Fi 주소를 찾지 못했어요. 맥이 Wi-Fi(또는 공유기)에 연결돼 있으면 폰에서 http://<이 맥의 IP>:5173 으로 접속할 수 있어요."
  fi
fi

sleep 3
open "http://localhost:5173" 2>/dev/null || true

echo ""
echo "두 서버 모두 실행 중입니다. 이 창을 닫거나 Ctrl+C를 누르면 종료됩니다."
wait
