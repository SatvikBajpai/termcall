"""Terminal renderer — converts frames to half-block truecolor ANSI."""

import cv2
import numpy as np
import io
import re

HALF_BLOCK = "▀"

# ── catppuccin mocha palette ──────────────────────────
BG = "\033[48;2;17;17;27m"
PANEL_BG = "\033[48;2;24;24;37m"
SURFACE = "\033[48;2;30;30;46m"
ACCENT = "\033[38;2;137;180;250m"       # blue
ACCENT_BG = "\033[48;2;137;180;250m"
ACCENT2 = "\033[38;2;166;127;237m"      # purple
GREEN = "\033[38;2;166;227;161m"
GREEN_BG = "\033[48;2;166;227;161m"
RED = "\033[38;2;243;139;168m"
RED_BG = "\033[48;2;243;139;168m"
YELLOW = "\033[38;2;249;226;175m"
PEACH = "\033[38;2;250;179;135m"
WHITE = "\033[38;2;205;214;244m"
DIM = "\033[38;2;88;91;112m"
DIM2 = "\033[38;2;69;71;90m"
BOLD = "\033[1m"
RESET = "\033[0m"
BLACK_FG = "\033[38;2;17;17;27m"

# box drawing
TL, TR, BL, BR = "╭", "╮", "╰", "╯"
H, V = "─", "│"
TL2, TR2, BL2, BR2 = "┌", "┐", "└", "┘"


def visible_len(s):
    """Length of string without ANSI escapes."""
    return len(re.sub(r'\033\[[^m]*m', '', s))


def frame_to_ansi_lines(frame_bgr, width):
    """Convert BGR frame to list of half-block ANSI strings."""
    h, w = frame_bgr.shape[:2]
    aspect = h / w
    new_w = width
    new_h = int(new_w * aspect * 0.5)
    if new_h % 2 != 0:
        new_h += 1
    new_h = max(new_h, 2)

    frame = cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)
    frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    frame = np.flip(frame, axis=1)

    lines = []
    for y in range(0, new_h, 2):
        row_top = frame[y]
        row_bot = frame[y + 1] if y + 1 < new_h else np.zeros_like(row_top)
        parts = []
        for x in range(new_w):
            tr, tg, tb = int(row_top[x][0]), int(row_top[x][1]), int(row_top[x][2])
            br, bg_, bb = int(row_bot[x][0]), int(row_bot[x][1]), int(row_bot[x][2])
            parts.append(f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg_};{bb}m{HALF_BLOCK}")
        lines.append("".join(parts) + RESET)

    return lines, new_w, new_h // 2


def rgb_bytes_to_ansi_lines(rgb_bytes, width, height):
    """Convert raw RGB bytes (from network) to ANSI lines."""
    arr = np.frombuffer(rgb_bytes, dtype=np.uint8).reshape((height, width, 3))
    # it's already RGB, convert to BGR for our pipeline
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    return frame_to_ansi_lines(bgr, width)


def make_pip_lines(main_lines, main_w, self_lines, self_w):
    """Overlay self-view (small) on bottom-right of main view."""
    if not self_lines:
        return main_lines

    result = list(main_lines)
    sh = len(self_lines)
    mh = len(result)

    # position: bottom-right with 1 char margin
    start_y = max(mh - sh - 1, 0)

    for i, sline in enumerate(self_lines):
        y = start_y + i
        if y >= mh:
            break
        # crude overlay: replace end of main line
        # since ANSI makes this tricky, we just concat
        main = result[y]
        # we'll just place the self view to the right with a border
        result[y] = main + "  " + f"{DIM}{V}{RESET}" + sline + f"{DIM}{V}{RESET}"

    return result


