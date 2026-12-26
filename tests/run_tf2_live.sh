#!/bin/bash
# Real TF2 dedicated server + real Minecraft server, with a TF2 bot as the player (tests/tf2_live.py).
# usage: tests/run_tf2_live.sh <tf2 server dir> <source-sdk-2013 dir, installed and built (Linux)>
# Get the server (free, anonymous, ~14 GB):
#   steamcmd +force_install_dir <tf2 server dir> +login anonymous +app_update 232250 +quit
set -e
DS=$(readlink -f "$1"); SDK=$(readlink -f "$2"); ROOT=$(cd "$(dirname "$0")/.." && pwd)
SO=$SDK/game/mod_tf/bin/linux64/server.so
[ -f "$SO" ] || { echo "build the SDK first: $SO is missing"; exit 1; }
rm -rf "$DS/tf2mc"; mkdir -p "$DS/tf2mc/bin/linux64"
(cd "$SDK/game/mod_tf" && tar cf - --exclude=./bin .) | (cd "$DS/tf2mc" && tar xf -)
cp -r "$ROOT/game/mod_tf/." "$DS/tf2mc/"
cp "$SO" "$DS/tf2mc/bin/linux64/server_srv.so"        # the dedicated engine looks for the _srv name
# The mod links the client-side library names; the dedicated server ships them with an _srv suffix
for m in tier0 vstdlib; do ln -sf lib${m}_srv.so "$DS/bin/linux64/lib$m.so"; done
for m in soundemittersystem scenefilecache; do ln -sf ${m}_srv.so "$DS/bin/linux64/$m.so"; done
# gameinfo: mount TF2 content from this install instead of through Steam app ids
sed -i 's#|appid_440|tf#tf#; s#|appid_243750|#|all_source_engine_paths|#; s#mod_tf/custom#|gameinfo_path|custom#; s#mod_tf/download#|gameinfo_path|download#' "$DS/tf2mc/gameinfo.txt"
python3 "$ROOT/tools/make_mc_world_bsp.py" "$DS/tf2mc"
mkdir -p "$ROOT/minecraft/run/config"
[ -f "$ROOT/minecraft/run/eula.txt" ] || echo "eula=true" > "$ROOT/minecraft/run/eula.txt"
[ -f "$ROOT/minecraft/run/server.properties" ] || printf "online-mode=false\nview-distance=6\nsimulation-distance=6\nspawn-protection=0\nlevel-seed=tf2mc\nsync-chunk-writes=false\n" > "$ROOT/minecraft/run/server.properties"
rm -rf "$ROOT/minecraft/run/world" "$ROOT"/tests/build/tf2live_*
exec python3 "$ROOT/tests/tf2_live.py" "$DS" "$ROOT/minecraft"
