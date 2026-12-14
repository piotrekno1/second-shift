"""Synthesize the demo video's soundtrack from its cue sheet.

    uv run --with numpy python scripts/demo_video/music.py CUES.json OUT.wav

A quiet lo-fi loop in A minor at the cue sheet's tempo. The cold open is a
music-box lullaby over a ticking clock, and the notifications ping on its
beats. The beat comes in with the title, where the lullaby's phrase returns, drops out for a
bar when the agent's call is refused, and rings out on the end card. Scene
changes land on bar lines, so cuts fall on the beat. Everything is made here,
so the track carries no licence.
"""

import json
import sys
import wave
from pathlib import Path

import numpy as np

RATE = 44100
ROOTS = [110.0, 87.31, 130.81, 98.0]  # A2, F2, C3, G2: Am, F, C, G
CHORDS = [
    [220.0, 261.63, 329.63],
    [174.61, 220.0, 261.63],
    [261.63, 329.63, 392.0],
    [196.0, 246.94, 293.66],
]
# The lullaby, one list of (beat, note, beats) per bar, over Am, F, C, G, Am.
A5, B5, C6, D6, E6, F5, G5 = 880.0, 987.77, 1046.5, 1174.66, 1318.51, 698.46, 783.99
LULLABY = [
    [(0, E6, 1), (1, C6, 1), (2, A5, 1.5), (3.5, B5, 0.5)],
    [(0, C6, 1), (1, A5, 1), (2, F5, 2)],
    [(0, E6, 1), (1, C6, 1), (2, G5, 1.5), (3.5, A5, 0.5)],
    [(0, B5, 1), (1, D6, 1), (2, G5, 2)],
    [(0, C6, 1), (1, B5, 1), (2, A5, 2)],
]
# The end card plays the last phrase at half speed, so the video ends asleep.
GOODNIGHT = [
    [(0, E6, 2), (2, C6, 2)],
    [(0, B5, 2), (2, A5, 4)],
]
NOISE = np.random.default_rng(3)
Wave = np.ndarray


def seconds(length: float) -> Wave:
    return np.arange(int(length * RATE)) / RATE


def decay(length: float, rate: float) -> Wave:
    return np.exp(-seconds(length) * rate)


def lowpass(signal: Wave, cutoff: float) -> Wave:
    """A one-pole low-pass filter."""
    k = 1 - np.exp(-2 * np.pi * cutoff / RATE)
    out = np.empty_like(signal)
    level = 0.0
    for i, x in enumerate(signal):
        level += k * (x - level)
        out[i] = level
    return out


def highpass(signal: Wave) -> Wave:
    return np.diff(signal, prepend=0.0)


def kick() -> Wave:
    t = seconds(0.4)
    pitch = 45 + 70 * np.exp(-t * 30)
    return np.sin(2 * np.pi * np.cumsum(pitch) / RATE) * np.exp(-t * 9)


def snare() -> Wave:
    t = seconds(0.25)
    body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30) * 0.5
    hiss = highpass(NOISE.standard_normal(len(t))) * np.exp(-t * 22) * 0.35
    return body + hiss


def hat() -> Wave:
    return (
        highpass(highpass(NOISE.standard_normal(int(0.05 * RATE))))
        * decay(0.05, 70)
        * 0.25
    )


def tick() -> Wave:
    t = seconds(0.03)
    return np.sin(2 * np.pi * 2900 * t) * np.exp(-t * 260) * 0.35


def ping() -> Wave:
    t = seconds(0.9)
    tone = np.sin(2 * np.pi * 1318.5 * t) * np.exp(-t * 7)
    tone[int(0.09 * RATE) :] += np.sin(
        2 * np.pi * 1760 * t[: len(t) - int(0.09 * RATE)]
    ) * np.exp(-t[: len(t) - int(0.09 * RATE)] * 6)
    return tone * 0.22


def denied() -> Wave:
    """A low thud and two falling tones, for the refused call."""
    t = seconds(0.9)
    thud = np.sin(2 * np.pi * (60 + 40 * np.exp(-t * 20)) * t) * np.exp(-t * 6)
    half = len(t) // 3
    tone = np.zeros_like(t)
    for start, freq in [(0, 330.0), (half, 247.0)]:
        part = t[: len(t) - start]
        tone[start:] += (
            np.sign(np.sin(2 * np.pi * freq * part)) * np.exp(-part * 9) * 0.12
        )
    return thud * 0.9 + lowpass(tone, 1800)