def camera_off_lines(width, height_lines):
    """Generate 'camera off' placeholder lines."""
    lines = []
    mid = height_lines // 2
    for i in range(height_lines):
        if i == mid:
            icon = "◉ camera off"
            pad_l = (width - len(icon)) // 2
            pad_r = width - len(icon) - pad_l
            lines.append(f"{SURFACE}{' ' * pad_l}{DIM}{icon}{SURFACE}{' ' * pad_r}{RESET}")
        elif i == mid + 1:
            hint = "press c to enable"
            pad_l = (width - len(hint)) // 2
            pad_r = width - len(hint) - pad_l
            lines.append(f"{SURFACE}{' ' * pad_l}{DIM2}{hint}{SURFACE}{' ' * pad_r}{RESET}")
        else:
            lines.append(f"{SURFACE}{' ' * width}{RESET}")
    return lines


def waiting_lines(width, height_lines, elapsed):
    """Generate 'waiting for peer' animation."""
    dots = "." * (int(elapsed) % 4)
    lines = []
    mid = height_lines // 2
    for i in range(height_lines):
        if i == mid - 1:
            icon = "◎"
            pad_l = (width - len(icon)) // 2
            pad_r = width - len(icon) - pad_l
            lines.append(f"{SURFACE}{' ' * pad_l}{ACCENT}{icon}{SURFACE}{' ' * pad_r}{RESET}")
        elif i == mid:
            text = f"waiting for peer{dots}"
            pad_l = (width - len(text)) // 2
            pad_r = width - len(text) - pad_l
            lines.append(f"{SURFACE}{' ' * pad_l}{DIM}{text}{SURFACE}{' ' * pad_r}{RESET}")
        elif i == mid + 1:
            # show nothing or a subtle hint
            lines.append(f"{SURFACE}{' ' * width}{RESET}")
        else:
            lines.append(f"{SURFACE}{' ' * width}{RESET}")
    return lines


