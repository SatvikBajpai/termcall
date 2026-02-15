"""ASCII video filters for fun."""

import cv2
import numpy as np


def no_filter(frame):
    """Pass-through."""
    return frame


def edge_detect(frame):
    """Neon edge detection — looks cyberpunk."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    # colorize edges: cyan on black
    result = np.zeros_like(frame)
    result[:, :, 0] = 0                          # B
    result[:, :, 1] = edges                       # G
    result[:, :, 2] = (edges * 0.8).astype(np.uint8)  # R (less for cyan tint)
    return result


def pixelate(frame, block_size=8):
    """Chunky pixel art effect."""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (w // block_size, h // block_size), interpolation=cv2.INTER_LINEAR)
    return cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)


def thermal(frame):
    """Thermal/heat map effect."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return cv2.applyColorMap(gray, cv2.COLORMAP_JET)


def noir(frame):
    """Black and white film noir with high contrast."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    # boost contrast
    gray = cv2.convertScaleAbs(gray, alpha=1.5, beta=-30)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def matrix(frame):
    """Green-tinted Matrix style."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    result = np.zeros_like(frame)
    result[:, :, 1] = gray  # green channel only
    return result


def vaporwave(frame):
    """Pink/purple/cyan color shift."""
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    hsv[:, :, 0] = (hsv[:, :, 0].astype(int) + 120) % 180  # shift hue
    hsv[:, :, 1] = np.clip(hsv[:, :, 1].astype(int) + 60, 0, 255).astype(np.uint8)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def invert(frame):
    """Inverted colors."""
    return cv2.bitwise_not(frame)


# filter registry — cycle with 'f' key
FILTERS = [
    ("none", no_filter),
    ("edge", edge_detect),
    ("pixel", pixelate),
    ("thermal", thermal),
    ("noir", noir),
    ("matrix", matrix),
    ("vapor", vaporwave),
    ("invert", invert),
]
