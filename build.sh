#!/bin/bash
set -eu
cd "$(dirname "$0")"
contents="Agent Deck.app/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources/ui"
cat > "$contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Agent Deck</string>
<key>CFBundleIdentifier</key><string>io.github.ROCKCHENWEI.AgentDeck</string>
<key>CFBundleExecutable</key><string>AgentDeck</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>1.0.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>CFBundleDevelopmentRegion</key><string>zh_CN</string>
<key>LSMinimumSystemVersion</key><string>13.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
swiftc -O -module-cache-path "$PWD/.swift-cache" App.swift -o "$contents/MacOS/AgentDeck"
cp acc routes.py probe.py interactive_relay.py six-windows.json "$contents/Resources/"
cp ui/index.html ui/deck.js ui/deck.css "$contents/Resources/ui/"
codesign --force --sign - "Agent Deck.app"
codesign --verify --strict "Agent Deck.app"
