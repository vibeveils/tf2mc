#!/usr/bin/env python3
"""Full-stack live test: a real TF2 dedicated server running TF2MC's server library <-> a real Minecraft
server running tf2bridge. A TF2 bot is the player. See tests/run_tf2_live.sh for the set-up.

usage: tf2_live.py <tf2 server dir> <minecraft project dir>      (Linux, TF2 dedicated server app 232250)
"""
import os, re, signal, socket, struct, subprocess, sys, time

DS, MCDIR = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
LOGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "build")
os.makedirs(LOGS, exist_ok=True)
SCALE, OY = 46.0, 128.0
fails = passes = 0


def check(cond, name, extra=""):
    global fails, passes
    passes, fails = passes + bool(cond), fails + (not cond)
    print(("ok:   " if cond else "FAIL: ") + name + ("   [%s]" % extra if extra else ""), flush=True)
    return bool(cond)


class Minecraft:
    def start(self):
        self.path = os.path.join(LOGS, "tf2live_minecraft.log")
        self.p = subprocess.Popen(["./gradlew", "runServer", "--console=plain", "--no-parallel", "--max-workers=1"], cwd=MCDIR,
                                  stdin=subprocess.PIPE, stdout=open(self.path, "a"), stderr=subprocess.STDOUT, start_new_session=True)
        return wait(lambda: "TF2 bridge listening" in self.log(), 300)

    def log(self): return open(self.path, errors="replace").read()

    def cmd(self, *lines):
        self.p.stdin.write(("\n".join(lines) + "\n").encode()); self.p.stdin.flush()

    def test(self, condition):
        """execute <condition>: true/false"""
        self.n = getattr(self, "n", 0) + 1
        self.cmd("execute %s run say YES%d" % (condition, self.n), "say END%d" % self.n)
        wait(lambda: "] END%d\n" % self.n in self.log(), 15)
        return "] YES%d\n" % self.n in self.log()

    def stop(self):
        try: self.cmd("stop"); self.p.wait(90)
        except Exception: pass
        try: os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError: pass


class TF2:
    def start(self):
        self.console = os.path.join(DS, "tf2mc", "console.log")
        if os.path.exists(self.console): os.remove(self.console)
        self.p = subprocess.Popen(["./srcds_run_64", "-game", "tf2mc", "-console", "-condebug", "-insecure", "-nobreakpad", "-norestart",
                                   "+sv_lan", "1", "+maxplayers", "8", "+rcon_password", "tf2mc", "+exec", "tf2mc_server.cfg",
                                   "+sv_cheats", "1", "+map", "mc_world"], cwd=DS, stdin=subprocess.DEVNULL,
                                  stdout=open(os.path.join(LOGS, "tf2live_srcds.log"), "w"), stderr=subprocess.STDOUT, start_new_session=True)
        return wait(lambda: self.rcon("status") is not None, 120)

    def rcon(self, cmd):
        def pkt(i, t, s): b = struct.pack("<ii", i, t) + s.encode() + b"\0\0"; return struct.pack("<i", len(b)) + b
        try:
            with socket.create_connection(("127.0.0.1", 27015), timeout=10) as so:
                def recv():
                    d = b""
                    while len(d) < 4: d += so.recv(4 - len(d)) or (_ for _ in ()).throw(OSError())
                    n, d = struct.unpack("<i", d)[0], b""
                    while len(d) < n: d += so.recv(n - len(d)) or (_ for _ in ()).throw(OSError())
                    return struct.unpack("<i", d[:4])[0], d[8:-2].decode(errors="replace")
                so.sendall(pkt(1, 3, "tf2mc")); recv(); recv()
                so.sendall(pkt(2, 2, cmd)); so.sendall(pkt(3, 0, ""))
                out = ""
                while True:
                    i, s = recv()
                    if i == 3: return out
                    out += s
        except OSError:
            return None

    def status(self):
        t = self.rcon("mc_status") or ""
        s = {"raw": t}
        m = re.search(r"ready=(\d) columns=(\d+)", t)
        s["ready"], s["columns"] = (int(m[1]), int(m[2])) if m else (0, 0)
        m = re.search(r"dimension (\S*)\s+epoch (\d+)\s+physics sections (\d+)\s+mobs (\d+)", t)
        s["dim"], s["physics"], s["mobs"] = (m[1], int(m[3]), int(m[4])) if m else ("", 0, 0)
        m = re.search(r"player 1 at source \(\S+ \S+ \S+\) = mc \((\S+) (\S+) (\S+)\)\s+column (.+?)\s+top solid y (-?\d+)\s+vel z (-?\d+)\s+health (-?\d+)( \(dead\))?", t)
        if m: s.update(x=float(m[1]), y=float(m[2]), z=float(m[3]), column=m[4], top=int(m[5]), vz=int(m[6]), hp=int(m[7]), alive=not m[8])
        else: s.update(x=0, y=-9999, z=0, column="", top=-9999, vz=0, hp=0, alive=False)
        return s

    def goto(self, x, y, z, pitch=0, yaw=0):
        """Teleport the bot to Minecraft coordinates (the test never strays far enough to move the floating origin)."""
        self.rcon("bot_teleport Tester %f %f %f %f %f 0" % (x * SCALE, -z * SCALE, (y - OY) * SCALE, pitch, yaw))

    def fire(self, seconds):
        self.rcon("bot_forceattack 1"); time.sleep(seconds); self.rcon("bot_forceattack 0"); time.sleep(1.5)

    def stop(self):
        try: os.killpg(self.p.pid, signal.SIGKILL)
        except ProcessLookupError: pass
        self.p.wait()


