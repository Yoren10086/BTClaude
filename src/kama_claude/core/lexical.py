from __future__ import annotations

import re
import unicodedata

_HAN = re.compile(r"([\u3400-\u9fff\U00020000-\U000323af]+)")
_WORD = re.compile(r"[^\W_]+")


def normalized_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def lexical_terms(text: str) -> set[str]:
    terms: set[str] = set()
    for index, part in enumerate(_HAN.split(normalized_text(text))):
        if index % 2:
            terms.update(part)
            terms.update(part[i:i + 2] for i in range(len(part) - 1))
        else:
            terms.update(_WORD.findall(part))
    return terms
