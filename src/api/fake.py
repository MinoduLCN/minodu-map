"""Offline stand-in for MinoduClient (`--api fake`).

Same methods as MinoduClient, backed by built-in sample data. Audio is a
generated WAV tone — a different pitch per item, so you can hear which one is
playing — and each call waits FAKE_API_DELAY_S so the loading animation shows.
"""

from __future__ import annotations

import io
import math
import struct
import time
import wave
from datetime import datetime, timedelta, timezone

from api.client import ApiError
from api.models import AgriPost, ForumPost, TtsRequest, Weather
from config import FAKE_API_DELAY_S, FAKE_AUDIO_S

_AGRI_TITLES = [
    "Biopesticides contre les ravageurs du chou",
    "Compost à partir des boues de vidange",
    "Inventaire des plantes alimentaires à Kara",
    "Semis du maïs en saison des pluies",
    "Lutte contre la chenille légionnaire",
    "Conservation du niébé après la récolte",
    "Irrigation goutte à goutte maraîchère",
    "Fertilisation organique du sorgho",
    "Rotation des cultures igname et arachide",
    "Protection des greniers contre les rongeurs",
    "Paillage pour garder l'humidité du sol",
    "Choix des semences améliorées de riz",
    "Culture du soja sur sols pauvres",
    "Traitement naturel du mildiou",
    "Récolte et séchage du piment",
    "Élevage de poulets locaux en parcours",
    "Haies vives contre l'érosion",
    "Calendrier cultural de la région Kara",
    "Gestion de l'eau dans les bas-fonds",
    "Transformation du manioc en gari",
    "Préparation du purin d'ortie",
    "Greffage des manguiers",
    "Culture de l'oignon en contre-saison",
    "Stockage du maïs en sacs hermétiques",
    "Lutte contre le striga dans le sorgho",
    "Plantation de l'anacardier",
    "Entretien des jeunes plants de teck",
    "Apiculture et pollinisation des cultures",
    "Production de semences de gombo",
    "Fabrication de fumier de petits ruminants",
    "Association maïs et niébé",
    "Culture du fonio sur sols sableux",
    "Lutte contre les termites au champ",
    "Démarrage d'une pépinière de tomates",
    "Récolte du karité et extraction du beurre",
    "Vaccination des volailles contre Newcastle",
    "Alimentation des chèvres en saison sèche",
    "Zaï et demi-lunes pour retenir l'eau",
    "Culture de l'arachide en ligne",
    "Conservation des tubercules d'igname",
    "Lutte contre la mouche des fruits",
    "Utilisation du neem comme insecticide",
    "Pisciculture en étang familial",
    "Culture de la patate douce à chair orange",
    "Désherbage manuel et sarclage",
    "Prévention des feux de brousse",
    "Production de jus de bissap",
    "Agroforesterie avec le moringa",
    "Analyse simple de la qualité du sol",
    "Labour en courbes de niveau",
    "Culture du riz pluvial de plateau",
    "Fabrication d'un séchoir solaire",
    "Élevage de lapins en clapier",
    "Gestion des résidus de récolte",
    "Culture du haricot vert pour le marché",
    "Soins aux bovins contre les tiques",
    "Production de compost en tas",
    "Culture du gingembre",
    "Lutte contre les pucerons du chou",
    "Vente groupée en coopérative",
    "Fabrication de savon au beurre de karité",
    "Culture de l'aubergine africaine",
    "Récupération de l'eau de pluie",
    "Utilisation de la fiente de volaille",
    "Prévisions météo et calendrier des semis",
]

_FORUM_POSTS = [
    ("Bienvenue", "Afi", "Bonjour à tous, bienvenue sur le forum de Kara !", False),
    ("Pluie", "Komlan", "Il a beaucoup plu cette nuit à Pya, faites attention aux champs en pente.", False),
    ("", "Essowè", "", True),  # voice message
    ("Semences", "Mawuli", "Qui a encore des semences de niébé à échanger ?", False),
    ("Marché", "Abla", "Le prix du maïs a baissé au marché de Kara cette semaine.", False),
]


class FakeClient:
    tts_url = "fake://tts"

    def __init__(self) -> None:
        self.base_url = "fake://api"

    def agri_posts(self) -> list[AgriPost]:
        _wait()
        return [
            AgriPost(
                id=i + 1,
                title=title,
                description=title,
                author="Équipe Minodu",
                category="PLANTES",
                category_kb="saamirè",
                audio_url_fr=f"fake://agri/fr/{i}",
                audio_url_kb=f"fake://agri/kb/{i}",
            )
            for i, title in enumerate(_AGRI_TITLES)
        ]

    def forum_posts(self, limit: int = 50) -> list[ForumPost]:
        _wait()
        now = datetime.now(timezone.utc)
        posts = []
        for i, (title, author, text, voice) in enumerate(_FORUM_POSTS[:limit]):
            created_at = now - timedelta(days=len(_FORUM_POSTS) - i)
            spoken = "\n".join(filter(None, [title, f"Publié par {author} le {created_at:%d/%m/%Y}.", text]))
            posts.append(
                ForumPost(
                    id=i + 1,
                    title=title,
                    text=text,
                    author=author,
                    created_at=created_at,
                    parent_id=None,
                    audio_url=f"fake://forum/{i}" if voice else None,
                    speech=None if voice else self.speech(spoken),
                )
            )
        return posts

    def current_weather(self) -> Weather:
        _wait()
        description = "Bonjour, agriculteurs de Kara ! Il fait 27 degrés, l'humidité est élevée et la pluie est probable."
        return Weather(
            id=1,
            created_at=datetime.now(timezone.utc),
            temperature=27.0,
            humidity=78.0,
            pressure=1012.0,
            wind_direction=225.0,
            wind_speed=2.0,
            description=description,
            speech=self.speech(description),
        )

    def speech(self, text: str, language: str = "fr") -> TtsRequest:
        return TtsRequest(url=self.tts_url, text=text, language=language)

    def synthesize(self, req: TtsRequest) -> bytes:
        _wait()
        return _tone(330 + len(req.text) % 200)

    def fetch_audio(self, url: str) -> bytes:
        _wait()
        if not url.startswith("fake://"):
            raise ApiError(f"FakeClient cannot fetch {url}")
        index = int(url.rsplit("/", 1)[1])
        base = 300 if "/kb/" in url else 440
        return _tone(base + 40 * index)


def _wait() -> None:
    time.sleep(FAKE_API_DELAY_S)


def _tone(freq: float, seconds: float = FAKE_AUDIO_S, rate: int = 22050) -> bytes:
    """Mono 16-bit WAV: a sine tone with short fades so it doesn't click."""
    n = int(seconds * rate)
    fade = int(0.05 * rate)
    frames = bytearray()
    for i in range(n):
        env = min(1.0, i / fade, (n - i) / fade)
        frames += struct.pack("<h", int(8000 * env * math.sin(2 * math.pi * freq * i / rate)))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    return buf.getvalue()
