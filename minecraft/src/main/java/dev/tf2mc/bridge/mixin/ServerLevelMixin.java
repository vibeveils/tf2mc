package dev.tf2mc.bridge.mixin;

import dev.tf2mc.bridge.TF2Bridge;
import net.minecraft.core.BlockPos;
import net.minecraft.server.level.ServerLevel;
import net.minecraft.world.level.block.state.BlockState;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfo;

@Mixin(ServerLevel.class)
public abstract class ServerLevelMixin {
    @Inject(method = "sendBlockUpdated", at = @At("HEAD"))
    private void tf2bridge$blockUpdated(BlockPos pos, BlockState oldState, BlockState newState, int flags, CallbackInfo ci) {
        // Compare states, not blocks: an opened door or a grown crop is the same block in another state.
        if (oldState != newState)
            TF2Bridge.onBlockChanged((ServerLevel) (Object) this, pos, newState);
    }
}
