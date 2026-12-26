#!/bin/bash
# Keep the experiment running on a Mac: starts at login, restarts if it stops,
# and keeps the machine awake while it runs.
set -euo pipefail
cd "$(dirname "$0")/.."
DIR=$(pwd); PORT=${1:-8080}; ID=com.paperhands.arena; PLIST=~/Library/LaunchAgents/$ID.plist
mkdir -p data ~/Library/LaunchAgents
cat > "$PLIST" <<P
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$ID</string>
<key>WorkingDirectory</key><string>$DIR</string>
<key>ProgramArguments</key><array><string>/usr/bin/caffeinate</string><string>-is</string><string>$DIR/.venv/bin/python</string><string>-m</string><string>arena</string><string>run</string><string>--port</string><string>$PORT</string></array>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardErrorPath</key><string>$DIR/data/arena.log</string><key>StandardOutPath</key><string>$DIR/data/arena.log</string>
</dict></plist>
P
launchctl bootout "gui/$(id -u)/$ID" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Running on http://localhost:$PORT. Log: $DIR/data/arena.log"
