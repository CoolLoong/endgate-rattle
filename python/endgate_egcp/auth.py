import hashlib
import hmac
import struct


def build_client_auth_transcript(
    role: int,
    client_id: str,
    server_nonce: bytes,
    client_nonce: bytes,
) -> bytes:
    if len(server_nonce) != 32 or len(client_nonce) != 32:
        raise ValueError("nonces must be 32 bytes")
    id_bytes = client_id.encode("utf-8")
    return (
        b"egcp-v1-client"
        + struct.pack("<BI", role & 0xFF, len(id_bytes))
        + id_bytes
        + server_nonce
        + client_nonce
    )


def compute_client_hmac(
    secret: bytes,
    role: int,
    client_id: str,
    server_nonce: bytes,
    client_nonce: bytes,
) -> bytes:
    transcript = build_client_auth_transcript(role, client_id, server_nonce, client_nonce)
    return hmac.new(secret, transcript, hashlib.sha256).digest()


def verify_client_hmac(
    secret: bytes,
    role: int,
    client_id: str,
    server_nonce: bytes,
    client_nonce: bytes,
    proof: bytes,
) -> bool:
    if len(proof) != 32:
        return False
    expected = compute_client_hmac(secret, role, client_id, server_nonce, client_nonce)
    return hmac.compare_digest(expected, proof)


def build_server_auth_transcript(
    session_id: int,
    client_nonce: bytes,
    server_nonce: bytes,
) -> bytes:
    if len(client_nonce) != 32 or len(server_nonce) != 32:
        raise ValueError("nonces must be 32 bytes")
    return b"egcp-v1-server" + struct.pack("<Q", session_id) + client_nonce + server_nonce


def compute_server_hmac(
    secret: bytes,
    session_id: int,
    client_nonce: bytes,
    server_nonce: bytes,
) -> bytes:
    transcript = build_server_auth_transcript(session_id, client_nonce, server_nonce)
    return hmac.new(secret, transcript, hashlib.sha256).digest()


def verify_server_hmac(
    secret: bytes,
    session_id: int,
    client_nonce: bytes,
    server_nonce: bytes,
    proof: bytes,
) -> bool:
    if len(proof) != 32:
        return False
    expected = compute_server_hmac(secret, session_id, client_nonce, server_nonce)
    return hmac.compare_digest(expected, proof)
