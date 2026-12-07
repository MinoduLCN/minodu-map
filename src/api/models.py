"""Data returned by the Minodu API wrapper.

Every playable item exposes its audio in one of two ways:
    audio_url   a ready-made audio file to GET (agri mp3s, forum voice messages)
    speech      a TtsRequest to POST to the TTS service (forum text, weather)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class TtsRequest:
    """A pending speech synthesis call: POST `payload()` as JSON to `url` → audio/wav."""

    url: str
    text: str
    language: str = "fr"  # TTS supports "fr" / "en" only
    format: str = "wav"

    def payload(self) -> dict:
        return {"language": self.language, "text": self.text, "format": self.format}


@dataclass(frozen=True)
class AgriPost:
    id: int
    title: str
    description: str
    author: str
    category: str
    category_kb: str
    audio_url_fr: str | None  # pre-rendered French mp3
    audio_url_kb: str | None  # pre-rendered Kabyé mp3

    def audio_url(self, language: str) -> str | None:
        return self.audio_url_kb if language == "kb" else self.audio_url_fr


@dataclass(frozen=True)
class ForumPost:
    id: int
    title: str
    text: str
    author: str
    created_at: datetime
    parent_id: int | None
    audio_url: str | None  # first audio attachment, if any
    speech: TtsRequest | None  # set when there is no audio attachment
    image_urls: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Weather:
    id: int
    created_at: datetime
    temperature: float | None
    humidity: float | None
    pressure: float | None
    wind_direction: float | None
    wind_speed: float | None
    description: str | None  # French prose from the backend; may be null
    speech: TtsRequest | None  # None when the backend has no description
