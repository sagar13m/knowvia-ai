"""Pure, dependency-free candidate selection and ranking helpers."""
import math
import re
from dataclasses import dataclass
from collections.abc import Iterable, Sequence

# Avoid broad query-instruction terms; PostgreSQL also applies its own English
# stopword list and stemming when interpreting the resulting tsquery.
_STOP = frozenset("""
a an the of at for by on in to and or is are was were be been being am
do does did has have had i me my we our you your it its they their them
that this these those from with as can could should would will may might
what where when which who whom why how tell explain summarize summary
please about give show find provide information details document documents
""".split())


def keyword_query(original: str, rewritten: str, limit: int = 24) -> str:
    """Build a bounded OR tsquery from alphanumeric words, not raw syntax.

    Preserve rewritten context while retaining literal wording in the user's
    question. Interleave the two inputs so either cannot consume all slots.
    """
    def terms(text):
        return [word for word in re.findall(r"[^\W_]+", text.lower())
                if word not in _STOP and len(word) <= 80]

    a, b = terms(original), terms(rewritten)
    selected: dict[str, None] = {}
    for i in range(max(len(a), len(b))):
        for words in (a, b):
            if i < len(words):
                selected.setdefault(words[i], None)
                if len(selected) >= limit:
                    return " | ".join(selected)
    return " | ".join(selected)


@dataclass(frozen=True)
class RankedCandidate:
    chunk_id: int
    semantic_rank: int | None
    keyword_rank: int | None
    fusion_score: float

    @property
    def match_type(self) -> str:
        if self.semantic_rank is not None and self.keyword_rank is not None:
            return "both"
        return "semantic" if self.semantic_rank is not None else "keyword"


def reciprocal_rank_fusion(
    semantic_ids: Iterable[int], keyword_ids: Iterable[int], k: int = 60,
) -> list[RankedCandidate]:
    """Merge de-duplicated ranked lists; rank positions start at one."""
    if k < 1:
        raise ValueError("k must be positive")
    semantic = {item: i for i, item in enumerate(dict.fromkeys(semantic_ids), 1)}
    keyword = {item: i for i, item in enumerate(dict.fromkeys(keyword_ids), 1)}
    result = []
    for item in semantic.keys() | keyword.keys():
        s, w = semantic.get(item), keyword.get(item)
        score = (1 / (k + s) if s is not None else 0) + (1 / (k + w) if w is not None else 0)
        result.append(RankedCandidate(item, s, w, score))
    return sorted(result, key=lambda row: (
        -row.fusion_score,
        row.semantic_rank if row.semantic_rank is not None else math.inf,
        row.chunk_id,
    ))


def reorder_by_model_scores(
    candidates: Sequence[RankedCandidate], scores: Sequence[float],
) -> list[tuple[RankedCandidate, float]]:
    """Validate a single finite model score per candidate, highest first.

    Stable sort retains the original fusion order on ties. Scores are not
    calibrated confidence estimates.
    """
    if len(candidates) != len(scores):
        raise ValueError("Unexpected number of model scores")
    values = [float(score) for score in scores]
    if not all(math.isfinite(score) for score in values):
        raise ValueError("Non-finite model score")
    return sorted(zip(candidates, values), key=lambda pair: -pair[1])
