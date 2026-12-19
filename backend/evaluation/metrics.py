"""Pure benchmark metrics. Binary relevance is defined by labeled passage IDs."""
import math
import re
import statistics
from typing import Iterable, Sequence


def retrieval_metrics(ranked: Sequence[str], relevant: set[str], k: int) -> dict | None:
    if k < 1:
        raise ValueError("k must be positive")
    if not relevant:
        return None  # unanswerable cases have no defined gold retrieval recall
    seen = set()
    gains = []
    for passage_id in ranked[:k]:
        gains.append(int(passage_id in relevant and passage_id not in seen))
        seen.add(passage_id)
    hits = sum(gains)
    first = next((i for i, gain in enumerate(gains, start=1) if gain), None)
    dcg = sum(gain / math.log2(rank + 1) for rank, gain in enumerate(gains, start=1))
    ideal = sum(1 / math.log2(rank + 1) for rank in range(1, min(k, len(relevant)) + 1))
    return {
        "recall": hits / len(relevant),
        "precision": hits / k,  # missing positions count as non-relevant
        "mrr": 1 / first if first else 0.0,
        "ndcg": dcg / ideal,
        "hit": float(bool(hits)),
        "first_relevant_rank": first,
    }


def mean(values: Iterable[float]) -> float | None:
    numbers = list(values)
    return statistics.fmean(numbers) if numbers else None


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Linear interpolation between adjacent ordered observations."""
    if not 0 <= fraction <= 1:
        raise ValueError("fraction out of range")
    if not values:
        return None
    data = sorted(values)
    position = (len(data) - 1) * fraction
    lo = math.floor(position)
    hi = math.ceil(position)
    return data[lo] + (position - lo) * (data[hi] - data[lo])


def normalized_words(value: str) -> str:
    # Preserve a leading negative numeric sign so -18 is not matched by +18.
    value = re.sub(r"(?<!\w)[−-](?=\d)", " minus ", value.casefold())
    return " ".join(re.findall(r"[^\W_]+", value, re.UNICODE))


def contains_phrase(text: str, phrase: str) -> bool:
    needle = normalized_words(phrase)
    return bool(needle) and f" {needle} " in f" {normalized_words(text)} "


def answer_checks(
    answer: str, ranked: Sequence[str], relevant: set[str],
    required_groups: Sequence[Sequence[str]],
) -> dict:
    """Reference-based checks, NOT semantic correctness or entailment.

    Each required group has alternative acceptable phrases. Evaluate whether
    at least one appears; negation and contradictory statements can fool this.
    Citation checks judge marker range and gold passage membership only.
    """
    # Oversized numeric markers are invalid, represented as -1 to avoid
    # unbounded integer conversion. Repeated markers are counted once.
    cited = list(dict.fromkeys(
        int(value) if len(value) <= 9 else -1
        for value in re.findall(r"\[Source\s+([0-9]+)\]", answer, re.I)
    ))
    valid = [number for number in cited if 1 <= number <= len(ranked)]
    relevant_citations = [number for number in valid if ranked[number - 1] in relevant]
    phrase_hits = [any(contains_phrase(answer, phrase) for phrase in group) for group in required_groups]
    abstention = any(contains_phrase(answer, phrase) for phrase in (
        "insufficient information", "not enough information", "do not contain",
        "does not contain", "not provided", "cannot answer", "unable to answer",
        "not mentioned", "does not mention", "no information", "not specified",
        "not available in the provided", "not found in the",
    ))
    return {
        "cited_numbers": cited,
        "valid_numbers": valid,
        "relevant_numbers": relevant_citations,
        "citation_validity": len(valid) / len(cited) if cited else None,
        "citation_relevance_precision": len(relevant_citations) / len(cited) if cited and relevant else None,
        "has_relevant_citation": bool(relevant_citations) if relevant else None,
        "phrase_coverage": sum(phrase_hits) / len(phrase_hits) if phrase_hits else None,
        "abstention_signal": abstention,
    }
