"""Wire protocol for termcall - frame and message serialization over TCP/UDP."""

import struct
import zlib
import json
import time

# message types
MSG_VIDEO_FRAME = 0x01
MSG_AUDIO_CHUNK = 0x02
MSG_CHAT = 0x03
MSG_CONTROL = 0x04  # mic/cam toggle, filters, etc.
MSG_PING = 0x05
MSG_PONG = 0x06

# header: type(1) + timestamp(8) + payload_len(4) = 13 bytes
HEADER_FMT = "!BdI"
HEADER_SIZE = struct.calcsize(HEADER_FMT)

# max UDP payload
MAX_UDP_PAYLOAD = 60000


def pack_message(msg_type, payload_bytes):
    """Pack a message with header."""
    ts = time.time()
    header = struct.pack(HEADER_FMT, msg_type, ts, len(payload_bytes))
    return header + payload_bytes


def unpack_header(data):
    """Unpack message header, return (msg_type, timestamp, payload_len)."""
    if len(data) < HEADER_SIZE:
        return None
    return struct.unpack(HEADER_FMT, data[:HEADER_SIZE])


def pack_video_frame(frame_rgb, width, height):
    """Compress and pack a video frame (raw RGB bytes)."""
    raw = frame_rgb.tobytes()
    compressed = zlib.compress(raw, level=1)  # fast compression
    meta = struct.pack("!HH", width, height)
    return pack_message(MSG_VIDEO_FRAME, meta + compressed)


def unpack_video_frame(payload):
    """Unpack a video frame → (width, height, rgb_bytes)."""
    w, h = struct.unpack("!HH", payload[:4])
    rgb_bytes = zlib.decompress(payload[4:])
    return w, h, rgb_bytes


def pack_audio_chunk(pcm_bytes):
    """Pack an audio chunk."""
    compressed = zlib.compress(pcm_bytes, level=1)
    return pack_message(MSG_AUDIO_CHUNK, compressed)


def unpack_audio_chunk(payload):
    """Unpack audio chunk → pcm bytes."""
    return zlib.decompress(payload)


def pack_chat(text):
    """Pack a chat message."""
    return pack_message(MSG_CHAT, text.encode("utf-8"))


def unpack_chat(payload):
    """Unpack chat → string."""
    return payload.decode("utf-8")


def pack_control(key, value):
    """Pack a control message (json)."""
    data = json.dumps({key: value}).encode("utf-8")
    return pack_message(MSG_CONTROL, data)


def unpack_control(payload):
    """Unpack control → dict."""
    return json.loads(payload.decode("utf-8"))


def pack_ping():
    return pack_message(MSG_PING, b"")


def pack_pong():
    return pack_message(MSG_PONG, b"")
