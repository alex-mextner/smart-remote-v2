"""Load through ZHA's custom_quirks_path before pairing the prototype."""

import zigpy.types as t
from zigpy.zcl import foundation
from zigpy.zcl.foundation import BaseCommandDefs, ZCLCommandDef
from zhaquirks import CustomCluster
from zhaquirks.builder import QuirkBuilder


class SmartRemoteCluster(CustomCluster):
    cluster_id = 0xFC31
    ep_attribute = "smart_remote_v2"

    class ServerCommandDefs(BaseCommandDefs):
        control = ZCLCommandDef(
            id=0x01, schema={"payload": t.LVBytes}, manufacturer_code=None
        )
        manifest = ZCLCommandDef(
            id=0x02, schema={"payload": t.LVBytes}, manufacturer_code=None
        )
        status_text = ZCLCommandDef(
            id=0x04, schema={"payload": t.LVBytes}, manufacturer_code=None
        )

    class ClientCommandDefs(BaseCommandDefs):
        intent = ZCLCommandDef(
            id=0x00, schema={"payload": t.LVBytes}, manufacturer_code=None
        )
        pose = ZCLCommandDef(
            id=0x03, schema={"payload": t.LVBytes}, manufacturer_code=None
        )

    def handle_cluster_request(self, hdr, args, *, dst_addressing=None):
        if hdr.direction != foundation.Direction.Server_to_Client:
            return
        if hdr.command_id not in (0, 3):
            return
        raw = bytes(args.payload)
        if len(raw) != (28 if hdr.command_id == 0 else 31):
            return
        self.listener_event(
            "zha_send_event",
            "smart_remote_intent" if hdr.command_id == 0 else "smart_remote_pose",
            {"payload": raw.hex()},
        )


QuirkBuilder("Ultra DIY", "SmartRemoteV2").replaces(
    SmartRemoteCluster, endpoint_id=1
).add_to_registry()
