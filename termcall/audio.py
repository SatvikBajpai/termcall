"""Audio capture and playback using PyAudio."""

import pyaudio
import threading
import time

RATE = 16000       # 16kHz — good enough for voice
CHANNELS = 1
FORMAT = pyaudio.paInt16
CHUNK = 1600       # 100ms chunks at 16kHz (1600 samples)


class AudioStream:
    """Captures mic audio and plays received audio."""

    def __init__(self, on_audio_chunk=None):
        self.on_audio_chunk = on_audio_chunk  # callback(pcm_bytes)
        self.pa = pyaudio.PyAudio()
        self.running = False
        self.mic_on = True
        self.speaker_on = True
        self._play_buffer = []
        self._lock = threading.Lock()

    def start(self):
        """Start capture and playback streams."""
        self.running = True

        # mic input
        self.input_stream = self.pa.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=RATE,
            input=True,
            frames_per_buffer=CHUNK,
        )

        # speaker output
        self.output_stream = self.pa.open(
            format=FORMAT,
            channels=CHANNELS,
            rate=RATE,
            output=True,
            frames_per_buffer=CHUNK,
        )

        threading.Thread(target=self._capture_loop, daemon=True).start()
        threading.Thread(target=self._playback_loop, daemon=True).start()

    def stop(self):
        """Stop everything."""
        self.running = False
        time.sleep(0.15)
        for s in [self.input_stream, self.output_stream]:
            try:
                s.stop_stream()
                s.close()
            except Exception:
                pass
        self.pa.terminate()

    def feed_audio(self, pcm_bytes):
        """Feed received audio into playback buffer."""
        if not self.speaker_on:
            return
        with self._lock:
            self._play_buffer.append(pcm_bytes)
            # drop old chunks if buffer grows too large (> 500ms)
            if len(self._play_buffer) > 5:
                self._play_buffer = self._play_buffer[-2:]

    def _capture_loop(self):
        """Read from mic and send to callback."""
        while self.running:
            try:
                if self.mic_on:
                    data = self.input_stream.read(CHUNK, exception_on_overflow=False)
                    if self.on_audio_chunk:
                        self.on_audio_chunk(data)
                else:
                    time.sleep(0.05)
            except Exception:
                time.sleep(0.05)

    def _playback_loop(self):
        """Play received audio chunks."""
        silence = b'\x00' * (CHUNK * 2)  # 16-bit = 2 bytes per sample
        while self.running:
            try:
                chunk = None
                with self._lock:
                    if self._play_buffer:
                        chunk = self._play_buffer.pop(0)

                if chunk:
                    self.output_stream.write(chunk)
                else:
                    self.output_stream.write(silence)

            except Exception:
                time.sleep(0.05)
