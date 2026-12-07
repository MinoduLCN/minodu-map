"""Thin wrapper around the Minodu LCN HTTP API.

Endpoints (see CLAUDE.md "Endpoint reference"):
    GET  /backend/v1/posts                  agricultural posts (+ FR / KAB mp3 paths)
    GET  /forum/posts/paginated/?limit=N    forum posts (+ attached files)
    GET  /backend/v1/weather/current        latest weather reading (+ French description)
    POST /services/tts/synthesize           text → audio/wav

Uses only the standard library so the Pi needs no extra packages.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

from api.models import AgriPost, ForumPost, TtsRequest, Weather
from config import API_BASE_URL, API_TIMEOUT_S, FORUM_PAGE_LIMIT, TTS_TIMEOUT_S


class ApiError(Exception):
    pass


class MinoduClient:
    def __init__(self, base_url: str = API_BASE_URL, timeout: float = API_TIMEOUT_S) -> None:
        # base_url is e.g. "http://minodupi.local/api"; keep the origin to
        # resolve server-relative file paths like "/api/backend/files/x.mp3".
        self.base_url = base_url.rstrip("/")
        parts = urllib.parse.urlsplit(self.base_url)
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.timeout = timeout
        self.tts_url = f"{self.base_url}/services/tts/synthesize"

    # --- endpoints ----------------------------------------------------------

    def agri_posts(self) -> list[AgriPost]:
        return [
            AgriPost(
                id=p["id"],
                title=p.get("title") or "",
                description=p.get("description") or "",
                author=p.get("author") or "",
                category=(p.get("category") or {}).get("name") or "",
                category_kb=(p.get("category") or {}).get("nameKb") or "",
                audio_url_fr=self._abs(p.get("attachment")),
                audio_url_kb=self._abs(p.get("attachment_kb")),
            )
            for p in self._get_json("/backend/v1/posts")
        ]

    def forum_posts(self, limit: int = FORUM_PAGE_LIMIT) -> list[ForumPost]:
        data = self._get_json(f"/forum/posts/paginated/?limit={limit}")
        return [self._forum_post(p) for p in data["posts"]]

    def current_weather(self) -> Weather:
        w = self._get_json("/backend/v1/weather/current")
        description = (w.get("description") or "").strip() or None
        return Weather(
            id=w["id"],
            created_at=_parse_dt(w["createdAt"]),
            temperature=w.get("temperature"),
            humidity=w.get("humidity"),
            pressure=w.get("pressure"),
            wind_direction=w.get("wind_direction"),
            wind_speed=w.get("wind_speed"),
            description=description,
            speech=self.speech(description) if description else None,
        )

    def speech(self, text: str, language: str = "fr") -> TtsRequest:
        return TtsRequest(url=self.tts_url, text=text, language=language)

    def synthesize(self, req: TtsRequest) -> bytes:
        """Run a TTS request; returns WAV bytes (22050 Hz mono 16-bit)."""
        body = json.dumps(req.payload()).encode()
        r = urllib.request.Request(
            req.url, data=body, method="POST", headers={"Content-Type": "application/json"}
        )
        return self._open(r, TTS_TIMEOUT_S)

    def fetch_audio(self, url: str) -> bytes:
        """Download an audio file (agri mp3 or forum attachment)."""
        return self._open(urllib.request.Request(url), self.timeout)

    # --- helpers ------------------------------------------------------------

    def _forum_post(self, p: dict) -> ForumPost:
        files = p.get("files") or []
        audio = next((f for f in files if f.get("content_type", "").startswith("audio/")), None)
        images = [self._abs(f["file_urlpath"]) for f in files if f.get("content_type", "").startswith("image/")]
        author = (p.get("author") or {}).get("name", "").strip()
        created_at = _parse_dt(p["created_at"])
        return ForumPost(
            id=p["id"],
            title=p.get("title") or "",
            text=p.get("text") or "",
            author=author,
            created_at=created_at,
            parent_id=p.get("parent_id"),
            audio_url=self._abs(audio["file_urlpath"]) if audio else None,
            speech=None if audio else self.speech(_forum_tts_text(p, author, created_at)),
            image_urls=images,
        )

    def _abs(self, path: str | None) -> str | None:
        if not path:
            return None
        return urllib.parse.urljoin(self.origin + "/", path)

    def _get_json(self, path: str):
        raw = self._open(urllib.request.Request(self.base_url + path), self.timeout)
        return json.loads(raw)

    def _open(self, req: urllib.request.Request, timeout: float) -> bytes:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError) as e:
            raise ApiError(f"{req.get_method()} {req.full_url}: {e}") from e


def _parse_dt(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _forum_tts_text(p: dict, author: str, created_at: datetime) -> str:
    """title, "posted by <author> on <date>", text — in French for the fr voice."""
    lines = []
    if p.get("title"):
        lines.append(p["title"])
    lines.append(f"Publié par {author or 'un anonyme'} le {created_at:%d/%m/%Y}.")
    if p.get("text"):
        lines.append(p["text"])
    return "\n".join(lines)
