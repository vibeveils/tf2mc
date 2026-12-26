#!/bin/bash
# Live test: a REAL Minecraft dedicated server (gradlew runServer, with the tf2bridge mod) and the
# C++ core probe (tests/live_probe.cpp) talking to it. Needs JDK 25 and network access for the
# first Loom run (Minecraft + Fabric downloads). Uses minecraft/run as the server folder.
set -e
cd "$(dirname "$0")"
TESTS=$(pwd)
CORE=../source/src/game/shared/tf2mc/core
PORT=${PORT:-25599}
mkdir -p build
g++ -std=c++17 -O1 -g -Wall -Wno-format -I$CORE live_probe.cpp $CORE/mc_net.cpp $CORE/mc_world.cpp $CORE/mc_collide.cpp $CORE/mc_mesher.cpp -lpthread -o build/live_probe

cd ../minecraft
mkdir -p run/config
[ -f run/eula.txt ] || echo "eula=true" > run/eula.txt
[ -f run/server.properties ] || printf "online-mode=false\nview-distance=6\nsimulation-distance=6\nspawn-protection=0\nlevel-seed=tf2mc\nsync-chunk-writes=false\n" > run/server.properties
[ -f run/config/tf2bridge.properties ] || printf "port=%s\n" "$PORT" > run/config/tf2bridge.properties

rm -rf run/world        # every live run starts from the same fresh seed (bridged players are saved where they left)
LOG=$TESTS/build/live_server.log
FIFO=$TESTS/build/live_server.stdin
rm -f "$FIFO"; mkfifo "$FIFO"
exec 3<>"$FIFO"          # keep the server's stdin open
./gradlew runServer --console=plain --no-parallel --max-workers=1 < "$FIFO" > "$LOG" 2>&1 &
SRV=$!
stop_server() {
	echo "stop" >&3 || true
	for i in $(seq 1 60); do kill -0 $SRV 2>/dev/null || break; sleep 1; done
	kill $SRV 2>/dev/null || true
	exec 3>&-; rm -f "$FIFO"
}
trap stop_server EXIT

for i in $(seq 1 180); do
	grep -q "TF2 bridge listening" "$LOG" && break
	if ! kill -0 $SRV 2>/dev/null; then echo "server exited:"; tail -40 "$LOG"; exit 1; fi
	sleep 2
done
grep -q "TF2 bridge listening" "$LOG" || { echo "bridge never started"; tail -40 "$LOG"; exit 1; }

set +e
"$TESTS/build/live_probe" "$PORT" "$FIFO"
RC=$?
set -e
echo "--- server log: tf2bridge lines, warnings from our code, exceptions ---"
grep -v "^Picked up" "$LOG" | grep -E "tf2bridge|dev\.tf2mc|Exception|ERROR" | grep -v "minecraftservices\|authlib\|Services are unavailable\|UnknownHost" | head -60
if grep -v "minecraftservices\|authlib\|UnknownHost\|Services are unavailable" "$LOG" | grep -q "dev\.tf2mc"; then
	if grep -B2 -A2 "dev\.tf2mc" "$LOG" | grep -q "Exception"; then echo "exceptions from tf2bridge code in the server log"; RC=1; fi
fi
exit $RC
