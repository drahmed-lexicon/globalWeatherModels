# -*- coding: utf-8 -*-
"""Minimal RFC 6455 TLS WebSocket client using Python's standard library (`ssl` + `socket`)."""

from __future__ import annotations

import base64
import hashlib
import secrets
import socket
import ssl
import struct
from typing import Dict, Optional, Tuple

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OPCODE_CONTINUATION = 0x0
OPCODE_TEXT = 0x1
OPCODE_BINARY = 0x2
OPCODE_CLOSE = 0x8
OPCODE_PING = 0x9
OPCODE_PONG = 0xA


class WebSocketHandshakeError(Exception):
	"""Raised when the HTTP 101 WebSocket upgrade fails (e.g. 403 clock skew or offline)."""

	def __init__(self, message: str, status_code: int = 0, headers: Optional[Dict[str, str]] = None) -> None:
		super().__init__(message)
		self.status_code = status_code
		self.headers: Dict[str, str] = headers or {}


class WebSocketTransportError(Exception):
	"""Raised on socket timeout, EOF, or malformed WebSocket framing."""


class StdlibTLSWebSocket:
	"""Synchronous non-GUI-thread RFC 6455 WebSocket over TLS 1.2/1.3."""

	def __init__(
		self,
		host: str,
		path_and_query: str,
		headers: Dict[str, str],
		port: int = 443,
		connect_timeout: float = 10.0,
		read_timeout: float = 15.0,
	) -> None:
		self.host = host
		self.port = port
		self.path_and_query = path_and_query
		self.headers = dict(headers)
		self.connect_timeout = connect_timeout
		self.read_timeout = read_timeout
		self._sock: Optional[ssl.SSLSocket] = None
		self._rx_buffer = bytearray()

	def connect(self) -> None:
		raw_sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout)
		ctx = ssl.create_default_context()
		tls_sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)
		tls_sock.settimeout(self.read_timeout)
		self._sock = tls_sock

		ws_key = base64.b64encode(secrets.token_bytes(16)).decode("ascii")
		req_lines = [
			f"GET {self.path_and_query} HTTP/1.1",
			f"Host: {self.host}",
			"Upgrade: websocket",
			"Connection: Upgrade",
			f"Sec-WebSocket-Key: {ws_key}",
			"Sec-WebSocket-Version: 13",
		]
		for k, v in self.headers.items():
			if k.lower() not in ("host", "upgrade", "connection", "sec-websocket-key", "sec-websocket-version"):
				req_lines.append(f"{k}: {v}")
		req_lines.append("")
		req_lines.append("")
		tls_sock.sendall("\r\n".join(req_lines).encode("utf-8"))

		# Read HTTP response header block up to \r\n\r\n
		header_buf = bytearray()
		while b"\r\n\r\n" not in header_buf:
			chunk = tls_sock.recv(4096)
			if not chunk:
				self.close()
				raise WebSocketHandshakeError("Connection closed during WebSocket handshake")
			header_buf.extend(chunk)
			if len(header_buf) > 65536:
				self.close()
				raise WebSocketHandshakeError("Oversized HTTP handshake header")

		sep_idx = header_buf.index(b"\r\n\r\n")
		raw_hdr = bytes(header_buf[:sep_idx]).decode("iso-8859-1", errors="replace")
		# Preserve any trailing WebSocket frame bytes already read after \r\n\r\n!
		self._rx_buffer.extend(header_buf[sep_idx + 4 :])

		lines = raw_hdr.split("\r\n")
		status_line = lines[0] if lines else ""
		parts = status_line.split(" ", 2)
		try:
			status_code = int(parts[1]) if len(parts) >= 2 else 0
		except ValueError:
			status_code = 0

		resp_headers: Dict[str, str] = {}
		for line in lines[1:]:
			if ":" in line:
				hk, hv = line.split(":", 1)
				resp_headers[hk.strip().lower()] = hv.strip()

		if status_code != 101:
			self.close()
			raise WebSocketHandshakeError(
				f"WebSocket upgrade rejected with HTTP {status_code}: {status_line}",
				status_code=status_code,
				headers=resp_headers,
			)

		expected_accept = base64.b64encode(
			hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
		).decode("ascii")
		actual_accept = resp_headers.get("sec-websocket-accept", "")
		if actual_accept and actual_accept != expected_accept:
			self.close()
			raise WebSocketHandshakeError("Invalid Sec-WebSocket-Accept header")

	def _read_exact(self, nbytes: int) -> bytes:
		if self._sock is None:
			raise WebSocketTransportError("WebSocket is not connected")
		while len(self._rx_buffer) < nbytes:
			chunk = self._sock.recv(max(4096, nbytes - len(self._rx_buffer)))
			if not chunk:
				raise WebSocketTransportError("Unexpected EOF while reading WebSocket frame")
			self._rx_buffer.extend(chunk)
		out = bytes(self._rx_buffer[:nbytes])
		del self._rx_buffer[:nbytes]
		return out

	def send_frame(self, opcode: int, payload: bytes) -> None:
		if self._sock is None:
			raise WebSocketTransportError("WebSocket is not connected")
		mask_key = secrets.token_bytes(4)
		length = len(payload)
		frame = bytearray()
		frame.append(0x80 | (opcode & 0x0F))

		if length < 126:
			frame.append(0x80 | length)
		elif length <= 0xFFFF:
			frame.append(0x80 | 126)
			frame.extend(struct.pack(">H", length))
		else:
			frame.append(0x80 | 127)
			frame.extend(struct.pack(">Q", length))

		frame.extend(mask_key)
		if length > 0:
			# Fast XOR masking in 4-byte repeats
			mask_rep = (mask_key * ((length // 4) + 1))[:length]
			masked_int = int.from_bytes(payload, "big") ^ int.from_bytes(mask_rep, "big")
			frame.extend(masked_int.to_bytes(length, "big"))

		self._sock.sendall(frame)

	def send_text(self, text: str) -> None:
		self.send_frame(OPCODE_TEXT, text.encode("utf-8"))

	def recv_message(self) -> Tuple[int, bytes]:
		"""Reads a complete (possibly fragmented) WebSocket message; handles PING automatically."""
		msg_opcode: Optional[int] = None
		fragments = bytearray()

		while True:
			hdr2 = self._read_exact(2)
			b0, b1 = hdr2[0], hdr2[1]
			fin = bool(b0 & 0x80)
			opcode = b0 & 0x0F
			masked = bool(b1 & 0x80)
			length = b1 & 0x7F

			if length == 126:
				length = struct.unpack(">H", self._read_exact(2))[0]
			elif length == 127:
				length = struct.unpack(">Q", self._read_exact(8))[0]

			mask_key = self._read_exact(4) if masked else b""
			payload = self._read_exact(length) if length > 0 else b""
			if masked and length > 0:
				mask_rep = (mask_key * ((length // 4) + 1))[:length]
				unmasked_int = int.from_bytes(payload, "big") ^ int.from_bytes(mask_rep, "big")
				payload = unmasked_int.to_bytes(length, "big")

			if opcode == OPCODE_PING:
				try:
					self.send_frame(OPCODE_PONG, payload)
				except Exception:
					pass
				continue
			if opcode == OPCODE_PONG:
				continue
			if opcode == OPCODE_CLOSE:
				return OPCODE_CLOSE, payload

			if opcode != OPCODE_CONTINUATION:
				msg_opcode = opcode
				fragments.clear()
				fragments.extend(payload)
			else:
				fragments.extend(payload)

			if fin and msg_opcode is not None:
				return msg_opcode, bytes(fragments)

	def close(self) -> None:
		sock = self._sock
		self._sock = None
		if sock is not None:
			try:
				sock.close()
			except Exception:
				pass