def riser(length: float) -> Wave:
    t = seconds(length)
    noise = NOISE.standard_normal(len(t))
    swept = np.empty_like(noise)
    level = 0.0
    for i, x in enumerate(noise):
        cutoff = 200 + 6000 * (i / len(t)) ** 2
        level += (1 - np.exp(-2 * np.pi * cutoff / RATE)) * (x - level)
        swept[i] = level
    return swept * (t / length) ** 2 * 0.5


def tone(freq: float, length: float, harmonics: int = 4, detune: float = 0.0) -> Wave:
    t = seconds(length)
    out = np.zeros_like(t)
    for n in range(1, harmonics + 1):
        out += np.sin(2 * np.pi * freq * n * t * (1 + detune)) / n
    return out


def pad(chord: list[float], length: float) -> Wave:
    out = sum(tone(f, length, 5, d) for f in chord for d in (-0.003, 0.003)) / (
        len(chord) * 2
    )
    t = seconds(length)
    envelope = np.minimum(1, t / 0.6) * np.minimum(1, (length - t) / 0.4 + 0.05)
    return lowpass(out * envelope, 1400) * 0.5


def bass(freq: float, length: float) -> Wave:
    t = seconds(length)
    return (
        lowpass(tone(freq, length, 3), 500)
        * np.minimum(1, t / 0.01)
        * np.exp(-t * 1.2)
        * 0.7
    )


def chime(freq: float, length: float = 2.2) -> Wave:
    """A music-box tine: a bright pluck with a slightly metallic overtone."""
    t = seconds(length)
    body = np.sin(2 * np.pi * freq * t) * np.exp(-t * 2.6)
    octave = 0.28 * np.sin(2 * np.pi * freq * 2 * t) * np.exp(-t * 4.5)
    metal = 0.12 * np.sin(2 * np.pi * freq * 5.4 * t) * np.exp(-t * 14)
    attack = np.minimum(1, t / 0.002)
    return (body + octave + metal) * attack * 0.2


def pluck(freq: float) -> Wave:
    t = seconds(0.5)
    return (np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(4 * np.pi * freq * t)) * (
        np.exp(-t * 9) * 0.18
    )


