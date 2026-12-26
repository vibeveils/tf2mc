#!/usr/bin/env bash
# Regenerates mob geometry from the real Minecraft model classes (dev tool, needs the mod's Gradle setup).
# Usage: tools/entity_geometry/generate.sh [out.txt]
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$HERE/../..
OUT=${1:-$HERE/generated.txt}
( cd "$ROOT/minecraft" && ./gradlew --no-parallel -q genSources >/dev/null 2>&1 || true )
MC=$(ls ~/.gradle/caches/fabric-loom/minecraftMaven/net/minecraft/minecraft-merged-deobf/*/minecraft-merged-deobf-*.jar | grep -v sources | tail -1)
CP=$MC:$(find ~/.gradle/caches/modules-2 -name "*.jar" ! -name "*sources*" | tr '\n' ':')
TMP=$(mktemp -d)
javac -d "$TMP" -cp "$CP" "$HERE/GenEntityGeometry.java"
java -cp "$CP:$TMP" GenEntityGeometry "$HERE/models.txt" "$OUT" > "$TMP/log.txt" 2>&1 || { tail -20 "$TMP/log.txt"; exit 1; }
grep -h "FAILED" "$OUT" || true
echo "wrote $OUT from $(basename "$MC")"
