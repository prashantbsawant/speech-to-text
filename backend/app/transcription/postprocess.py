"""Transcript assembly and quality checks.

This step never rewrites, summarises or "improves" what was said. The model's
words are kept exactly; we only:

* tidy whitespace and join chunk transcripts in recording order;
* flag signs of unreliable output (repetition loops, text far denser than the
  speech it came from) as warnings, so the user is asked to review them rather
  than the output being silently "fixed".

Filler-word removal is done by the model itself in Clean mode
(transcript_mode="clean"); Verbatim mode keeps fillers and repetitions.
"""

from __future__ import annotations

import re
import unicodedata

_WS = re.compile(r"\s+")
_NO_SPACE_LANGS = {"zh", "ja"}


def tidy(text: str) -> str:
    text = unicodedata.normalize("NFC", text)
    # Strip control characters except ordinary whitespace.
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    return _WS.sub(" ", text).strip()


def _is_cjk(ch: str) -> bool:
    name = unicodedata.name(ch, "")
    return name.startswith(("CJK", "HIRAGANA", "KATAKANA")) or ch in "。、！？「」"


def join_segments(segments: list[str], language: str | None = None) -> str:
    """Join chunk transcripts in order. CJK text is joined without spaces."""
    out = ""
    for seg in (tidy(s) for s in segments):
        if not seg:
            continue
        if not out:
            out = seg
        elif language in _NO_SPACE_LANGS or (_is_cjk(out[-1]) and _is_cjk(seg[0])):
            out += seg
        else:
            out += " " + seg
    return out


def repetition_loop(text: str, min_repeats: int = 4) -> bool:
    """True if some 1-6 word phrase repeats back-to-back `min_repeats`+ times.

    That is the signature of a decoder loop. Natural speech does it rarely; when it
    does happen in verbatim speech the user is still shown the text, only warned.
    """
    words = text.lower().split()
    for n in range(1, 7):
        if len(words) < n * min_repeats:
            break
        run = 1
        for i in range(n, len(words) - n + 1, n):
            if words[i : i + n] == words[i - n : i]:
                run += 1
                if run >= min_repeats:
                    return True
            else:
                run = 1
    # Character-level loop for languages written without spaces.
    return bool(re.search(r"(.{2,12}?)\1{%d,}" % (min_repeats + 2), text.replace(" ", "")))


def quality_warnings(text: str, speech_seconds: float) -> list[str]:
    warnings: list[str] = []
    if text and repetition_loop(text):
        warnings.append("repetition")
    # Fast speech is ~25 characters/second including spaces; well beyond that means
    # text that the audio does not account for.
    if speech_seconds > 0 and len(text) / speech_seconds > 45:
        warnings.append("dense_output")
    return warnings
