import asyncio
import os
import struct
import time
from typing import Awaitable, Callable, Optional

from .auth import compute_client_hmac, verify_server_hmac
from .constants import (
    AUTH_METHOD_HMAC_SHA256,
    AUTH_METHOD_LOCAL_PEER,
    EGCP_VERSION,
    FLAG_ERROR,
    MSG_AUTH_ERR,
    MSG_AUTH_OK,
    MSG_CLIENT_AUTH,
    MSG_GOODBYE,
    MSG_PING,
    MSG_PONG,
    MSG_RPC_RESPONSE,
    MSG_SERVER_HELLO,
)
from .frame import Frame, FrameReader, encode_frame
from .messages import AuthOk, ClientAuth, ErrorPayload, ServerHello

FrameCallback = Callable[[Frame], Awaitable[None]]


class EgcpRpcError(RuntimeError):
    def __init__(self, code: int, message: str) -> None:
        super().__init__(f"EGCP error {code}: {message}")
        self.code = code
        self.message = message


class EgcpAuthError(RuntimeError):
    pass


class EgcpClient:
    def __init__(
        self,
        role: int,
        client_id: str,
        secret: Optional[bytes] = None,
        on_frame: Optional[FrameCallback] = None,
    ) -> None:
        self.role = role
        self.client_id = client_id
        self.secret = secret
        self.on_frame = on_frame
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._framer = FrameReader()
        self._next_req_id = 1
        self._pending_rpc: dict[int, asyncio.Future[Frame]] = {}
        self._read_task: Optional[asyncio.Task[None]] = None
        self._closed = asyncio.Event()
        self.session_id: int = 0
        self.proxy_version: str = ""
        self.capabilities: int = 0

    @property
    def is_connected(self) -> bool:
        return self._writer is not None and not self._writer.is_closing() and not self._closed.is_set()

    async def connect_unix(self, socket_path: str, timeout: float = 5.0) -> None:
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(socket_path), timeout=timeout
        )
        await self._handshake(reader, writer, timeout)

    async def _read_one_frame(self, reader: asyncio.StreamReader, timeout: float) -> Frame:
        deadline = time.monotonic() + timeout
        while True:
            frame = self._framer.next_frame()
            if frame is not None:
                return frame
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("EGCP handshake frame timed out")
            chunk = await asyncio.wait_for(reader.read(65536), timeout=rem)
            if not chunk:
                raise ConnectionResetError("EGCP connection closed during handshake")
            self._framer.push_bytes(chunk)

    async def _handshake(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
        timeout: float,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._framer = FrameReader()
        self._closed.clear()

        hello_frame = await self._read_one_frame(reader, timeout)
        if hello_frame.header.msg_type != MSG_SERVER_HELLO:
            await self.close()
            raise EgcpAuthError(f"expected ServerHello, got 0x{hello_frame.header.msg_type:04x}")
        hello = ServerHello.decode(hello_frame.payload)
        if hello.version != EGCP_VERSION:
            await self.close()
            raise EgcpAuthError(f"unsupported server version {hello.version}")
        self.proxy_version = hello.proxy_version

        client_nonce = os.urandom(32)
        if self.secret is not None:
            proof = compute_client_hmac(
                self.secret, self.role, self.client_id, hello.server_nonce, client_nonce
            )
            auth_method = AUTH_METHOD_HMAC_SHA256
        else:
            proof = b""
            auth_method = AUTH_METHOD_LOCAL_PEER
        auth_msg = ClientAuth(
            role=self.role,
            client_id=self.client_id,
            client_nonce=client_nonce,
            auth_method=auth_method,
            proof=proof,
        )
        writer.write(encode_frame(MSG_CLIENT_AUTH, 0, 0, auth_msg.encode()))
        await writer.drain()

        reply = await self._read_one_frame(reader, timeout)
        if reply.header.msg_type == MSG_AUTH_ERR:
            err = ErrorPayload.decode(reply.payload)
            await self.close()
            raise EgcpAuthError(f"authentication rejected ({err.code}): {err.message}")
        if reply.header.msg_type != MSG_AUTH_OK:
            await self.close()
            raise EgcpAuthError(f"expected AuthOk, got 0x{reply.header.msg_type:04x}")
        ok = AuthOk.decode(reply.payload)
        if self.secret is not None and not verify_server_hmac(
            self.secret, ok.session_id, client_nonce, hello.server_nonce, ok.server_proof
        ):
            await self.close()
            raise EgcpAuthError("server authentication proof verification failed")

        self.session_id = ok.session_id
        self.capabilities = ok.capabilities
        self._read_task = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        assert self._reader is not None
        try:
            while True:
                while True:
                    frame = self._framer.next_frame()
                    if frame is None:
                        break
                    await self._handle_frame(frame)
                chunk = await self._reader.read(65536)
                if not chunk:
                    break
                self._framer.push_bytes(chunk)
        except asyncio.CancelledError:
            raise
        except Exception:
            pass
        finally:
            self._closed.set()
            for fut in self._pending_rpc.values():
                if not fut.done():
                    fut.set_exception(ConnectionResetError("EGCP connection closed"))
            self._pending_rpc.clear()

    async def _handle_frame(self, frame: Frame) -> None:
        mtype = frame.header.msg_type
        if mtype == MSG_PING:
            await self.send_frame(MSG_PONG, frame.payload, req_id=frame.header.req_id)
            return
        if mtype == MSG_PONG:
            return
        if mtype == MSG_RPC_RESPONSE:
            fut = self._pending_rpc.pop(frame.header.req_id, None)
            if fut is not None and not fut.done():
                fut.set_result(frame)
            return
        if self.on_frame is not None:
            asyncio.create_task(self._dispatch_callback(frame))

    async def _dispatch_callback(self, frame: Frame) -> None:
        if self.on_frame is not None:
            try:
                await self.on_frame(frame)
            except Exception:
                pass

    async def send_frame(
        self, msg_type: int, payload: bytes = b"", req_id: int = 0, flags: int = 0
    ) -> None:
        if self._writer is None or self._closed.is_set():
            raise ConnectionResetError("EGCP client is not connected")
        self._writer.write(encode_frame(msg_type, flags, req_id, payload))
        await self._writer.drain()

    async def send_ping(self) -> None:
        ts_ms = int(time.time() * 1000)
        await self.send_frame(MSG_PING, struct.pack("<Q", ts_ms), req_id=0)

    async def call_rpc(
        self, msg_type: int, payload: bytes = b"", timeout: float = 5.0
    ) -> bytes:
        req_id = self._next_req_id
        self._next_req_id += 1
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Frame] = loop.create_future()
        self._pending_rpc[req_id] = fut
        try:
            await self.send_frame(msg_type, payload, req_id=req_id)
            resp = await asyncio.wait_for(fut, timeout=timeout)
        finally:
            self._pending_rpc.pop(req_id, None)
        if resp.header.flags & FLAG_ERROR:
            err = ErrorPayload.decode(resp.payload)
            raise EgcpRpcError(err.code, err.message)
        return resp.payload

    async def wait_closed(self) -> None:
        await self._closed.wait()

    async def close(self, reason: str = "") -> None:
        if self._writer is not None and not self._writer.is_closing():
            try:
                if reason:
                    from .messages import encode_str_payload

                    self._writer.write(encode_frame(MSG_GOODBYE, 0, 0, encode_str_payload(reason)))
                self._writer.close()
                await self._writer.wait_closed()
            except Exception:
                pass
        if self._read_task is not None and not self._read_task.done():
            self._read_task.cancel()
            try:
                await self._read_task
            except BaseException:
                pass
        self._closed.set()
        self._writer = None
        self._reader = None
