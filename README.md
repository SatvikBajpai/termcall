# termcall

Video calls in your terminal. No browser, no Electron, no bullshit.

```
╭──────────────────── termcall ─────────────────────╮
│                                                   │
│   Your webcam feed rendered as truecolor ASCII    │
│   in real-time at 15fps. Peer-to-peer calls       │
│   over your local network with audio.             │
│                                                   │
╰── 15 fps │ 96×54 │ ◆ matrix ─────────────────────╯
```

Renders your webcam as [half-block](https://en.wikipedia.org/wiki/Block_Elements) truecolor pixels (`▀`), streams frames + audio over UDP, and wraps it in a clean TUI.

## Install

```bash
# clone
git clone https://github.com/SatvikBajpai/termcall.git
cd termcall

# install deps
pip install -r requirements.txt
```

> **macOS note**: PyAudio needs PortAudio — `brew install portaudio` before `pip install pyaudio`.
>
> **Linux note**: `sudo apt install python3-pyaudio portaudio19-dev`

## Usage

```bash
# solo mode — just your webcam, no network
python -m termcall solo

# host a call
python -m termcall host

# join from another machine
python -m termcall join 192.168.x.x

# skip audio if it causes issues
python -m termcall solo --no-audio
python -m termcall host --no-audio
python -m termcall join 192.168.x.x --no-audio

# custom port
python -m termcall host --port 5555
python -m termcall join 192.168.x.x --port 5555
```

## Controls

| Key | Action |
|-----|--------|
| `m` | toggle mic |
| `c` | toggle camera |
| `f` | cycle video filters |
| `t` | toggle chat panel |
| type + `enter` | send chat message |
| `q` | quit |

## Filters

Cycle through with `f`:

| Filter | Look |
|--------|------|
| `none` | raw webcam |
| `edge` | neon cyan edge detection |
| `pixel` | chunky pixel art |
| `thermal` | heat map |
| `noir` | high contrast B&W |
| `matrix` | green monochrome |
| `vapor` | pink/purple color shift |
| `invert` | inverted colors |

## How it works

```
You                              Peer
┌──────────┐    UDP/TCP       ┌──────────┐
│ webcam   │◄────────────────►│ webcam   │
│ ↓        │                  │ ↓        │
│ opencv   │  video: zlib'd   │ opencv   │
│ ↓        │  RGB over UDP    │ ↓        │
│ halfblock│                  │ halfblock│
│ renderer │  audio: PCM      │ renderer │
│ ↓        │  over UDP        │ ↓        │
│ terminal │                  │ terminal │
│          │  chat/control:   │          │
│          │  TCP              │          │
└──────────┘                  └──────────┘
```

- **Video**: OpenCV captures webcam → resize → optional filter → compress with zlib → send over UDP → decompress → render as half-block truecolor ANSI
- **Audio**: PyAudio captures mic at 16kHz mono → compress → UDP → decompress → playback
- **Chat/Control**: TCP for reliable delivery of text messages and mic/cam toggle signals
- **Latency**: Ping/pong over TCP, displayed in the UI

## Requirements

- Python 3.10+
- A terminal with truecolor support (most modern terminals)
- A webcam
- macOS or Linux

## Project structure

```
termcall/
├── __main__.py     # CLI + main render loop
├── protocol.py     # wire protocol (frame/audio/chat serialization)
├── network.py      # TCP signaling + UDP streaming
├── audio.py        # mic capture + speaker playback
├── filters.py      # video filters
└── renderer.py     # TUI rendering engine
```

## License

MIT
