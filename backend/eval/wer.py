"""Word Error Rate (and Character Error Rate) with language-aware normalisation.

WER = (substitutions + deletions + insertions) / words in the reference.

Normalisation removes differences that are not recognition errors (case,
punctuation, Arabic diacritics and letter variants), so the score reflects
words heard wrongly. Raw (unnormalised) WER is reported too, which also
penalises punctuation and casing.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_AR_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
_AR_TATWEEL = "ـ"
_PUNCT = re.compile(r"[^\w\s'%$€£@.\-]|[.\-](?!\d)|(?<!\d)[.\-]|'(?!\w)|(?<!\w)'")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_CHAR_LANGS = {"zh", "ja"}


def normalize(text: str, language: str | None = None) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    if language == "ar" or re.search(r"[؀-ۿ]", text):
        text = _AR_DIACRITICS.sub("", text).replace(_AR_TATWEEL, "")
        text = re.sub("[إأآٱ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
        text = text.replace("،", " ").replace("؟", " ").replace("؛", " ")
        text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    text = _THOUSANDS.sub("", text)
    text = _PUNCT.sub(" ", text)
    return " ".join(text.split())


def tokens(text: str, language: str | None) -> list[str]:
    if language in _CHAR_LANGS:
        return [c for c in text if not c.isspace()]
    return text.split()


@dataclass
class ErrorCounts:
    substitutions: int = 0
    deletions: int = 0
    insertions: int = 0
    reference_length: int = 0

    @property
    def errors(self) -> int:
        return self.substitutions + self.deletions + self.insertions

    @property
    def rate(self) -> float:
        if self.reference_length == 0:
            return 0.0 if self.errors == 0 else 1.0
        return self.errors / self.reference_length

    def __add__(self, other: "ErrorCounts") -> "ErrorCounts":
        return ErrorCounts(
            self.substitutions + other.substitutions,
            self.deletions + other.deletions,
            self.insertions + other.insertions,
            self.reference_length + other.reference_length,
        )


def align(ref: list[str], hyp: list[str]) -> ErrorCounts:
    """Levenshtein alignment, returning the error breakdown."""
    n, m = len(ref), len(hyp)
    # dp[i][j] = (cost, subs, dels, ins)
    prev = [(j, 0, 0, j) for j in range(m + 1)]
    for i in range(1, n + 1):
        cur = [(i, 0, i, 0)]
        for j in range(1, m + 1):
            if ref[i - 1] == hyp[j - 1]:
                cur.append(prev[j - 1])
                continue
            s, d, ins = prev[j - 1], prev[j], cur[j - 1]
            best = min(
                (s[0] + 1, s[1] + 1, s[2], s[3]),
                (d[0] + 1, d[1], d[2] + 1, d[3]),
                (ins[0] + 1, ins[1], ins[2], ins[3] + 1),
            )
            cur.append(best)
        prev = cur
    _, subs, dels, ins = prev[m]
    return ErrorCounts(subs, dels, ins, n)


def wer(reference: str, hypothesis: str, language: str | None = None, normalise: bool = True) -> ErrorCounts:
    if normalise:
        reference, hypothesis = normalize(reference, language), normalize(hypothesis, language)
    return align(tokens(reference, language), tokens(hypothesis, language))
