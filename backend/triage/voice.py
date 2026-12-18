from __future__ import annotations

import io
import os
import tempfile
import wave

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from faster_whisper import WhisperModel
    from piper import PiperVoice
from pathlib import Path

PIPER_MODEL_PATH = str(Path(__file__).resolve().parent.parent / "models" / "en_US-lessac-medium.onnx")
_whisper_model = None
_piper_voice = None

def get_whisper_model() -> WhisperModel:
    from faster_whisper import WhisperModel

    global _whisper_model
    if _whisper_model is None:
        model_path = os.getenv("WHISPER_MODEL_PATH")
        if not model_path or not Path(model_path).is_dir():
            raise RuntimeError("WHISPER_MODEL_PATH must point to a staged local model")
        _whisper_model = WhisperModel(model_path, device="cpu", compute_type="int8", local_files_only=True)
    return _whisper_model


def get_piper_voice() -> PiperVoice:
    from piper import PiperVoice

    global _piper_voice
    if _piper_voice is None:
        _piper_voice = PiperVoice.load(PIPER_MODEL_PATH)
    return _piper_voice


def transcribe_audio(audio_bytes: bytes) -> str:

    model = get_whisper_model()
    tmp_path = None
    try:

        with tempfile.NamedTemporaryFile(suffix=".webm",delete=False) as tmp:
            tmp.write(audio_bytes)
            tmp_path = tmp.name
            tmp.flush()
        segments, _ = model.transcribe(tmp.name, beam_size=5)
        text = " ".join(segment.text.strip() for segment in segments)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.remove(tmp_path)
    return text.strip()


def synthesize_speech(text: str) -> bytes:

    voice = get_piper_voice()

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(voice.config.sample_rate)
        voice.synthesize_wav(text, wav_file)

    return buffer.getvalue()