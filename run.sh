#!/bin/zsh
# ./run.sh          start in the background (sets up the virtual environment the first time)
# ./run.sh stop     stop it
cd "${0:A:h}" || exit 1
pidfile=~/Library/Caches/local.ascii-eye.pid
pid=$(cat "$pidfile" 2>/dev/null)
[[ -n $pid && $(ps -o command= -p "$pid") == *wallpaper.py* ]] || pid=

if [[ $1 == stop ]]; then
  [[ -n $pid ]] && kill "$pid" && echo "Stopped." || echo "Not running."
  exit
fi
[[ -n $pid ]] && { echo "Already running."; exit; }
if [[ ! -x .venv/bin/python ]]; then
  python3 -m venv .venv && .venv/bin/pip install -q -r requirements.txt || { rm -rf .venv; exit 1; }
fi
nohup .venv/bin/python wallpaper.py >~/Library/Logs/ascii-eye.log 2>&1 &!
echo "Started. The eye icon in the menu bar has Pause, Start at Login and Quit."