def wait(f, timeout, step=0.5):
    end = time.time() + timeout
    while time.time() < end:
        if f(): return True
        time.sleep(step)
    return False


mc, tf = Minecraft(), TF2()
try:
    # TF2 first: it must keep retrying until Minecraft is up
    if not check(tf.start(), "TF2 server loads TF2MC and the generated mc_world.bsp"): sys.exit(1)
    if not check(mc.start(), "Minecraft server with tf2bridge starts"): sys.exit(1)
    tf.rcon("bot -team red -class soldier -name Tester")      # joins while the world is still streaming
    check(wait(lambda: tf.status()["ready"], 40), "TF2 connects by itself when Minecraft comes up later")
    wait(lambda: tf.status()["column"] == "complete" and tf.status()["vz"] == 0, 40); time.sleep(2)
    s = tf.status()
    check(s["alive"] and s["column"] == "complete" and abs(s["y"] - s["top"] - 1) < 1.1, "player who joined during streaming stands on the surface", "y %.1f, top block %d" % (s["y"], s["top"]))
    check(s["physics"] > 0, "VPhysics terrain built around the player", "%d sections" % s["physics"])

    # A flat stone arena in the sky, so results don't depend on the terrain
    mc.cmd("gamerule spawn_mobs false", "gamerule doMobSpawning false", "difficulty normal", "time set midnight", "kill @e[type=!player]",
           "fill -12 149 -12 12 149 12 minecraft:stone", "fill -12 150 -12 12 156 12 minecraft:air")
    check(mc.test("if block 0 149 0 minecraft:stone"), "test arena built")   # also waits for a lagging server
    time.sleep(1)

    tf.goto(0.5, 154, 0.5); time.sleep(3); s = tf.status()
    check(abs(s["y"] - 150) < 0.1 and s["vz"] == 0, "falling TF2 player lands on Minecraft blocks", "y %.2f" % s["y"])

    hp = s["hp"]
    mc.cmd('summon minecraft:zombie 2.5 150 0.5 {PersistenceRequired:1b,CustomName:"Biter"}')
    check(wait(lambda: tf.status()["hp"] < hp, 15), "zombie attack damages the TF2 player")
    mc.cmd("kill @e[type=minecraft:zombie]"); time.sleep(1)
    wait(lambda: tf.status()["alive"], 30)

    mc.cmd('summon minecraft:zombie 6.5 150 0.5 {NoAI:1b,PersistenceRequired:1b,CustomName:"Target"}')
    wait(lambda: tf.status()["mobs"] > 0, 5)
    tf.goto(0.5, 150, 0.5, 8, 0); time.sleep(1); tf.fire(4)
    check(wait(lambda: "Target was" in mc.log() or "Target died" in mc.log(), 5), "TF2 rockets kill the Minecraft zombie",
          (re.findall(r"died: (.*)", mc.log()) or ["alive"])[-1])
    # Rocket blasts are small on purpose: they dig dirt, not stone
    mc.cmd("fill 2 149 -2 8 149 2 minecraft:dirt"); mc.test("if block 8 149 2 minecraft:dirt"); time.sleep(1)
    tf.goto(0.5, 150, 0.5, 25, 0); time.sleep(1); tf.fire(1)
    holes = sum(not mc.test("if block %d 149 %d minecraft:dirt" % (x, z)) for x in range(2, 9) for z in range(-2, 3))
    check(holes > 0, "rocket leaves a crater in the Minecraft world", "%d of 35 dirt blocks gone" % holes)
    mc.cmd("fill 2 149 -2 8 149 2 minecraft:stone")

    mc.cmd("fill -4 150 -8 -2 150 -4 minecraft:stone", "fill 4 143 -10 8 148 -6 minecraft:stone", "fill 5 144 -9 7 149 -7 minecraft:water",
           "setblock -8 152 5 minecraft:oak_trapdoor[half=top,open=false]")
    mc.test("if block 5 149 -9 minecraft:water"); time.sleep(1)
    tf.goto(-7.5, 154, 5.5); time.sleep(2.5); shut = tf.status()["y"]
    mc.cmd("setblock -8 152 5 minecraft:oak_trapdoor[half=top,open=true]"); time.sleep(2.5); opened = tf.status()["y"]
    check(abs(shut - 153) < 0.1 and abs(opened - 150) < 0.1, "opening a trapdoor in Minecraft drops the TF2 player standing on it", "%.2f -> %.2f" % (shut, opened))
    tf.goto(-2.5, 153, -5.5); time.sleep(2.5); s = tf.status()
    check(abs(s["y"] - 151) < 0.1, "blocks placed in Minecraft are solid in TF2 straight away", "y %.2f" % s["y"])
    tf.goto(6.5, 153, -7.5); time.sleep(8); s = tf.status()
    check(s["y"] < 149.5 and s["alive"], "player sinks into water instead of standing on it", "y %.2f" % s["y"])

    for trip in range(1, 6):                                   # placement is random within a few blocks: try several
        mc.cmd("execute in minecraft:the_nether run tp @a 0 70 0")
        wait(lambda: tf.status()["dim"].endswith("the_nether") and tf.status()["column"] == "complete", 40); time.sleep(3); s = tf.status()
        check(s["dim"].endswith("the_nether") and s["alive"] and s["y"] < 122 and s["vz"] == 0, "Nether trip %d: standing in a cave, not on the roof" % trip, "%.1f %.1f %.1f, health %d" % (s["x"], s["y"], s["z"], s["hp"]))
        mc.cmd("execute in minecraft:overworld run tp @a 0 72 0")
        wait(lambda: tf.status()["dim"].endswith("overworld") and tf.status()["column"] == "complete", 40); time.sleep(2)
    s = tf.status()
    check(s["dim"].endswith("overworld") and s["alive"], "back in the Overworld")

    mc.stop()
    check(wait(lambda: not tf.status()["ready"], 30), "TF2 notices Minecraft stopping (and keeps running)")
    check(mc.start() and wait(lambda: tf.status()["ready"] and tf.status()["column"] == "complete", 60), "TF2 reconnects after a Minecraft restart")
    time.sleep(70); s = tf.status()
    check(s["ready"] and tf.p.poll() is None and "pausing" not in mc.log(), "both still running a minute later, Minecraft not paused")
    errs = [l for l in mc.log().splitlines() if "dev.tf2mc" in l and "at " in l]
    check(not errs, "no tf2bridge exceptions in the Minecraft log", errs[0] if errs else "")
finally:
    tf.stop(); mc.stop()
print("TF2 LIVE %s: %d passed, %d failed" % ("FAILED" if fails else "PASSED", passes, fails))
sys.exit(1 if fails else 0)
