"""Zero-dependency RFC 6455 Binary WebSocket Client for SeaWander LiveStream v1.0.

Connects persistently over `wss://sv41.dreamingengineer.com/nefon/v1/seawander/stream`
(or `ws://127.0.0.1:8081/v1/seawander/stream` locally) using the EXACT SAME single
endpoint URL and `NEFON_API_KEY` resolved by `seawander.dsh_config`.

Features:
  - TCP_NODELAY (disables Nagle 40ms buffering!)
  - Full-duplex binary wire framing:
      [0x01] ClientFrame  -> 4B big-endian hdr_len + UTF-8 JSON header + raw JPEG/PNG/RGB24 bytes
      [0x02] ClientCancel -> instant <1ms barge-in abort of in-flight inference!
      [0x03] ClientReset  -> reset Delta-ViT keyframe & Causal KV Tube
      [0x04] ClientPing   -> keepalive RTT probe
  - Automatic HTTP `/v1/seawander/step` binary octet-stream fallback if WS upgrade is blocked.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import time
import urllib.parse
import urllib.request
from typing import Any


FRAME_CLIENT_FRAME      = 0x01
FRAME_CLIENT_CANCEL     = 0x02
FRAME_CLIENT_RESET      = 0x03
FRAME_CLIENT_PING       = 0x04
FRAME_CLIENT_PRE_ENCODE = 0x05
FRAME_CLIENT_INGEST     = 0x06
FRAME_SERVER_ACTION     = 0x81
FRAME_SERVER_ACK        = 0x82
FRAME_SERVER_ERROR      = 0x83
FRAME_SERVER_PONG       = 0x84

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def derive_ws_url(base_url: str) -> str:
    """Map Nefon HTTP(S) base_url -> exact SeaWander LiveStream WebSocket URL.

    Examples:
      - https://sv41.dreamingengineer.com/nefon       -> wss://sv41.dreamingengineer.com/nefon/v1/seawander/stream
      - http://127.0.0.1:9120/nefon                   -> ws://127.0.0.1:9120/nefon/v1/seawander/stream
      - http://127.0.0.1:8080                         -> ws://127.0.0.1:8081/v1/seawander/stream
      - ws://... or wss://...                         -> kept as-is
    """
    u = base_url.strip().rstrip("/")
    if u.startswith("ws://") or u.startswith("wss://"):
        return u if u.endswith("/seawander/stream") else f"{u}/v1/seawander/stream"
    parsed = urllib.parse.urlparse(u)
    scheme = "wss" if parsed.scheme == "https" else "ws"
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        path = path[:-3]
    # Direct connection to nefon-serve (:8080) without ingress proxy -> WS lives on port+1 (:8081)
    if scheme == "ws" and port == 8080 and path == "":
        port = 8081
    netloc = f"{host}:{port}" if port else host
    return f"{scheme}://{netloc}{path}/v1/seawander/stream"


class SeaWanderStreamClient:
    """Persistent full-duplex binary WebSocket client with <1ms cancel barge-in."""

    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout_s: float = 30.0,
        allow_http_fallback: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.ws_url = derive_ws_url(self.base_url)
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.allow_http_fallback = allow_http_fallback

        self._sock: socket.socket | ssl.SSLSocket | None = None
        self._send_mtx = threading.Lock()
        self._recv_mtx = threading.Lock()
        self._connected = False
        self._use_http_fallback = False

    @property
    def connected(self) -> bool:
        return self._connected

    def connect(self) -> bool:
        self.close()
        parsed = urllib.parse.urlparse(self.ws_url)
        is_tls = parsed.scheme == "wss"
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or (443 if is_tls else 80)
        path = parsed.path or "/v1/seawander/stream"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        try:
            raw_sock = socket.create_connection((host, port), timeout=min(10.0, self.timeout_s))
            raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            raw_sock.settimeout(self.timeout_s)
            if is_tls:
                ctx = ssl.create_default_context()
                sock: socket.socket | ssl.SSLSocket = ctx.wrap_socket(raw_sock, server_hostname=host)
            else:
                sock = raw_sock

            key_b64 = base64.b64encode(os.urandom(16)).decode("ascii")
            hdrs = [
                f"GET {path} HTTP/1.1",
                f"Host: {host}:{port}" if parsed.port else f"Host: {host}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {key_b64}",
                "Sec-WebSocket-Version: 13",
                "User-Agent: seawander/1.0",
            ]
            if self.api_key:
                hdrs.append(f"Authorization: Bearer {self.api_key}")
            req_bytes = ("\r\n".join(hdrs) + "\r\n\r\n").encode("utf-8")
            sock.sendall(req_bytes)

            resp = b""
            while b"\r\n\r\n" not in resp and len(resp) < 16384:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("WebSocket server closed during handshake")
                resp += chunk
            head_str = resp.split(b"\r\n\r\n", 1)[0].decode("latin1")
            first_line = head_str.splitlines()[0] if head_str else ""
            if "101" not in first_line:
                sock.close()
                raise ConnectionError(f"WebSocket handshake failed: {first_line}")
            expected_accept = base64.b64encode(
                hashlib.sha1((key_b64 + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            if expected_accept not in head_str:
                sock.close()
                raise ConnectionError("Invalid Sec-WebSocket-Accept header")

            self._sock = sock
            self._connected = True
            self._use_http_fallback = False
            return True
        except Exception:
            self._connected = False
            if self.allow_http_fallback:
                self._use_http_fallback = True
                return False
            raise

    def close(self) -> None:
        self._connected = False
        if self._sock is not None:
            try:
                self._send_ws_raw(0x08, b"")
            except Exception:
                pass
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None

    def _send_ws_raw(self, opcode: int, payload: bytes) -> None:
        if self._sock is None:
            raise ConnectionError("WebSocket not connected")
        n = len(payload)
        mask = os.urandom(4)
        hdr = bytearray()
        hdr.append(0x80 | (opcode & 0x0F))
        if n < 126:
            hdr.append(0x80 | n)
        elif n <= 65535:
            hdr.append(0x80 | 126)
            hdr.extend(struct.pack("!H", n))
        else:
            hdr.append(0x80 | 127)
            hdr.extend(struct.pack("!Q", n))
        hdr.extend(mask)

        # Fast vectorized XOR masking via NumPy when large, pure bytes when small
        if n >= 2048:
            import numpy as np
            arr = np.frombuffer(payload, dtype=np.uint8)
            m = np.frombuffer(mask, dtype=np.uint8)
            pad = (-n) % 4
            if pad:
                arr_p = np.concatenate([arr, np.zeros(pad, dtype=np.uint8)])
                masked = np.bitwise_xor(arr_p.reshape(-1, 4), m).reshape(-1)[:n].tobytes()
            else:
                masked = np.bitwise_xor(arr.reshape(-1, 4), m).reshape(-1).tobytes()
        else:
            masked = bytes(payload[i] ^ mask[i & 3] for i in range(n))

        with self._send_mtx:
            self._sock.sendall(bytes(hdr) + masked)

    def _recv_exact(self, n: int) -> bytes:
        assert self._sock is not None
        out = bytearray()
        while len(out) < n:
            chunk = self._sock.recv(n - len(out))
            if not chunk:
                raise ConnectionError("WebSocket closed by peer")
            out.extend(chunk)
        return bytes(out)

    def _recv_ws_message(self) -> tuple[int, bytes]:
        with self._recv_mtx:
            while True:
                h2 = self._recv_exact(2)
                opcode = h2[0] & 0x0F
                masked = (h2[1] & 0x80) != 0
                plen = h2[1] & 0x7F
                if plen == 126:
                    plen = struct.unpack("!H", self._recv_exact(2))[0]
                elif plen == 127:
                    plen = struct.unpack("!Q", self._recv_exact(8))[0]
                mask = self._recv_exact(4) if masked else b""
                data = self._recv_exact(plen) if plen > 0 else b""
                if masked and plen > 0:
                    data = bytes(data[i] ^ mask[i & 3] for i in range(plen))
                if opcode == 0x09:  # Ping
                    self._send_ws_raw(0x0A, data)
                    continue
                if opcode == 0x0A:  # Pong
                    continue
                if opcode == 0x08:  # Close
                    self._connected = False
                    raise ConnectionError("WebSocket close frame received")
                return opcode, data

    def send_cancel(self) -> None:
        """Send 1-byte full-duplex barge-in CANCEL frame (<1ms)."""
        if self._connected and self._sock is not None:
            try:
                self._send_ws_raw(0x02, bytes([FRAME_CLIENT_CANCEL]))
            except Exception:
                pass

    def reset_session(self, session_id: str = "") -> dict[str, Any]:
        if self._connected and self._sock is not None:
            body = json.dumps({"session_id": session_id}).encode("utf-8")
            self._send_ws_raw(0x02, bytes([FRAME_CLIENT_RESET]) + body)
            _, data = self._recv_ws_message()
            if len(data) > 1:
                return json.loads(data[1:].decode("utf-8"))
            return {"ok": True}
        url = f"{self.base_url}/v1/seawander/reset"
        headers = {"Content-Type": "application/json", "User-Agent": "seawander/1.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=json.dumps({"session_id": session_id}).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def ping_ms(self) -> float:
        t0 = time.perf_counter()
        if not self._connected:
            self.connect()
        if self._connected:
            self._send_ws_raw(0x02, bytes([FRAME_CLIENT_PING]) + b"ok")
            _, _ = self._recv_ws_message()
            return (time.perf_counter() - t0) * 1000.0
        return -1.0

    def ping(self) -> float:
        return self.ping_ms()

    def pre_encode_frame(self, header: dict[str, Any], image_bytes: bytes) -> dict[str, Any]:
        """SH-3 Overlapped Background Vision Pre-Encode ([0x05]): runs nvJPEG + Delta-ViT while motor is busy!"""
        if not self._connected or self._sock is None:
            return {"ok": False, "reason": "not_connected"}
        hdr_bytes = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        pkt = bytes([FRAME_CLIENT_PRE_ENCODE]) + struct.pack("!I", len(hdr_bytes)) + hdr_bytes + image_bytes
        self._send_ws_raw(0x02, pkt)
        _, resp_bytes = self._recv_ws_message()
        if len(resp_bytes) > 1:
            return json.loads(resp_bytes[1:].decode("utf-8"))
        return {"ok": True}

    def ingest_frame(self, header: dict[str, Any], image_bytes: bytes) -> dict[str, Any]:
        """Level-2 24 FPS Continuous Spatial Velocity Bank Ingest ([0x06]): runs outside gen_mtx_ (~8-14ms/frame!)."""
        hdr_bytes = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if self._connected and self._sock is not None:
            pkt = bytes([FRAME_CLIENT_INGEST]) + struct.pack("!I", len(hdr_bytes)) + hdr_bytes + image_bytes
            self._send_ws_raw(0x02, pkt)
            _, resp_bytes = self._recv_ws_message()
            if len(resp_bytes) > 1:
                return json.loads(resp_bytes[1:].decode("utf-8"))
            return {"ok": True}
        # Binary octet-stream HTTP fallback to /v1/seawander/video/ingest
        url = f"{self.base_url}/v1/seawander/video/ingest"
        body = struct.pack("!I", len(hdr_bytes)) + hdr_bytes + image_bytes
        headers = {"Content-Type": "application/octet-stream", "User-Agent": "seawander/1.1"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def step_frame(
        self,
        header: dict[str, Any],
        image_bytes: bytes,
    ) -> dict[str, Any]:
        """Send 1 live video frame (header JSON + raw JPEG/PNG/RGB24) and return parsed action JSON."""
        hdr_bytes = json.dumps(header, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        t0 = time.perf_counter()

        if not self._connected and not self._use_http_fallback:
            self.connect()

        if self._connected:
            try:
                pkt = bytes([FRAME_CLIENT_FRAME]) + struct.pack("!I", len(hdr_bytes)) + hdr_bytes + image_bytes
                self._send_ws_raw(0x02, pkt)
                while True:
                    _, resp_bytes = self._recv_ws_message()
                    if not resp_bytes:
                        continue
                    ftype = resp_bytes[0]
                    if ftype in (FRAME_SERVER_ACTION, FRAME_SERVER_ERROR):
                        out = json.loads(resp_bytes[1:].decode("utf-8"))
                        out["client_rtt_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
                        out["transport"] = "ws"
                        return out
                    if ftype == FRAME_SERVER_ACK:
                        # Ack from an earlier cancel/reset; keep waiting for action or return cancelled
                        ack = json.loads(resp_bytes[1:].decode("utf-8"))
                        if ack.get("event") == "cancelled":
                            return {"status": "cancelled", "transport": "ws", "client_rtt_ms": round((time.perf_counter() - t0) * 1000.0, 2)}
            except Exception:
                self._connected = False
                if not self.allow_http_fallback:
                    raise

        # Binary octet-stream HTTP fallback (same wire payload minus 1-byte WS frame type!)
        url = f"{self.base_url}/v1/seawander/step"
        body = struct.pack("!I", len(hdr_bytes)) + hdr_bytes + image_bytes
        headers = {"Content-Type": "application/octet-stream", "User-Agent": "seawander/1.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            out = json.loads(resp.read().decode("utf-8"))
            out["client_rtt_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            out["transport"] = "http"
            return out

    def decide(
        self,
        messages: list[dict[str, Any]],
        candidates: list[str],
        temperature: float = 1.0,
        entropy_threshold: float = 0.78,
    ) -> dict[str, Any]:
        """Call Nefon's native 1-pass Jev exact-logit /v1/decide endpoint (0 decode steps!)."""
        url = f"{self.base_url}/v1/decide"
        payload = {
            "model": "deepseek-v4.1-flash",
            "messages": messages,
            "candidates": candidates,
            "temperature": temperature,
            "entropy_threshold": entropy_threshold,
        }
        headers = {"Content-Type": "application/json", "User-Agent": "seawander/1.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
            return json.loads(resp.read().decode("utf-8"))
