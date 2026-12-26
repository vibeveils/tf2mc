import java.lang.reflect.*;
import java.util.*;
import java.io.*;
/**
 * Generates mc_entity_geometry.txt model blocks from the real Minecraft model classes.
 * spec lines: <ids comma-separated> <model class (short, under net.minecraft.client.model.)[#method]> <texture> [skin id=tex ...]
 */
public class GenEntityGeometry {
    static Object get(Object o, String f) throws Exception {
        Class<?> c = o.getClass();
        while (c != null) { try { Field x = c.getDeclaredField(f); x.setAccessible(true); return x.get(o); } catch (NoSuchFieldException e) { c = c.getSuperclass(); } }
        throw new NoSuchFieldException(f);
    }
    static float fl(Object o, String f) throws Exception { return ((Number) get(o, f)).floatValue(); }
    static String n(float v) { if (Math.abs(v - Math.rint(v)) < 1e-4) return Integer.toString((int) Math.rint(v)); return String.format(Locale.ROOT, "%.4f", v).replaceAll("0+$", ""); }
    static final Map<String, String> ANIM = new HashMap<>();
    static {
        String[][] a = { {"head","head"}, {"right_hind_leg","leg_r"}, {"left_hind_leg","leg_l"}, {"right_front_leg","leg_l"}, {"left_front_leg","leg_r"},
            {"right_leg","leg_r"}, {"left_leg","leg_l"}, {"right_arm","arm_r"}, {"left_arm","arm_l"}, {"right_wing","wing_r"}, {"left_wing","wing_l"},
            {"tail","tail"}, {"tail_fin","tail"}, {"back_fin","tail"}, {"right_foot","leg_r"}, {"left_foot","leg_l"} };
        for (String[] p : a) ANIM.put(p[0], p[1]);
    }
    static int scaled = 0;
    static void part(PrintStream out, String name, String parent, Object pd, Set<String> used) throws Exception {
        Object pose = get(pd, "partPose");
        String nm = name; int k = 2; while (used.contains(nm)) nm = name + "_" + k++;
        used.add(nm);
        float rx = fl(pose, "xRot"), ry = fl(pose, "yRot"), rz = fl(pose, "zRot");
        StringBuilder sb = new StringBuilder("part " + nm + " " + parent + " " + n(fl(pose, "x")) + " " + n(fl(pose, "y")) + " " + n(fl(pose, "z")));
        if (rx != 0 || ry != 0 || rz != 0) sb.append(" rot ").append(n(rx)).append(' ').append(n(ry)).append(' ').append(n(rz));
        String an = ANIM.get(name);
        if (an == null && name.startsWith("tentacle")) an = "tentacle";
        if (an != null) sb.append(" anim ").append(an);
        if (fl(pose, "xScale") != 1 || fl(pose, "yScale") != 1 || fl(pose, "zScale") != 1) scaled++;
        out.println(sb);
        for (Object cd : (List<?>) get(pd, "cubes")) {
            Object uv = get(cd, "texCoord"), g = get(cd, "grow");
            org.joml.Vector3fc ov = (org.joml.Vector3fc) get(cd, "origin"), dv = (org.joml.Vector3fc) get(cd, "dimensions");
            StringBuilder b = new StringBuilder("box " + n(fl(uv, "u")) + " " + n(fl(uv, "v")) + " " + n(ov.x()) + " " + n(ov.y()) + " " + n(ov.z()) + " " + n(dv.x()) + " " + n(dv.y()) + " " + n(dv.z()));
            float gx = fl(g, "growX");
            if (gx != 0) b.append(" inflate ").append(n(gx));
            if ((Boolean) get(cd, "mirror")) b.append(" mirror");
            out.println(b);
        }
        for (Map.Entry<?, ?> e : ((Map<?, ?>) get(pd, "children")).entrySet()) part(out, (String) e.getKey(), nm, e.getValue(), used);
    }
    static Map<?, ?> roots;
    static Object layer(String spec) throws Exception {
        if (spec.startsWith("@")) {   // a ModelLayers field, from the game's own layer table
            if (roots == null) roots = (Map<?, ?>) Class.forName("net.minecraft.client.model.geom.LayerDefinitions").getMethod("createRoots").invoke(null);
            Object loc = Class.forName("net.minecraft.client.model.geom.ModelLayers").getField(spec.substring(1)).get(null);
            Object L = roots.get(loc);
            if (L == null) throw new RuntimeException("layer not in table: " + spec);
            return L;
        }
        String cls = spec, m = "createBodyLayer";
        if (spec.contains("#")) { cls = spec.split("#")[0]; m = spec.split("#")[1]; }
        Class<?> c = Class.forName("net.minecraft.client.model." + cls);
        for (Method x : c.getDeclaredMethods()) {
            if (!x.getName().equals(m) || !Modifier.isStatic(x.getModifiers())) continue;
            x.setAccessible(true);
            Class<?>[] p = x.getParameterTypes(); Object[] args = new Object[p.length]; boolean ok = true;
            for (int i = 0; i < p.length; i++) {
                if (p[i].getSimpleName().equals("CubeDeformation")) args[i] = p[i].getField("NONE").get(null);
                else if (p[i] == boolean.class) args[i] = false; else if (p[i] == float.class) args[i] = 0f; else ok = false;
            }
            if (ok) return x.invoke(null, args);
        }
        throw new RuntimeException("no static " + m + " in " + cls);
    }
    public static void main(String[] a) throws Exception {
        PrintStream out = new PrintStream(new FileOutputStream(a[1]), true);
        net.minecraft.SharedConstants.tryDetectVersion();
        net.minecraft.server.Bootstrap.bootStrap();
        for (String line : java.nio.file.Files.readAllLines(new File(a[0]).toPath())) {
            line = line.trim(); if (line.isEmpty() || line.startsWith("#")) continue;
            String[] t = line.split("\\s+");
            String[] ids = t[0].split(",");
            try {
                Object L = layer(t[1]);
                boolean isMesh = L.getClass().getSimpleName().equals("MeshDefinition");
                Object mesh = isMesh ? L : get(L, "mesh");
                String texSize = isMesh ? "64 64" : get(get(L, "material"), "xTexSize") + " " + get(get(L, "material"), "yTexSize");
                var type = net.minecraft.core.registries.BuiltInRegistries.ENTITY_TYPE.getValue(net.minecraft.resources.Identifier.withDefaultNamespace(ids[0]));
                float h = type.getDimensions().height();
                out.println("model " + String.join(" ", ids) + "   // " + t[1] + " (generated from 26.4.1)");
                out.println("height " + n(h));
                out.println("tex 0 " + t[2] + " " + texSize);
                for (int i = 3; i < t.length; i++) { String[] kv = t[i].split("="); out.println("skin " + kv[0] + " 0 " + kv[1]); }
                Set<String> used = new HashSet<>();
                for (Map.Entry<?, ?> e : ((Map<?, ?>) get(get(mesh, "root"), "children")).entrySet()) part(out, (String) e.getKey(), "-", e.getValue(), used);
                out.println("end");
                out.println();
            } catch (Throwable e) { out.println("// FAILED " + line + ": " + e); }
        }
        System.err.println("parts with scale (unsupported, ignored): " + scaled);
    }
}