class UI:
    """Builds the complete TUI frame."""

    def __init__(self):
        self.chat_messages = []  # list of (sender, text, timestamp)
        self.chat_input = ""
        self.chat_visible = False

    def add_chat(self, sender, text):
        self.chat_messages.append((sender, text))
        if len(self.chat_messages) > 50:
            self.chat_messages = self.chat_messages[-50:]

    def build(self, video_lines, video_w, term_cols, term_rows,
              fps, elapsed_s, mic_on, cam_on, filter_name,
              connected, latency_ms, mode, peer_name="peer"):
        """Render the full UI to a string."""
        buf = io.StringIO()
        W = term_cols

        def bg_line(text="", align="center"):
            vl = visible_len(text)
            if align == "center":
                lp = max((W - vl) // 2, 0)
            elif align == "left":
                lp = 3
            else:
                lp = max(W - vl - 3, 0)
            rp = max(W - vl - lp, 0)
            buf.write(f"{BG}{' ' * lp}{text}{BG}{' ' * rp}{RESET}\n")

        def blank():
            buf.write(f"{BG}{' ' * W}{RESET}\n")

        buf.write("\033[H")  # cursor home

        # ── calculate layout ───────────────────────
        video_h = len(video_lines)
        content_h = video_h + 14
        top_pad = max((term_rows - content_h) // 2, 0)

        for _ in range(top_pad):
            blank()

        # ── header bar ─────────────────────────────
        blank()

        # connection status dot
        if connected:
            status_dot = f"{GREEN}●{RESET}"
            status_text = f"{WHITE}{peer_name}{RESET}"
            latency_text = f"{DIM}{latency_ms:.0f}ms{RESET}" if latency_ms > 0 else ""
        else:
            status_dot = f"{YELLOW}●{RESET}"
            status_text = f"{DIM}no peer{RESET}"
            latency_text = ""

        header_left = f"  {ACCENT}{BOLD}termcall{RESET}  {DIM}│{RESET}  {status_dot} {status_text}  {latency_text}"
        header_right = f"{DIM}{mode}{RESET}  "

        hl = visible_len(header_left)
        hr = visible_len(header_right)
        header_mid = W - hl - hr
        buf.write(f"{BG}{header_left}{BG}{' ' * max(header_mid, 1)}{header_right}{RESET}\n")

        # separator
        bg_line(f"{DIM2}{'─' * (W - 6)}{RESET}")

        blank()

        # ── video frame ────────────────────────────
        inner_w = video_w
        pad_x = max((W - inner_w - 2) // 2, 0)
        fill_r = max(W - pad_x - inner_w - 2, 0)

        # top border
        buf.write(f"{BG}{' ' * pad_x}{DIM2}{TL}{H * inner_w}{TR}{BG}{' ' * fill_r}{RESET}\n")

        # video rows
        for line in video_lines:
            buf.write(f"{BG}{' ' * pad_x}{DIM2}{V}{RESET}{line}{DIM2}{V}{BG}{' ' * fill_r}{RESET}\n")

        # bottom border
        buf.write(f"{BG}{' ' * pad_x}{DIM2}{BL}{H * inner_w}{BR}{BG}{' ' * fill_r}{RESET}\n")

        blank()

        # ── status bar ─────────────────────────────
        mins = int(elapsed_s) // 60
        secs = int(elapsed_s) % 60
        rec_dot = f"{GREEN}●{RESET}" if int(elapsed_s * 2) % 2 == 0 else f"{DIM}●{RESET}"

        filter_tag = f"  {DIM}│{RESET}  {ACCENT2}◆{RESET} {WHITE}{filter_name}{RESET}" if filter_name != "none" else ""

        status = (
            f"{rec_dot}  {WHITE}{mins:02d}:{secs:02d}{RESET}"
            f"  {DIM}│{RESET}"
            f"  {ACCENT}{fps:.0f}{RESET} {DIM}fps{RESET}"
            f"  {DIM}│{RESET}"
            f"  {DIM}{video_w}×{len(video_lines)*2}{RESET}"
            f"{filter_tag}"
        )
        bg_line(status)

        blank()

        # ── controls ───────────────────────────────
        mic_btn = f"{GREEN_BG}{BLACK_FG}{BOLD} mic on  {RESET}" if mic_on else f"{RED_BG}{BLACK_FG}{BOLD} mic off {RESET}"
        cam_btn = f"{GREEN_BG}{BLACK_FG}{BOLD} cam on  {RESET}" if cam_on else f"{RED_BG}{BLACK_FG}{BOLD} cam off {RESET}"
        filter_btn = f"{ACCENT_BG}{BLACK_FG}{BOLD} filter  {RESET}"
        chat_btn = f"{PANEL_BG} {YELLOW}chat{RESET}{PANEL_BG} {RESET}" if not self.chat_visible else f"{YELLOW}\033[48;2;49;50;68m chat {RESET}"
        end_btn = f"{RED_BG}{BLACK_FG}{BOLD}  end   {RESET}"

        controls = f"  {mic_btn}  {cam_btn}  {filter_btn}  {chat_btn}  {end_btn}  "
        bg_line(controls)

        blank()

        # ── keybinds ───────────────────────────────
        keys = (
            f"{DIM}m{RESET}{WHITE}:mic  "
            f"{DIM}c{RESET}{WHITE}:cam  "
            f"{DIM}f{RESET}{WHITE}:filter  "
            f"{DIM}t{RESET}{WHITE}:chat  "
            f"{DIM}q{RESET}{WHITE}:quit{RESET}"
        )
        bg_line(keys)

        # ── chat overlay (if visible) ──────────────
        if self.chat_visible and self.chat_messages:
            blank()
            bg_line(f"{DIM}{'─' * 40}{RESET}")
            recent = self.chat_messages[-5:]
            for sender, text in recent:
                color = ACCENT if sender == "you" else PEACH
                bg_line(f"{color}{sender}{RESET}{DIM}:{RESET} {WHITE}{text}{RESET}", align="left")
            if self.chat_input:
                bg_line(f"{GREEN}>{RESET} {WHITE}{self.chat_input}{RESET}", align="left")

        blank()

        # fill remaining
        lines_written = buf.getvalue().count("\n")
        for _ in range(max(term_rows - lines_written, 0)):
            blank()

        return buf.getvalue()