class Track:
    """A stereo mix, laid out in bars of the cue sheet."""

    def __init__(self, cues: dict) -> None:
        self.beat = 60 / cues["bpm"]
        self.bar = self.beat * 4
        self.bars = cues["bars"]
        self.scenes = {name: range(a, b) for name, (a, b) in cues["scenes"].items()}
        self.blocked = cues["blocked"]
        self.pings = cues["pings"]
        self.printer = cues.get("printer")
        self.parts = cues["music"]
        self.mix = np.zeros((int((self.bars * self.bar + 2) * RATE), 2))

    def place(
        self, sound: Wave, at: float, gain: float = 1.0, pan: float = 0.0
    ) -> None:
        start = int(at * RATE)
        end = min(len(self.mix), start + len(sound))
        self.mix[start:end, 0] += sound[: end - start] * gain * (1 - pan)
        self.mix[start:end, 1] += sound[: end - start] * gain * (1 + pan)

    def bars_of(self, *names: str) -> set[int]:
        return {b for name in names for b in self.scenes[name]}

    def melody(self, start: float, bars: list, gain: float) -> None:
        for b, notes in enumerate(bars):
            for beat, note, _ in notes:
                at = start + b * self.bar + beat * self.beat
                self.place(chime(note), at, gain, 0.2 if note > C6 else -0.2)

    def night(self, start: float, chord: int) -> None:
        """The cold open: a clock ticking over a low drone."""
        for i in range(4):
            self.place(tick(), start + i * self.beat, 0.6, 0.3 if i % 2 else -0.3)
        self.place(bass(ROOTS[chord] / 2, self.bar), start, 0.35)

    def drums(self, start: float, b: int) -> None:
        # The bar after the refused call comes back on kicks alone.
        half = b == self.blocked + 1
        beat = self.beat
        for i in range(4):
            if i in (0, 2) or (i == 3 and b % 2 and not half):
                self.place(kick(), start + i * beat + (beat / 2 if i == 3 else 0), 0.8)
            if i in (1, 3) and not half:
                self.place(snare(), start + i * beat, 0.45)
        if not half:
            self.hats(start, 1.0)

    def hats(self, start: float, gain: float) -> None:
        for i in range(8):
            self.place(
                hat(), start + i * self.beat / 2, gain * (0.7 if i % 2 else 1), 0.25
            )

    def bassline(self, start: float, chord: int) -> None:
        for i, length in [(0, 1.5), (1.5, 1.0), (2.5, 1.5)]:
            self.place(
                bass(ROOTS[chord], length * self.beat), start + i * self.beat, 0.6
            )

    def arpeggio(self, start: float, chord: int) -> None:
        for i in range(8):
            note = CHORDS[chord][[0, 1, 2, 1][i % 4]] * 2
            pan = -0.35 if i % 2 else 0.35
            self.place(pluck(note), start + i * self.beat / 2, 1.0, pan)

    def ending(self, start: float) -> None:
        self.place(kick(), start, 0.9)
        self.place(pad(CHORDS[0], self.bar * 2 + 1.5), start, 0.7)
        self.place(bass(ROOTS[0], self.bar * 2), start, 0.6)

    def arrange(self) -> None:
        night = self.bars_of(*self.parts["night"])
        groove = self.bars_of(*self.parts["groove"])
        groove.discard(self.blocked)
        light = self.bars_of(*self.parts["light"])
        # The arpeggio comes in once the refused call is past.
        arpeggio = self.bars_of(*self.parts["arpeggio"]) | {
            b for b in groove if b > self.blocked
        }
        for b in range(self.bars):
            start = b * self.bar
            chord = b % 4
            if b < self.bars - 2:
                gain = 0.35 if b in night else 0.2 if b == self.blocked else 0.45
                self.place(pad(CHORDS[chord], self.bar + 0.3), start, gain)
            if b in night:
                self.night(start, chord)
            if b in groove:
                self.drums(start, b)
            if b in groove | light:
                self.bassline(start, chord)
            if b in light:
                self.hats(start, 0.5)
            if b in arpeggio:
                self.arpeggio(start, chord)
            if b == self.scenes["end"][0]:
                self.ending(start)
        self.cues()

    def cues(self) -> None:
        """One-off sounds: into the title, the refused call, pings, the printer."""
        title = self.scenes["title"][0] * self.bar
        self.melody(self.scenes["phone"][0] * self.bar, LULLABY, 1.0)
        # The same phrase, now awake: over the title, and as the montage starts.
        self.melody(title, LULLABY[:2], 0.55)
        self.melody(self.scenes["montage"][0] * self.bar, LULLABY[:2], 0.45)
        self.melody(self.scenes["end"][0] * self.bar, GOODNIGHT, 0.9)
        self.place(riser(self.bar), title - self.bar, 0.6)
        self.place(kick(), title, 1.0)
        self.place(denied(), self.blocked * self.bar, 1.0)
        for at in self.pings:
            self.place(ping(), at * self.bar, 1.0)
        if self.printer:
            self.printing(*self.printer)

    def printing(self, start: float, end: float) -> None:
        """A receipt printer: quick dry clicks in sixteenths."""
        step = self.beat / 4
        at = start * self.bar
        while at < end * self.bar:
            self.place(tick(), at, 0.6, 0.15)
            self.place(hat(), at + step / 2, 0.35, -0.15)
            at += step

    def write(self, out_path: str) -> None:
        """Fade the last two seconds, soft-limit, normalize and save."""
        total = int(self.bars * self.bar * RATE)
        mix = self.mix[:total]
        fade = int(2 * RATE)
        mix[-fade:] *= np.linspace(1, 0, fade)[:, None]
        mix = np.tanh(mix * 1.1)
        mix *= 0.89 / np.abs(mix).max()
        with wave.open(out_path, "wb") as out:
            out.setnchannels(2)
            out.setsampwidth(2)
            out.setframerate(RATE)
            out.writeframes((mix * 32767).astype("<i2").tobytes())
        print(f"Wrote {out_path} ({total / RATE:.1f}s)")


def main(cues_path: str, out_path: str) -> None:
    track = Track(json.loads(Path(cues_path).read_text()))
    track.arrange()
    track.write(out_path)


if __name__ == "__main__":
    main(*sys.argv[1:3])
