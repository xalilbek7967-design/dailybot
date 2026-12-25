from __future__ import annotations
import wave
from io import BytesIO
import av

def convert_to_wav_pcm16(audio_bytes: bytes) -> bytes:
    """Decode OGG/MP3/M4A/AAC to 16kHz 16-bit mono PCM WAV bytes in-memory."""
    in_buf = BytesIO(audio_bytes)
    pcm_chunks: list[bytes] = []

    with av.open(in_buf) as container:
        audio_stream = next(s for s in container.streams if s.type == "audio")
        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        for frame in container.decode(audio_stream):
            for resampled in resampler.resample(frame):
                pcm_chunks.append(bytes(resampled.planes[0]))
        for resampled in resampler.resample(None):
            pcm_chunks.append(bytes(resampled.planes[0]))

    wav_buf = BytesIO()
    with wave.open(wav_buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"".join(pcm_chunks))

    return wav_buf.getvalue()
