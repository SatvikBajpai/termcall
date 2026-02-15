"""Networking layer - TCP signaling + UDP streaming."""

import socket
import threading
import struct
import time
from . import protocol


class Connection:
    """Manages TCP (signaling/chat) + UDP (video/audio) connection to a peer."""

    def __init__(self, on_video=None, on_audio=None, on_chat=None, on_control=None):
        self.on_video = on_video      # callback(width, height, rgb_bytes)
        self.on_audio = on_audio      # callback(pcm_bytes)
        self.on_chat = on_chat        # callback(text)
        self.on_control = on_control  # callback(dict)

        self.tcp_sock = None
        self.udp_sock = None
        self.peer_addr = None       # (ip, udp_port) of peer
        self.running = False
        self.connected = False
        self.latency_ms = 0
        self._last_ping = 0

    def host(self, port=9800):
        """Host a call — wait for a peer to connect."""
        # TCP listener
        tcp_server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        tcp_server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        tcp_server.bind(("0.0.0.0", port))
        tcp_server.listen(1)

        # UDP socket
        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.bind(("0.0.0.0", port))
        self.udp_sock.setblocking(False)

        # get local IP for display
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            self.local_ip = s.getsockname()[0]
        except Exception:
            self.local_ip = "127.0.0.1"
        finally:
            s.close()

        self.port = port
        self.tcp_server = tcp_server
        return self.local_ip, port

    def wait_for_peer(self):
        """Block until a peer connects (call after host())."""
        self.tcp_sock, addr = self.tcp_server.accept()
        self.tcp_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        # exchange UDP ports: send ours, receive theirs
        self.tcp_sock.sendall(struct.pack("!H", self.port))
        peer_udp_port_data = self._tcp_recv_exact(2)
        peer_udp_port = struct.unpack("!H", peer_udp_port_data)[0]
        self.peer_addr = (addr[0], peer_udp_port)

        self.connected = True
        self.running = True
        self._start_receivers()

    def join(self, host_ip, port=9800):
        """Join a hosted call."""
        # TCP connect
        self.tcp_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.tcp_sock.connect((host_ip, port))
        self.tcp_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

        # UDP socket — bind to ephemeral port
        self.udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp_sock.bind(("0.0.0.0", 0))
        self.udp_sock.setblocking(False)
        local_udp_port = self.udp_sock.getsockname()[1]

        # exchange UDP ports
        peer_udp_port_data = self._tcp_recv_exact(2)
        peer_udp_port = struct.unpack("!H", peer_udp_port_data)[0]
        self.tcp_sock.sendall(struct.pack("!H", local_udp_port))
        self.peer_addr = (host_ip, peer_udp_port)

        self.connected = True
        self.running = True
        self._start_receivers()

    def send_video(self, frame_rgb, width, height):
        """Send a video frame to peer over UDP."""
        if not self.connected or not self.peer_addr:
            return
        try:
            data = protocol.pack_video_frame(frame_rgb, width, height)
            if len(data) <= protocol.MAX_UDP_PAYLOAD:
                self.udp_sock.sendto(data, self.peer_addr)
            # if too big, skip this frame (lossy is fine for video)
        except (OSError, BrokenPipeError):
            pass

    def send_audio(self, pcm_bytes):
        """Send audio chunk to peer over UDP."""
        if not self.connected or not self.peer_addr:
            return
        try:
            data = protocol.pack_audio_chunk(pcm_bytes)
            if len(data) <= protocol.MAX_UDP_PAYLOAD:
                self.udp_sock.sendto(data, self.peer_addr)
        except (OSError, BrokenPipeError):
            pass

    def send_chat(self, text):
        """Send a chat message over TCP."""
        if not self.connected:
            return
        try:
            data = protocol.pack_chat(text)
            self._tcp_send(data)
        except (OSError, BrokenPipeError):
            pass

    def send_control(self, key, value):
        """Send a control message over TCP."""
        if not self.connected:
            return
        try:
            data = protocol.pack_control(key, value)
            self._tcp_send(data)
        except (OSError, BrokenPipeError):
            pass

    def ping(self):
        """Send a ping to measure latency."""
        if not self.connected:
            return
        try:
            self._last_ping = time.time()
            self._tcp_send(protocol.pack_ping())
        except (OSError, BrokenPipeError):
            pass

    def close(self):
        """Shut everything down."""
        self.running = False
        self.connected = False
        for s in [self.tcp_sock, self.udp_sock]:
            if s:
                try:
                    s.close()
                except Exception:
                    pass

    # ── internal ───────────────────────────────────────

    def _tcp_send(self, data):
        """Send length-prefixed data over TCP."""
        length = struct.pack("!I", len(data))
        self.tcp_sock.sendall(length + data)

    def _tcp_recv_exact(self, n):
        """Read exactly n bytes from TCP."""
        buf = b""
        while len(buf) < n:
            chunk = self.tcp_sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("peer disconnected")
            buf += chunk
        return buf

    def _start_receivers(self):
        """Start TCP and UDP receiver threads."""
        threading.Thread(target=self._tcp_receiver, daemon=True).start()
        threading.Thread(target=self._udp_receiver, daemon=True).start()
        threading.Thread(target=self._ping_loop, daemon=True).start()

    def _tcp_receiver(self):
        """Receive TCP messages (chat, control, ping/pong)."""
        while self.running:
            try:
                len_data = self._tcp_recv_exact(4)
                msg_len = struct.unpack("!I", len_data)[0]
                msg_data = self._tcp_recv_exact(msg_len)

                hdr = protocol.unpack_header(msg_data)
                if not hdr:
                    continue
                msg_type, ts, payload_len = hdr
                payload = msg_data[protocol.HEADER_SIZE:]

                if msg_type == protocol.MSG_CHAT and self.on_chat:
                    self.on_chat(protocol.unpack_chat(payload))
                elif msg_type == protocol.MSG_CONTROL and self.on_control:
                    self.on_control(protocol.unpack_control(payload))
                elif msg_type == protocol.MSG_PING:
                    self._tcp_send(protocol.pack_pong())
                elif msg_type == protocol.MSG_PONG:
                    if self._last_ping > 0:
                        self.latency_ms = (time.time() - self._last_ping) * 1000
                        self._last_ping = 0

            except (ConnectionError, OSError):
                self.connected = False
                break

    def _udp_receiver(self):
        """Receive UDP messages (video frames, audio)."""
        while self.running:
            try:
                data, addr = self.udp_sock.recvfrom(65536)
                hdr = protocol.unpack_header(data)
                if not hdr:
                    continue
                msg_type, ts, payload_len = hdr
                payload = data[protocol.HEADER_SIZE:]

                if msg_type == protocol.MSG_VIDEO_FRAME and self.on_video:
                    w, h, rgb = protocol.unpack_video_frame(payload)
                    self.on_video(w, h, rgb)
                elif msg_type == protocol.MSG_AUDIO_CHUNK and self.on_audio:
                    pcm = protocol.unpack_audio_chunk(payload)
                    self.on_audio(pcm)

            except BlockingIOError:
                time.sleep(0.005)
            except (OSError, zlib.error):
                continue

    def _ping_loop(self):
        """Ping every 2 seconds."""
        while self.running:
            self.ping()
            time.sleep(2)
