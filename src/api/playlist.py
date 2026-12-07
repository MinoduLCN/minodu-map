"""Turn API data into per-mode playlists and fetch the audio for one entry."""

from __future__ import annotations

from dataclasses import dataclass

from api.client import ApiError, MinoduClient
from api.models import TtsRequest


@dataclass(frozen=True)
class Item:
    """One playable entry: either a file URL or a TTS request."""

    title: str
    audio_url: str | None = None
    speech: TtsRequest | None = None


def load_items(client: MinoduClient, mode: str) -> list[Item]:
    if mode in ("agri_fr", "agri_kb"):
        lang = "kb" if mode == "agri_kb" else "fr"
        return [Item(p.title, audio_url=p.audio_url(lang)) for p in client.agri_posts()]
    if mode == "forum":
        return [Item(p.title or p.author, audio_url=p.audio_url, speech=p.speech) for p in client.forum_posts()]
    if mode == "weather":
        w = client.current_weather()
        return [Item("Météo", speech=w.speech)] if w.speech else []
    raise ValueError(f"unknown mode {mode!r}")


def load_audio(client: MinoduClient, item: Item) -> bytes:
    if item.audio_url:
        return client.fetch_audio(item.audio_url)
    if item.speech:
        return client.synthesize(item.speech)
    raise ApiError(f"'{item.title}' has no audio")
