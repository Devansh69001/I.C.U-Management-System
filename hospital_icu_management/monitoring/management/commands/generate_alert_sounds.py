"""Generate the two local alert notification sounds (Python standard library only).

    python manage.py generate_alert_sounds

Writes:
    static/audio/icu_alert.wav           warning pattern: 3 soft pulses, 660 Hz (~0.8 s)
    static/audio/icu_alert_critical.wav  high-priority pattern: 3 + 2 pulses, 880 Hz (~1.3 s)

The pulse-count convention (3 pulses for medium priority, 3+2 for high priority) is
INSPIRED by the IEC 60601-1-8 alarm-signal convention; these sounds are not certified
medical alarm signals. Each pulse has 12 ms raised-cosine fades (no clicks), a few soft
harmonics (audible on laptop speakers) and a peak level well below full scale.
"""
import math
import struct
import wave
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

RATE = 22050
FADE_S = 0.012


def _pulse(freq, dur, amp):
    n = int(RATE * dur)
    fade = int(RATE * FADE_S)
    out = []
    for i in range(n):
        t = i / RATE
        s = (math.sin(2 * math.pi * freq * t)
             + 0.30 * math.sin(2 * math.pi * 2 * freq * t)
             + 0.12 * math.sin(2 * math.pi * 3 * freq * t)) / 1.42
        if i < fade:
            s *= 0.5 - 0.5 * math.cos(math.pi * i / fade)
        elif i > n - fade:
            s *= 0.5 - 0.5 * math.cos(math.pi * (n - i) / fade)
        # gentle decay inside the pulse makes it sound like a chime rather than a buzzer
        s *= 1.0 - 0.35 * (i / n)
        out.append(s * amp)
    return out


def _silence(dur):
    return [0.0] * int(RATE * dur)


def warning_pattern():
    samples = []
    for k in range(3):
        samples += _pulse(660, 0.16, 0.80)
        samples += _silence(0.11)
    return samples + _silence(0.05)


def critical_pattern():
    samples = []
    for group in (3, 2):
        for _ in range(group):
            samples += _pulse(880, 0.13, 0.95)
            samples += _silence(0.075)
        samples += _silence(0.22)
    return samples


def write_wav(path, samples):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b''.join(struct.pack('<h', int(max(-1.0, min(1.0, s)) * 32767)) for s in samples))


class Command(BaseCommand):
    help = 'Generate the local ICU alert notification sounds (warning and high-priority).'

    def handle(self, *args, **options):
        audio_dir = Path(settings.BASE_DIR) / 'static' / 'audio'
        for name, samples in (('icu_alert.wav', warning_pattern()),
                              ('icu_alert_critical.wav', critical_pattern())):
            path = audio_dir / name
            write_wav(path, samples)
            self.stdout.write(f'{path}  {len(samples) / RATE:.2f}s  {path.stat().st_size} bytes  '
                              f'peak {max(abs(s) for s in samples):.2f} FS')
