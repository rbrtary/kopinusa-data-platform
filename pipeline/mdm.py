"""
Master Data Management: mencocokkan nama dari berbagai sistem ke master (golden record).

Produk/outlet:  1) crosswalk yang disetujui steward (ref.product_alias)
                2) cocok tepat setelah normalisasi teks
                3) fuzzy matching (rapidfuzz): >= 90 otomatis, 75-89 antrean steward, < 75 ditolak
Pelanggan:      nomor HP -> format E.164 -> hash SHA-256 (pseudonim) -> satu identitas
"""

from __future__ import annotations

import hashlib
import re

from rapidfuzz import fuzz, process

from pipeline.common import CUSTOMER_SALT

AUTO_THRESHOLD = 90.0
REVIEW_THRESHOLD = 75.0

# Sinonim & ejaan yang sering muncul di sistem kasir/aplikasi (kamus normalisasi)
TOKEN_MAP = {
    "es": "iced", "ice": "iced", "iced": "iced", "dingin": "iced", "i": "iced",
    "panas": "hot", "hot": "hot", "h": "hot",
    "kopsu": "kopi susu", "coklat": "cokelat", "cafe": "caffe", "capucino": "cappuccino",
    "cappucino": "cappuccino", "amerikano": "americano", "mi": "mie", "pisgor": "pisang goreng",
    "nasgor": "nasi goreng", "cokju": "cokelat keju", "croisant": "croissant", "donut": "donat",
    "machiato": "macchiato", "mocca": "mocha", "espreso": "espresso", "green": "matcha",
}
STOPWORDS = {"best", "seller"}


def norm_text(s: str) -> str:
    s = (s or "").lower()
    s = s.replace("green tea latte", "matcha latte").replace("(h)", " hot ").replace("(i)", " iced ")
    s = re.sub(r"[^0-9a-z]+", " ", s)
    toks = []
    for t in s.split():
        t = TOKEN_MAP.get(t, t)
        toks.extend(x for x in t.split() if x not in STOPWORDS)
    return " ".join(toks).strip()


def temp_of(alias_norm: str) -> str | None:
    toks = set(alias_norm.split())
    if "iced" in toks:
        return "Iced"
    if "hot" in toks:
        return "Hot"
    return None


class ProductMatcher:
    def __init__(self, master: list[dict], curated: dict[str, str]):
        """master: [{product_code, product_name, temperature}], curated: {alias_norm: product_code}"""
        self.curated = dict(curated)
        self.temp = {m["product_code"]: m["temperature"] for m in master}
        self.keys = {}
        for m in master:
            t = {"Hot": " hot", "Iced": " iced"}.get(m["temperature"], "")
            self.keys[m["product_code"]] = norm_text(m["product_name"]) + t
        self.exact = {v: k for k, v in self.keys.items()}
        # menu yang punya dua varian (Hot & Iced) -> nama tanpa keterangan suhu dianggap ambigu
        by_name: dict[str, set] = {}
        for m in master:
            by_name.setdefault(m["product_name"], set()).add(m["temperature"])
        self.two_variant = {m["product_code"] for m in master if len(by_name[m["product_name"]]) > 1}
        self.cache: dict[str, tuple] = {}
        self.review: dict[str, tuple] = {}   # alias_norm -> (kandidat terbaik, skor) untuk steward

    def match(self, raw: str) -> tuple[str | None, str, float]:
        """-> (product_code | None, metode, skor)"""
        a = norm_text(raw)
        if a in self.cache:
            return self.cache[a]
        if a in self.curated:
            res = (self.curated[a], "curated", 100.0)
        elif a in self.exact:
            res = (self.exact[a], "exact", 100.0)
        else:
            want = temp_of(a)
            cands = {c: k for c, k in self.keys.items() if want is None or self.temp[c] in (want, "-")}
            best = process.extractOne(a, cands, scorer=fuzz.token_set_ratio)
            code, score = (best[2], float(best[1])) if best else (None, 0.0)
            # nama tanpa keterangan panas/dingin untuk menu yang punya dua varian = ambigu
            if want is None and code in self.two_variant:
                score = min(score, 85.0)
            method = "fuzzy" if score >= AUTO_THRESHOLD else ("review" if score >= REVIEW_THRESHOLD else "reject")
            res = (code if method == "fuzzy" else None, method, round(score, 1))
            if method != "fuzzy":
                self.review[a] = (code, round(score, 1))
        self.cache[a] = res
        return res


OUTLET_NOISE = {"semarang", "smg", "solo", "surakarta", "jogja", "yogya", "yogyakarta", "jogjakarta",
                "dkt", "dekat", "undip", "ugm", "cabang", "outlet"}


class OutletMatcher:
    """Mencocokkan label outlet bebas ('kopinusa tembalang (dkt undip)') ke kode outlet.
    Nama kota & kata pengisi diabaikan karena nama area sudah unik per outlet."""

    def __init__(self, outlets: list[dict], curated: dict[str, str] | None = None):
        self.keys = {o["outlet_code"]: self._clean(o["outlet_name"]) for o in outlets}
        self.curated = curated or {}
        self.cache: dict[str, tuple] = {}

    @staticmethod
    def _clean(raw: str) -> str:
        a = norm_text(re.sub(r"(?i)kopi\s*nusa|kopinusa", " ", raw or ""))
        return " ".join(t for t in a.split() if t not in OUTLET_NOISE)

    def match(self, raw: str) -> tuple[str | None, str, float]:
        a = self._clean(raw)
        if a in self.cache:
            return self.cache[a]
        if a in self.curated:
            res = (self.curated[a], "curated", 100.0)
        else:
            best = process.extractOne(a, self.keys, scorer=fuzz.token_set_ratio)
            code, score = (best[2], float(best[1])) if best else (None, 0.0)
            method = "fuzzy" if score >= AUTO_THRESHOLD else ("review" if score >= REVIEW_THRESHOLD else "reject")
            res = (code if method == "fuzzy" else None, method, round(score, 1))
        self.cache[a] = res
        return res


# --------------------------------------------------------------------------- pelanggan
PHONE_RE = re.compile(r"^\+628\d{8,11}$")


def normalize_phone(raw) -> str | None:
    """'0812-3456-7890' / '+6281234567890' / '62812...' -> '+6281234567890' (E.164) atau None."""
    if raw is None:
        return None
    d = re.sub(r"\D", "", str(raw))
    if not d:
        return None
    if d.startswith("62"):
        d = d[2:]
    elif d.startswith("0"):
        d = d[1:]
    e164 = "+62" + d
    return e164 if PHONE_RE.match(e164) else None


def customer_hash(e164: str) -> str:
    return hashlib.sha256((CUSTOMER_SALT + e164).encode()).hexdigest()
