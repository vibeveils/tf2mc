package dev.tf2mc.bridge.mixin;

import dev.tf2mc.bridge.TF2Bridge;
import net.minecraft.server.MinecraftServer;
import net.minecraft.server.dedicated.DedicatedServer;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/**
 * Minecraft pauses a server that has had no players for pause-when-empty-seconds. While paused,
 * tickServer returns early, so the bridge would stop accepting TF2 servers and joins - and since TF2
 * players only become Minecraft players by joining through the bridge, the server would never wake
 * up again. The headless world exists for TF2, so it never pauses while the bridge runs.
 */
@Mixin({MinecraftServer.class, DedicatedServer.class})
public abstract class PauseWhenEmptyMixin {
    @Inject(method = "pauseWhenEmptySeconds", at = @At("HEAD"), cancellable = true)
    private void tf2bridge$neverPause(CallbackInfoReturnable<Integer> cir) {
        if (TF2Bridge.isRunning()) cir.setReturnValue(0);
    }
}
