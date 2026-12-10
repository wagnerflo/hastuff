"""ZHA quirk for the IKEA BILRESA scroll wheel (model 09BA).

Makes the double- and triple-press gestures usable. IKEA sends them as a
manufacturer-specific command (0x07) on the Scenes cluster (0x0005), which
stock ZHA drops.

This quirk decodes the command and fires a zha_event:
    command: "double_press" | "triple_press"
    args:    {command, gesture, raw, channel}

'channel' is derived (best effort) from the destination group
(IKEA uses 21658/21659/21660 for channel 1/2/3).
"""

import zigpy.types as t
from zigpy.quirks import CustomCluster
from zigpy.quirks.v2 import ClusterType, QuirkBuilder
from zigpy.zcl import foundation
from zigpy.zcl.clusters.general import Scenes

# Destination group -> channel number
CHANNEL_BY_GROUP = {
    0x549A: 1,
    0x549B: 2,
    0x549C: 3,
}

# Payload byte 0 -> gesture
GESTURE_BY_CODE = {
    0x00: "double_press",
    0x01: "triple_press",
}

class BilresaScenes(CustomCluster, Scenes):
    """Turns IKEA's multipress command into a zha_event."""

    # Define command 0x07 as manufacturer-specific so zigpy decodes the
    # 4-byte payload instead of dropping it as "unknown".
    server_commands = Scenes.server_commands.copy()
    server_commands[0x07] = foundation.ZCLCommandDef(
        "ikea_multipress",
        {
            "gesture": t.uint8_t,
            "arg1": t.uint8_t,
            "arg2": t.uint8_t,
            "arg3": t.uint8_t,
        },
        is_manufacturer_specific=True,
    )

    def handle_cluster_request(self, hdr, args, *, dst_addressing=None):
        if hdr.command_id != 0x07:
            return super().handle_cluster_request(
                hdr, args, dst_addressing=dst_addressing
            )

        action = GESTURE_BY_CODE.get(
            args.gesture, f"press_{args.gesture:#04x}")
        channel = None
        try:
            channel = CHANNEL_BY_GROUP.get(
                getattr(dst_addressing, "address", None))
        except Exception:
            pass

        self.listener_event(
            "zha_send_event",
            action,
            {
                "command": action,
                "gesture": args.gesture,
                "raw": [args.gesture, args.arg1, args.arg2, args.arg3],
                "channel": channel,
            },
        )

(
    QuirkBuilder("IKEA of Sweden", "09BA")
        .replaces(BilresaScenes, endpoint_id=1, cluster_type=ClusterType.Client)
        .add_to_registry()
)
