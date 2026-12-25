import sys
from typing import Any

from .types import fmt_int_lit


def emit_consts_rt(irs: list[dict[str, Any]]) -> str:
    specs: list[tuple[str, str, str, str]] = [
        ("actor_data_reserved_092", "ActorDataIDs", "RESERVED_092", "u32"),
        ("compression_zlib", "PacketCompressionAlgorithm", "ZLIB", "u16"),
        ("compression_snappy", "PacketCompressionAlgorithm", "SNAPPY", "u16"),
        ("compression_none", "PacketCompressionAlgorithm", "NONE", "u16"),
        ("respawn_searching", "PlayerRespawnState", "SEARCHING_FOR_SPAWN", "u8"),
        ("respawn_ready_server", "PlayerRespawnState", "READY_TO_SPAWN", "u8"),
        ("respawn_ready_client", "PlayerRespawnState", "CLIENT_READY_TO_SPAWN", "u8"),
        ("boss_event_add", "BossEventUpdateType", "ADD", "u8"),
        ("boss_event_remove", "BossEventUpdateType", "REMOVE", "u8"),
        ("player_action_respawn", "PlayerActionType", "RESPAWN", "i32"),
        ("actor_link_none", "ActorLinkType", "NONE", "u8"),
        ("mob_effect_remove", "MobEffectPacket.Event", "REMOVE", "u8"),
        ("spawn_pos_player_respawn", "SpawnPositionType", "PLAYER_RESPAWN", "i32"),
        ("container_type_inventory", "ContainerType", "INVENTORY", "i8"),
        ("game_type_default", "GameType", "DEFAULT", "i32"),
        ("text_type_chat", "TextPacketType", "CHAT", "u8"),
        ("play_status_login_success", "PlayStatus", "LOGIN_SUCCESS", "i32"),
        ("play_status_failed_client", "PlayStatus", "LOGIN_FAILED_CLIENT_OLD", "i32"),
        ("play_status_failed_server", "PlayStatus", "LOGIN_FAILED_SERVER_OLD", "i32"),
        ("play_status_player_spawn", "PlayStatus", "PLAYER_SPAWN", "i32"),
        ("play_status_failed_invalid_tenant", "PlayStatus", "LOGIN_FAILED_INVALID_TENANT", "i32"),
        ("play_status_failed_edu_to_vanilla", "PlayStatus", "LOGIN_FAILED_EDITION_MISMATCH_EDU_TO_VANILLA", "i32"),
        ("play_status_failed_vanilla_to_edu", "PlayStatus", "LOGIN_FAILED_EDITION_MISMATCH_VANILLA_TO_EDU", "i32"),
        ("play_status_failed_full_sub_client", "PlayStatus", "LOGIN_FAILED_SERVER_FULL_SUB_CLIENT", "i32"),
        ("play_status_failed_editor_to_vanilla", "PlayStatus", "LOGIN_FAILED_EDITOR_MISMATCH_EDITOR_TO_VANILLA", "i32"),
        ("play_status_failed_vanilla_to_editor", "PlayStatus", "LOGIN_FAILED_EDITOR_MISMATCH_VANILLA_TO_EDITOR", "i32"),
        ("disconnect_reason_unknown", "DisconnectFailReason", "UNKNOWN", "i32"),
        ("disconnect_reason_not_authenticated", "DisconnectFailReason", "NOT_AUTHENTICATED", "i32"),
        ("disconnect_reason_unexpected_packet", "DisconnectFailReason", "UNEXPECTED_PACKET", "i32"),
        ("disconnect_reason_login_packet_no_cert", "DisconnectFailReason", "LOGIN_PACKET_NO_CERT", "i32"),
        ("disconnect_reason_discovery_mismatch", "DisconnectFailReason", "DISCOVERY_ENVIRONMENT_MISMATCH", "i32"),
        ("disconnect_reason_host_without_keys", "DisconnectFailReason", "HOST_WITHOUT_KEYS", "i32"),
        ("disconnect_reason_invalid_name", "DisconnectFailReason", "INVALID_NAME", "i32"),
        ("disconnect_reason_expired_token", "DisconnectFailReason", "EXPIRED_TOKEN", "i32"),
        ("disconnect_reason_kicked", "DisconnectFailReason", "KICKED", "i32"),
        ("disconnect_reason_disconnected", "DisconnectFailReason", "DISCONNECTED", "i32"),
        ("disconnect_reason_bad_packet", "DisconnectFailReason", "BAD_PACKET", "i32"),
        ("disconnect_reason_outdated_client", "DisconnectFailReason", "OUTDATED_CLIENT", "i32"),
        ("disconnect_reason_outdated_server", "DisconnectFailReason", "OUTDATED_SERVER", "i32"),
        ("disconnect_reason_server_full", "DisconnectFailReason", "SERVER_FULL", "i32"),
        ("disconnect_reason_logged_in_other", "DisconnectFailReason", "LOGGED_IN_OTHER_LOCATION", "i32"),
    ]
    lines = ["use crate::version::ProtocolVersion;", ""]
    for fn_name, eqname, member, rty in specs:
        vals = []
        for ir in irs:
            if eqname not in ir["enums"] or member not in ir["enums"][eqname]["members"]:
                sys.stderr.write(f"gate error: v{ir['protocol']} missing enum {eqname}.{member}\n")
                sys.exit(3)
            vals.append((ir["protocol"], ir["enums"][eqname]["members"][member]))
        unique = {v for _, v in vals}
        if len(unique) == 1:
            v0 = next(iter(unique))
            lines.append(f"pub const fn {fn_name}(_v: ProtocolVersion) -> {rty} {{")
            lines.append(f"    {fmt_int_lit(v0, rty)}")
            lines.append("}")
        else:
            lines.append(f"pub const fn {fn_name}(v: ProtocolVersion) -> {rty} {{")
            lines.append("    match v {")
            for proto, num in vals:
                lines.append(f"        ProtocolVersion::V{proto} => {fmt_int_lit(num, rty)},")
            lines.append("    }")
            lines.append("}")
    lines.append("")
    return "\n".join(lines)
