"""
Pengolahan teks ulasan (data TIDAK TERSTRUKTUR -> kolom TERSTRUKTUR).

Metode: leksikon domain (dapat dijelaskan & deterministik)
  1. normalisasi: huruf kecil, slang -> baku ("bgt" -> "banget", "ga" -> "tidak")
  2. pecah per klausa (koma, titik, "tapi") karena satu ulasan bisa memuji DAN mengeluh
  3. skor tiap klausa = jumlah bobot kata sentimen
       - negasi ("tidak", "kurang") membalik tanda kata sesudahnya (maks. 2 kata)
       - penguat ("banget") mengalikan bobot kata sebelumnya 1,5x
  4. aspek klausa ditentukan dari kata kunci; tanda skor klausa = dipuji (+1) / dikeluhkan (-1)
  5. skor ulasan = jumlah skor klausa / 2, dibatasi -1..1
       label: > 0,15 positif | < -0,15 negatif | sisanya netral
"""

from __future__ import annotations

import re

SLANG = {
    "bgt": "banget", "bgtt": "banget", "ga": "tidak", "gak": "tidak", "gk": "tidak", "nggak": "tidak",
    "tdk": "tidak", "yg": "yang", "skrg": "sekarang", "dkt": "dekat", "pake": "pakai", "cepet": "cepat",
    "mantul": "mantap", "rame": "ramai", "rame2": "ramai", "enakk": "enak", "antri": "antre",
    "nunggu": "menunggu", "kemahalan": "mahal", "dikit": "sedikit", "jd": "jadi", "sm": "sama",
}

LEXICON = {
    # positif
    "enak": 1.0, "mantap": 1.0, "juara": 1.0, "nyaman": 1.0, "cozy": 1.0, "kenceng": 0.5, "adem": 0.5,
    "estetik": 0.5, "ramah": 1.0, "sopan": 0.5, "friendly": 1.0, "cepat": 1.0, "terjangkau": 1.0,
    "worth": 1.0, "bersih": 1.0, "recommended": 1.0, "konsisten": 0.5, "smooth": 0.5, "pas": 0.5,
    "balik": 0.5, "suka": 1.0, "puas": 1.0, "enak2": 1.0,
    # negatif
    "hambar": -1.0, "encer": -1.0, "keras": -1.0, "sempit": -0.5, "berisik": -1.0, "jutek": -1.0,
    "salah": -1.0, "lama": -1.0, "lambat": -1.0, "antre": -0.5, "menunggu": -0.5, "mahal": -1.0,
    "kotor": -1.0, "lengket": -1.0, "kecewa": -1.0, "sedikit": -0.5, "basi": -1.0, "naik": -0.3,
    "diperbaiki": -0.5, "dibenahi": -0.5,
}
NEGATORS = {"tidak", "kurang", "bukan", "belum"}
INTENSIFIERS = {"banget", "sekali", "parah"}
EMOJI = {"👍": 0.5, "🔥": 0.5, "😞": -1.0, "😡": -1.0, "❤": 0.5}

ASPECTS = {
    "rasa": {"enak", "rasa", "rasanya", "hambar", "encer", "strong", "smooth", "manis", "manisnya", "keras",
             "juara", "kopinya", "kopi", "matcha", "croissantnya", "esnya", "basi", "arennya", "kejunya"},
    "harga": {"harga", "harganya", "mahal", "murah", "terjangkau", "worth"},
    "pelayanan": {"pelayanan", "pelayanannya", "ramah", "jutek", "barista", "baristanya", "kasir",
                  "kasirnya", "salah", "sopan", "friendly", "mbaknya", "masnya"},
    "kecepatan": {"antre", "lama", "lambat", "cepat", "menunggu", "menit", "pesanan", "pesanannya"},
    "suasana": {"tempat", "tempatnya", "nyaman", "cozy", "wifi", "berisik", "sempit", "estetik",
                "nongkrong", "colokan", "adem", "nugas", "suasananya"},
    "kebersihan": {"bersih", "kotor", "lengket", "toilet", "toiletnya", "lantainya", "meja"},
}
ASPECT_NAMES = list(ASPECTS)


def normalize(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"(\w)\1{2,}", r"\1\1", t)                 # "enakkkk" -> "enakk"
    words = re.findall(r"[a-z0-9]+|[,.!?;]|[^\w\s]", t)
    return " ".join(SLANG.get(w, w) for w in words)


def _clauses(norm: str) -> list[list[str]]:
    parts = re.split(r"[,.!?;]| tapi | namun ", norm)
    return [p.split() for p in parts if p.strip()]


def analyze(text: str) -> dict:
    """-> {text_clean, word_count, sentiment_score, sentiment_label, asp_<aspek>: -1/0/1}"""
    raw = text or ""
    result = {"text_clean": None, "word_count": 0, "sentiment_score": None, "sentiment_label": None,
              **{f"asp_{a}": 0 for a in ASPECT_NAMES}}
    if not raw.strip():
        return result
    emoji_score = sum(v for e, v in EMOJI.items() if e in raw)
    norm = normalize(raw)
    total = emoji_score
    aspect_scores = {a: 0.0 for a in ASPECT_NAMES}
    for words in _clauses(norm):
        score = 0.0
        for i, w in enumerate(words):
            if w not in LEXICON:
                continue
            v = LEXICON[w]
            if any(p in NEGATORS for p in words[max(0, i - 2):i]):
                v = -v
            if i + 1 < len(words) and words[i + 1] in INTENSIFIERS:
                v *= 1.5
            score += v
        total += score
        for a, keys in ASPECTS.items():
            if score != 0 and keys.intersection(words):
                aspect_scores[a] += score
    s = max(-1.0, min(1.0, total / 2.0))
    result.update(
        text_clean=norm,
        word_count=len([w for w in norm.split() if w.isalnum()]),
        sentiment_score=round(s, 2),
        sentiment_label="positif" if s > 0.15 else ("negatif" if s < -0.15 else "netral"),
        **{f"asp_{a}": (1 if v > 0 else -1 if v < 0 else 0) for a, v in aspect_scores.items()},
    )
    return result
