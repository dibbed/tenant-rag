"""Bilingual (English & Persian) text normalization, tokenization, and fact extraction.

Shared across retrieval, semantic cache fact-safety guards, and evaluation metrics
to keep Unicode, numeral, ZWNJ, and polarity handling consistent.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

_DIGIT_TRANS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
    "01234567890123456789",
)
_CHAR_TRANS = str.maketrans(
    {
        "ي": "ی",
        "ى": "ی",
        "ك": "ک",
        "ة": "ه",
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ۀ": "ه",
        "\u0640": "",  # tatweel / kashida
        "\u200f": " ",
        "\u200e": " ",
    }
)

_PUNCT_RE = re.compile(
    r"[\u200c\u061f\u061b\u060c\u3002\uff01\uff1f\.,!?:;\(\)\[\]\{\}\|/\\\"'`~@#$%^&*+=<>-]"
)
_TOKEN_RE = re.compile(r"[a-z0-9\u0600-\u06ff]+(?:[._-][a-z0-9\u0600-\u06ff]+)*")

_EN_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "their",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "will",
        "with",
    }
)

_FA_STOPWORDS = frozenset(
    {
        "از",
        "است",
        "اگر",
        "اما",
        "ان",
        "این",
        "با",
        "بر",
        "برای",
        "به",
        "تا",
        "چگونه",
        "چرا",
        "چند",
        "چه",
        "چیست",
        "در",
        "را",
        "شد",
        "شده",
        "شود",
        "کند",
        "که",
        "می",
        "ها",
        "های",
        "هایی",
        "هم",
        "میکند",
        "می‌کند",
        "میشود",
        "می‌شود",
        "میشوند",
        "می‌شوند",
        "و",
        "یا",
        "یک",
    }
)

_NEGATION_WORDS = frozenset(
    {
        "no",
        "not",
        "never",
        "neither",
        "nor",
        "none",
        "nothing",
        "without",
        "cannot",
        "cant",
        "dont",
        "doesnt",
        "didnt",
        "isnt",
        "arent",
        "wont",
        "wouldnt",
        "shouldnt",
        "mustnt",
        "disallow",
        "disallowed",
        "disable",
        "disabled",
        "deny",
        "denied",
        "forbid",
        "forbidden",
        "prohibit",
        "prohibited",
        "exempt",
        "exclude",
        "excluded",
        "نه",
        "نیست",
        "نیستند",
        "ندارد",
        "ندارند",
        "نباید",
        "نشود",
        "نمی",
        "نمیشود",
        "نمی‌شود",
        "نمیتواند",
        "نمی‌تواند",
        "ممنوع",
        "غیرمجاز",
        "غیرفعال",
        "بدون",
        "عدم",
        "حذف",
        "لغو",
    }
)

_CONTRAST_ANTONYMS: tuple[frozenset[str], ...] = (
    frozenset({"allow", "allowed", "permit", "permitted", "مجاز"}),
    frozenset({"deny", "denied", "forbid", "forbidden", "prohibit", "prohibited", "ممنوع", "غیرمجاز"}),
    frozenset({"enable", "enabled", "فعال"}),
    frozenset({"disable", "disabled", "غیرفعال"}),
    frozenset({"minimum", "min", "atleast", "حداقل"}),
    frozenset({"maximum", "max", "atmost", "حداکثر"}),
    frozenset({"before", "prior", "until", "قبل", "پیش"}),
    frozenset({"after", "since", "following", "بعد", "پس"}),
    frozenset({"include", "included", "including", "شامل"}),
    frozenset({"exclude", "excluded", "excluding", "بدون", "مستثنی"}),
    frozenset({"increase", "increased", "raise", "افزایش"}),
    frozenset({"decrease", "decreased", "reduce", "lower", "کاهش"}),
)


def strip_diacritics(text: str) -> str:
    """Strip combining marks/diacritics cleanly."""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch)
    )


def normalize_bilingual_text(text: str, *, replace_zwnj: bool = True) -> str:
    """Normalize English/Persian/Arabic text, digits, ZWNJ, and diacritics."""
    cleaned = strip_diacritics(text or "")
    cleaned = unicodedata.normalize("NFKC", cleaned)
    cleaned = cleaned.translate(_DIGIT_TRANS).translate(_CHAR_TRANS)
    if replace_zwnj:
        cleaned = cleaned.replace("\u200c", " ")
    cleaned = cleaned.lower()
    return re.sub(r"\s+", " ", cleaned).strip()


def stem_bilingual_token(token: str) -> str:
    """Lightweight inflection stemmer for English and Persian lexical matching."""
    tok = (token or "").strip()
    if len(tok) <= 3 or any(ch.isdigit() for ch in tok):
        return tok
    # Strip longer Persian plural/derivational suffixes first (preserve >= 3 chars root)
    for suf in ("هایی", "های", "ها", "ترین", "تر", "ان", "ی"):
        if tok.endswith(suf) and len(tok) - len(suf) >= 3:
            tok = tok[: -len(suf)]
            break
    # English plural and common suffix normalization
    if tok.endswith("ies") and len(tok) > 5:
        return tok[:-3] + "y"
    if tok.endswith("ation") and len(tok) > 7:
        return tok[:-5]
    if tok.endswith("tion") and len(tok) > 6:
        return tok[:-4]
    if tok.endswith("ment") and len(tok) > 6:
        return tok[:-4]
    if tok.endswith("ing") and len(tok) > 6:
        return tok[:-3]
    if tok.endswith("ed") and len(tok) > 5:
        return tok[:-2]
    if tok.endswith("es") and len(tok) > 5:
        return tok[:-2]
    if tok.endswith("s") and not tok.endswith("ss") and len(tok) > 4:
        return tok[:-1]
    return tok


def tokenize_for_search(
    text: str,
    *,
    remove_stopwords: bool = True,
    keep_negations: bool = True,
) -> list[str]:
    """Tokenize English & Persian text while preserving numbers, codes, and compound sub-tokens."""
    normalized = normalize_bilingual_text(text, replace_zwnj=True)
    # Collapse common contractions (can't -> cant) before tokenization so negation cues match
    normalized = normalized.replace("'", "")
    raw_tokens = _TOKEN_RE.findall(normalized)
    tokens: list[str] = []

    def _maybe_append(candidate: str) -> None:
        clean_tok = candidate.strip("._-")
        if not clean_tok:
            return
        is_neg = clean_tok in _NEGATION_WORDS
        if is_neg and keep_negations:
            tokens.append(clean_tok)
            return
        if remove_stopwords and (clean_tok in _EN_STOPWORDS or clean_tok in _FA_STOPWORDS):
            return
        has_digit = any(ch.isdigit() for ch in clean_tok)
        if has_digit or len(clean_tok) >= 2:
            tokens.append(clean_tok)

    for tok in raw_tokens:
        clean_tok = tok.strip("._-")
        if not clean_tok:
            continue
        _maybe_append(clean_tok)
        if any(sep in clean_tok for sep in (".", "_", "-")):
            for part in re.split(r"[._-]+", clean_tok):
                if part and part != clean_tok:
                    _maybe_append(part)
    return tokens


def extract_fact_signature(text: str) -> dict[str, Any]:
    """Extract numbers, versions, dates, polarity, and contrast markers for cache safety."""
    normalized = normalize_bilingual_text(text, replace_zwnj=True).replace("'", "")

    # Versions/dates/numeric spans normalized as sorted unique strings
    versions = sorted(set(re.findall(r"\bv?\d+(?:\.\d+)+\b", normalized)))
    dates = sorted(
        set(
            re.findall(
                r"\b(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|q[1-4](?:\s*\d{4})?|(?:19|20|13|14)\d{2})\b",
                normalized,
            )
        )
    )
    numbers = sorted(set(re.findall(r"\b\d+(?:\.\d+)?%?\b", normalized)))
    alnum_codes = sorted(
        set(re.findall(r"\b(?:[a-z]+\d+[a-z0-9]*|\d+[a-z]+[a-z0-9]*)\b", normalized))
    )

    tokens = tokenize_for_search(normalized, remove_stopwords=False, keep_negations=True)
    negation_terms = sorted({t for t in tokens if t in _NEGATION_WORDS})
    # Also catch Persian prefix negation like "نمی" stuck to verb without space
    for tok in re.findall(r"[\u0600-\u06ff]+", normalized):
        if tok.startswith(("نمی", "نمي", "غیر")) and len(tok) > 3 and tok not in negation_terms:
            negation_terms.append(tok[:3])
    negation_terms = sorted(set(negation_terms))

    contrast_groups: list[int] = []
    token_set = set(tokens)
    for idx, group in enumerate(_CONTRAST_ANTONYMS):
        if token_set.intersection(group):
            contrast_groups.append(idx)

    return {
        "numbers": numbers,
        "versions": versions,
        "dates": dates,
        "alnum_codes": alnum_codes,
        "negated": bool(negation_terms),
        "negation_terms": negation_terms,
        "contrast_groups": sorted(set(contrast_groups)),
    }


def are_fact_signatures_compatible(
    query_sig: dict[str, Any], entry_sig: dict[str, Any]
) -> bool:
    """Return True only when two queries share compatible numbers, dates, polarity, and constraints."""
    for field in ("numbers", "versions", "dates", "alnum_codes"):
        if list(query_sig.get(field) or []) != list(entry_sig.get(field) or []):
            return False

    if bool(query_sig.get("negated")) != bool(entry_sig.get("negated")):
        return False

    if list(query_sig.get("negation_terms") or []) != list(
        entry_sig.get("negation_terms") or []
    ):
        return False

    return list(query_sig.get("contrast_groups") or []) == list(
        entry_sig.get("contrast_groups") or []
    )
