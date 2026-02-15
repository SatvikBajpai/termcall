"""termcall — terminal video calls.

Usage:
    python -m termcall host [--port 9800] [--no-audio]
    python -m termcall join <ip> [--port 9800] [--no-audio]
    python -m termcall solo [--no-audio]
"""

import cv2
import numpy as np
import sys
import os
import signal
import time
import argparse
import threading
import tty
import termios
import select

from .renderer import (
    UI, frame_to_ansi_lines, rgb_bytes_to_ansi_lines,
    camera_off_lines, waiting_lines, RESET
)
from .filters import FILTERS
from .network import Connection
from .audio import AudioStream


class TermCall:
    def __init__(self, mode, host_ip=None, port=9800, no_audio=False):
        self.mode = mode          # "host", "join", or "solo"
        self.host_ip = host_ip
        self.port = port
        self.no_audio = no_audio

        # state
        self.running = True
        self.mic_on = True
        self.cam_on = True
        self.filter_idx = 0
        self.connected = False
        self.peer_frame = None     # latest (lines, width, height) from peer
        self._peer_lock = threading.Lock()

        # components
        self.ui = UI()
        self.conn = None
        self.audio = None
        self.cap = None

    def run(self):
        cols, rows = os.get_terminal_size()

        # open webcam
        self.cap = cv2.VideoCapture(0)
        if not self.cap.isOpened():
            print("error: can't open webcam")
            sys.exit(1)

        # setup terminal
        old_settings = termios.tcgetattr(sys.stdin)
        tty.setcbreak(sys.stdin.fileno())
        sys.stdout.write("\033[?25l\033[2J")
        sys.stdout.flush()

        # setup networking
        if self.mode in ("host", "join"):
            self.conn = Connection(
                on_video=self._on_peer_video,
                on_audio=self._on_peer_audio,
                on_chat=self._on_peer_chat,
                on_control=self._on_peer_control,
            )

            if self.mode == "host":
                ip, port = self.conn.host(self.port)
                # show waiting screen while we wait
                threading.Thread(target=self._wait_for_peer, daemon=True).start()
            else:
                threading.Thread(target=self._join_peer, daemon=True).start()

        # setup audio
        if not self.no_audio:
            try:
                self.audio = AudioStream(on_audio_chunk=self._on_local_audio)
                self.audio.start()
            except Exception:
                self.audio = None

        # main render loop
        fps_target = 15
        frame_time = 1.0 / fps_target
        fps_display = 0.0
        start_time = time.time()

        try:
            while self.running:
                t0 = time.time()

                # handle input
                self._handle_input()

                # capture + filter
                ret, frame = self.cap.read()
                if not ret:
                    break

                filter_name, filter_fn = FILTERS[self.filter_idx]
                frame = filter_fn(frame)

                cols, rows = os.get_terminal_size()
                video_w = min(cols - 6, 100)

                # get video lines
                if self.cam_on:
                    video_lines, vw, vh = frame_to_ansi_lines(frame, video_w)

                    # send to peer
                    if self.conn and self.connected:
                        send_w = min(video_w, 80)
                        send_h = int(send_w * (frame.shape[0] / frame.shape[1]) * 0.5)
                        if send_h % 2 != 0:
                            send_h += 1
                        send_h = max(send_h, 2)
                        send_frame = cv2.resize(frame, (send_w, send_h), interpolation=cv2.INTER_AREA)
                        send_rgb = cv2.cvtColor(send_frame, cv2.COLOR_BGR2RGB)
                        self.conn.send_video(send_rgb, send_w, send_h)
                else:
                    cam_h = int(video_w * 0.375)
                    video_lines = camera_off_lines(video_w, max(cam_h, 6))
                    vw = video_w

                # if we have a peer frame, show it as main, self as pip
                display_lines = video_lines
                if self.peer_frame and self.connected:
                    with self._peer_lock:
                        pw, ph, prgb = self.peer_frame
                    try:
                        peer_lines, _, _ = rgb_bytes_to_ansi_lines(prgb, pw, ph)
                        # peer is main view, self is small
                        # resize self to ~30% width for pip
                        pip_w = max(video_w // 3, 20)
                        if self.cam_on:
                            pip_lines, _, _ = frame_to_ansi_lines(frame, pip_w)
                        else:
                            pip_lines = camera_off_lines(pip_w, 4)
                        # use peer as main
                        peer_display, pdw, _ = rgb_bytes_to_ansi_lines(prgb, video_w)
                        display_lines = peer_display
                        # TODO: overlay pip in corner (complex with ANSI)
                    except Exception:
                        pass

                # waiting screen
                if self.mode in ("host", "join") and not self.connected:
                    elapsed_s = time.time() - start_time
                    cam_h = int(video_w * 0.375)
                    display_lines = waiting_lines(video_w, max(cam_h, 6), elapsed_s)

                elapsed_s = time.time() - start_time
                latency = self.conn.latency_ms if self.conn else 0

                mode_str = self.mode
                if self.mode == "host" and self.conn:
                    mode_str = f"hosting on {getattr(self.conn, 'local_ip', '?')}:{self.port}"
                elif self.mode == "join":
                    mode_str = f"joined {self.host_ip}"

                output = self.ui.build(
                    video_lines=display_lines,
                    video_w=vw,
                    term_cols=cols,
                    term_rows=rows,
                    fps=fps_display,
                    elapsed_s=elapsed_s,
                    mic_on=self.mic_on,
                    cam_on=self.cam_on,
                    filter_name=filter_name,
                    connected=self.connected,
                    latency_ms=latency,
                    mode=mode_str,
                )

                sys.stdout.write(output)
                sys.stdout.flush()

                elapsed = time.time() - t0
                if elapsed > 0:
                    fps_display = 0.9 * fps_display + 0.1 * (1.0 / elapsed)
                if elapsed < frame_time:
                    time.sleep(frame_time - elapsed)

        finally:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_settings)
            self.cap.release()
            if self.conn:
                self.conn.close()
            if self.audio:
                self.audio.stop()
            sys.stdout.write("\033[?25h\033[0m\033[2J\033[H")
            sys.stdout.flush()

    # ── input handling ─────────────────────────────

    def _handle_input(self):
        if select.select([sys.stdin], [], [], 0)[0]:
            key = sys.stdin.read(1)
            if key == 'q':
                self.running = False
            elif key == 'm':
                self.mic_on = not self.mic_on
                if self.audio:
                    self.audio.mic_on = self.mic_on
                if self.conn:
                    self.conn.send_control("mic", self.mic_on)
            elif key == 'c':
                self.cam_on = not self.cam_on
                if self.conn:
                    self.conn.send_control("cam", self.cam_on)
            elif key == 'f':
                self.filter_idx = (self.filter_idx + 1) % len(FILTERS)
            elif key == 't':
                self.ui.chat_visible = not self.ui.chat_visible
            elif key == '\n' or key == '\r':
                if self.ui.chat_visible and self.ui.chat_input.strip():
                    msg = self.ui.chat_input.strip()
                    self.ui.add_chat("you", msg)
                    if self.conn:
                        self.conn.send_chat(msg)
                    self.ui.chat_input = ""
            elif key == '\x7f':  # backspace
                if self.ui.chat_visible:
                    self.ui.chat_input = self.ui.chat_input[:-1]
            else:
                if self.ui.chat_visible and key.isprintable():
                    self.ui.chat_input += key

    # ── network callbacks ──────────────────────────

    def _wait_for_peer(self):
        try:
            self.conn.wait_for_peer()
            self.connected = True
        except Exception:
            pass

    def _join_peer(self):
        try:
            self.conn.join(self.host_ip, self.port)
            self.connected = True
        except Exception as e:
            pass

    def _on_peer_video(self, width, height, rgb_bytes):
        with self._peer_lock:
            self.peer_frame = (width, height, rgb_bytes)

    def _on_peer_audio(self, pcm_bytes):
        if self.audio:
            self.audio.feed_audio(pcm_bytes)

    def _on_peer_chat(self, text):
        self.ui.add_chat("peer", text)
        self.ui.chat_visible = True

    def _on_peer_control(self, data):
        pass  # could show peer's mic/cam status

    def _on_local_audio(self, pcm_bytes):
        if self.conn and self.connected:
            self.conn.send_audio(pcm_bytes)


def main():
    parser = argparse.ArgumentParser(
        prog="termcall",
        description="Video calls in your terminal.",
    )
    sub = parser.add_subparsers(dest="command")

    # host
    host_p = sub.add_parser("host", help="Host a call")
    host_p.add_argument("--port", type=int, default=9800)
    host_p.add_argument("--no-audio", action="store_true")

    # join
    join_p = sub.add_parser("join", help="Join a call")
    join_p.add_argument("ip", help="Host IP address")
    join_p.add_argument("--port", type=int, default=9800)
    join_p.add_argument("--no-audio", action="store_true")

    # solo (local test)
    solo_p = sub.add_parser("solo", help="Solo mode (no network, just webcam)")
    solo_p.add_argument("--no-audio", action="store_true")

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        sys.exit(1)

    app = TermCall(
        mode=args.command,
        host_ip=getattr(args, "ip", None),
        port=getattr(args, "port", 9800),
        no_audio=args.no_audio,
    )
    app.run()


if __name__ == "__main__":
    main()
