"""ZHA quirk for the IKEA BILRESA scroll wheel (model 09BA).

It adds:

1. Double and triple press. IKEA sends them as a manufacturer-specific
   command (0x07) on the Scenes cluster (0x0005), which stock ZHA drops.

2. The selected channel (1-3) for every gesture. The remote does not put
   the channel into the payload. It sends each command to a different
   group address instead:
       channel 1 -> 0x549A, channel 2 -> 0x549B, channel 3 -> 0x549C
   zigpy doesn't pass the destination address to the cluster handlers,
   so a custom device class records it in packet_received() before
   zigpy dispatches the packet to the cluster.

Every gesture fires an extra zha_event. The standard ZHA events (on,
off, move_to_level_with_on_off, ...) are left untouched.

  command          args
  single_press     channel, group, state (on / off / toggle)
  double_press     channel, group, gesture, raw
  triple_press     channel, group, gesture, raw
  scroll           channel, group, level, transition_time, zcl_command

Arguments are:

  channel      None if the group address is unknown
  group        always contains the raw destination group
"""

from __future__ import annotations

import zigpy.types as t
from zigpy.zcl import ClusterType, foundation
from zigpy.zcl.clusters.general import LevelControl, OnOff, Scenes

try:
    from zhaquirks.builder import QuirkBuilder
    from zhaquirks.clusters import CustomCluster
    from zhaquirks.device import CustomZigpyDevice
except ImportError:
    from zigpy.quirks import CustomCluster
    from zigpy.quirks.v2 import CustomDeviceV2 as CustomZigpyDevice
    from zigpy.quirks.v2 import QuirkBuilder

# Event names
SINGLE_PRESS = "single_press"
DOUBLE_PRESS = "double_press"
TRIPLE_PRESS = "triple_press"
SCROLL = "scroll"

# Payload byte 0 of command 0x07 -> gesture
GESTURES = {
    0x00: DOUBLE_PRESS,
    0x01: TRIPLE_PRESS,
}

# Destination group -> channel
CHANNELS = {
    0x549A: 1,
    0x549B: 2,
    0x549C: 3,
}

# Device triggers for the automation editor
TRIGGER_TYPES = {
    SINGLE_PRESS: "remote_button_short_press",
    DOUBLE_PRESS: "remote_button_double_press",
    TRIPLE_PRESS: "remote_button_triple_press",
    SCROLL: "remote_scroll",
}

class BilresaDevice(CustomZigpyDevice):
    """Records destination group of packet currently being handled."""

    current_group: int | None = None

    def packet_received(self, packet: t.ZigbeePacket) -> None:
        dst = packet.dst
        if dst is not None and dst.addr_mode == t.AddrMode.Group:
            self.current_group = int(dst.address)
        else:
            self.current_group = None
        try:
            super().packet_received(packet)
        finally:
            self.current_group = None

class ChannelMixin:
    """Helpers shared by the BILRESA clusters."""

    def channel_args(self) -> dict:
        group = getattr(self.endpoint.device, "current_group", None)
        return {
            "channel": CHANNELS.get(group),
            "group": group,
        }

    def send_gesture(self, gesture: str, extra: dict) -> None:
        args = {
            "command": gesture,
            **self.channel_args(),
            **extra,
        }
        self.debug("BILRESA gesture: %s", args)
        self.listener_event("zha_send_event", gesture, args)

class BilresaScenes(ChannelMixin, CustomCluster, Scenes):
    """Turn IKEA multipress command into double/triple press events."""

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

    def handle_cluster_request(self, hdr, args, *pargs, **kwargs):
        if hdr.command_id != 0x07:
            return super().handle_cluster_request(
                hdr, args, *pargs, **kwargs)

        self.send_gesture(
            GESTURES.get(args.gesture, f"press_{args.gesture:#04x}"),
            {
                "gesture": int(args.gesture),
                "raw": [
                    int(args.gesture),
                    int(args.arg1),
                    int(args.arg2),
                    int(args.arg3),
                ],
            },
        )

class BilresaOnOff(ChannelMixin, CustomCluster, OnOff):
    """Add single_press event with the channel."""

    def handle_cluster_request(self, hdr, args, *pargs, **kwargs):
        command = self.server_commands.get(hdr.command_id)
        if command is not None:
            self.send_gesture(SINGLE_PRESS, { "state": command.name })
        return super().handle_cluster_request(
            hdr, args, *pargs, **kwargs)

def None_or_int(val):
    return None if val is None else int(val)

class BilresaLevelControl(ChannelMixin, CustomCluster, LevelControl):
    """Add scroll event with the channel."""

    def handle_cluster_request(self, hdr, args, *pargs, **kwargs):
        command = self.server_commands.get(hdr.command_id)
        if command is not None:
            params = args.as_dict() if hasattr(args, "as_dict") else {}
            level = params.get("level")
            transition = params.get("transition_time")
            self.send_gesture(
                SCROLL,
                {
                    "level": None_or_int(level),
                    "transition_time": None_or_int(transition),
                    "zcl_command": command.name,
                },
            )
        return super().handle_cluster_request(
            hdr, args, *pargs, **kwargs)

( QuirkBuilder("IKEA of Sweden", "09BA")
      .device_class(BilresaDevice)
      .replace_cluster_occurrences(
          BilresaScenes, replace_server_instances=False)
      .replace_cluster_occurrences(
          BilresaOnOff, replace_server_instances=False)
      .replace_cluster_occurrences(
          BilresaLevelControl, replace_server_instances=False)
      .device_automation_triggers({
          (trigger_type, f"channel_{channel}"): {
              "command": command,
              "args": { "channel": channel },
          }
          for command, trigger_type in TRIGGER_TYPES.items()
          for channel in CHANNELS.values()
      })
      .add_to_registry() )
