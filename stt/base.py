from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass

@dataclass(frozen=True)
class STTResult:
    text: str
    detected_language: str
    duration_s: float
    provider: str

class BaseSTTProvider(ABC):
    @abstractmethod
    async def transcribe(self, wav_bytes: bytes, language: str | None = None) -> STTResult:
        """Process 16kHz mono WAV bytes and return STTResult."""
        pass

    @abstractmethod
    async def is_healthy(self) -> bool:
        """Health check for provider availability."""
        pass
