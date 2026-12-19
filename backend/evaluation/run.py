"""Run the production retrieval code against isolated synthetic evidence.

No public API route, no production corpus access, no persistent fixture rows.
Default run uses local embeddings and compares semantic versus hybrid RRF.
Optional generation sends ONLY the synthetic question and passages to OpenAI.
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
from time import perf_counter
import uuid

from evaluation.metrics import answer_checks, mean, percentile, retrieval_metrics

DATASET = Path(__file__).with_name("benchmark.json")
METRIC_KEYS = ("recall", "precision", "mrr", "ndcg", "hit")


def load_dataset() -> tuple[dict, str]:
    raw = DATASET.read_bytes()
    data = json.loads(raw)
    passages = data["passages"]
    cases = data["cases"]
    ids = {p["id"] for p in passages}
    if len(ids) != len(passages) or len({q["id"] for q in cases}) != len(cases):
        raise ValueError("Duplicate benchmark IDs")
    if not passages or not cases or any(
        not set(q["relevant_ids"]) <= ids or len(q["relevant_ids"]) != len(set(q["relevant_ids"]))
        for q in cases
    ):
        raise ValueError("Invalid benchmark labels")
    return data, hashlib.sha256(raw).hexdigest()


def bounded_int(lo: int, hi: int):
    def parse(value: str) -> int:
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError("Expected integer") from None
        if not lo <= number <= hi:
            raise argparse.ArgumentTypeError(f"Choose a value from {lo} to {hi}")
        return number
    return parse


def seed_fixture(connection, passages, embeddings, owner):
    from sqlalchemy import insert
    from models import Document, Chunk

    groups = defaultdict(list)
    for passage, vector in zip(passages, embeddings, strict=True):
        groups[passage["document"]].append((passage, vector))
    document_ids = []
    identity = {}
    for filename, items in groups.items():
        document_id = connection.execute(insert(Document).values(
            filename=filename, owner_sub=owner,
            page_count=max(item[0]["page"] for item in items),
            ocr_page_count=0, unindexed_page_count=0,
        ).returning(Document.id)).scalar_one()
        document_ids.append(document_id)
        for index, (passage, vector) in enumerate(items):
            connection.execute(insert(Chunk).values(
                document_id=document_id, chunk_index=index,
                content=passage["text"], embedding=vector.tolist(),
                page_number=passage["page"], extraction_method="pdf_text",
            ))
            identity[(document_id, index)] = passage["id"]
    return document_ids, identity


def source_record(source, identity):
    key = (source.document_id, source.chunk_index)
    if key not in identity:
        raise RuntimeError("Unexpected source outside the synthetic fixture")
    return {
        "passage_id": identity[key], "document": source.document,
        "page": source.page_number, "match_type": source.match_type,
    }


def summarize_mode(mode, cases, observations, k):
    case_results = []
    all_times = []
    methods = Counter()
    for case in cases:
        runs = observations[case["id"]]
        first = runs[0]
        ranking = [s["passage_id"] for s in first["ranking"]]
        gold = set(case["relevant_ids"])
        case_results.append({
            "id": case["id"], "question": case["question"],
            "expected_answer": case["expected_answer"], "relevant_ids": case["relevant_ids"],
            "ranking": first["ranking"],
            "actual_method": first["method"],
            "metrics": retrieval_metrics(ranking, gold, k),
            "median_latency_ms": percentile([run["latency_ms"] for run in runs], .5),
            "ranking_stable": all(run["ranking"] == first["ranking"] for run in runs),
        })
        all_times.extend(run["latency_ms"] for run in runs)
        methods.update(run["method"] for run in runs)
    scored = [c["metrics"] for c in case_results if c["metrics"] is not None]
    return {
        "mode": mode, "metrics": {key: mean(m[key] for m in scored) for key in METRIC_KEYS},
        "scored_cases": len(scored), "cases": case_results,
        "actual_method_counts": dict(methods),
        "reranker_applied_runs": sum(n for name, n in methods.items() if name.endswith("cross_encoder")),
        "latency": {"samples": len(all_times), "p50_ms": percentile(all_times, .5), "p95_ms": percentile(all_times, .95)},
    }


def retrieval_benchmark(data, modes, top_k, repeats):
    from sqlalchemy.orm import Session
    from main import get_embedding_model
    from models import engine
    from retrieval_service import retrieve_sources

    passages, cases = data["passages"], data["cases"]
    owner = "benchmark-" + uuid.uuid4().hex
    model = get_embedding_model()
    # Embedding setup is excluded from per-query latency, and fixture vectors
    # are the same for every mode. No synthetic documents are committed.
    embeddings = model.encode([p["text"] for p in passages], normalize_embeddings=True)
    results = {mode: defaultdict(list) for mode in modes}
    answer_sources = {}
    with engine.connect() as connection:
        outer = connection.begin()
        try:
            docs, identity = seed_fixture(connection, passages, embeddings, owner)
            with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
                def search(case, vector, mode):
                    sources, used_method = retrieve_sources(
                        db=db, user_sub=owner, document_ids=docs,
                        original_query=case["question"], retrieval_query=case["question"],
                        question_embedding=vector, top_k=top_k, mode=mode,
                    )
                    if not outer.is_active:
                        raise RuntimeError("Benchmark fixture transaction was unexpectedly closed")
                    return sources, used_method

                # Warm each requested path (and model if enabled) before timing.
                warm_vector = model.encode(cases[0]["question"], normalize_embeddings=True).tolist()
                for mode in modes:
                    search(cases[0], warm_vector, mode)
                for repetition in range(repeats):
                    for offset, case in enumerate(cases):
                        start = perf_counter()
                        vector = model.encode(case["question"], normalize_embeddings=True).tolist()
                        embedding_ms = (perf_counter() - start) * 1000
                        # Rotate mode order to reduce systematic warm-cache bias.
                        shift = (repetition + offset) % len(modes)
                        for mode in modes[shift:] + modes[:shift]:
                            start = perf_counter()
                            sources, used_method = search(case, vector, mode)
                            latency_ms = embedding_ms + (perf_counter() - start) * 1000
                            ranking = [source_record(source, identity) for source in sources]
                            results[mode][case["id"]].append({
                                "ranking": ranking, "method": used_method, "latency_ms": latency_ms,
                            })
                            if mode == "hybrid_rrf" and repetition == 0:
                                answer_sources[case["id"]] = (ranking, [s.excerpt for s in sources])
                    print(f"Completed retrieval repeat {repetition + 1}/{repeats}", file=sys.stderr)
        finally:
            if outer.is_active:
                outer.rollback()
    return [summarize_mode(mode, cases, results[mode], top_k) for mode in modes], answer_sources


def generation_benchmark(cases, source_map, limit):
    from openai import OpenAI
    from conversation_context import grounded_answer_messages, RetrievalQuery

    if not os.getenv("OPENAI_API_KEY"):
        raise RuntimeError("OPENAI_API_KEY is required for --with-answers")
    answerable = [case for case in cases if case["relevant_ids"]]
    unknown = [case for case in cases if not case["relevant_ids"]]
    # With at least two cases, include one unanswerable test in the budget.
    chosen = answerable[:limit]
    if limit >= 2 and unknown:
        chosen = answerable[:limit - 1] + unknown[:1]
    used_ids = {case["id"] for case in chosen}
    chosen += [case for case in cases if case["id"] not in used_ids][:max(0, limit - len(chosen))]
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    results = []
    with OpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=30.0, max_retries=0) as client:
        for case in chosen:
            ranking, excerpts = source_map[case["id"]]
            start = perf_counter()
            base = {"id": case["id"], "question": case["question"], "expected_answer": case["expected_answer"],
                    "relevant_ids": case["relevant_ids"], "ranking": ranking}
            try:
                response = client.chat.completions.create(
                    model=model,
                    messages=grounded_answer_messages(case["question"], RetrievalQuery(case["question"]), excerpts),
                    temperature=0.0, max_tokens=500,
                )
                choice = response.choices[0]
                if choice.finish_reason != "stop" or not choice.message.content:
                    raise RuntimeError("No complete response")
                answer = choice.message.content.strip()
                if not answer:
                    raise RuntimeError("Empty response")
                checks = answer_checks(answer, [r["passage_id"] for r in ranking], set(case["relevant_ids"]), case["required_groups"])
                results.append({**base, "status": "ok", "answer": answer, "checks": checks,
                                "latency_ms": (perf_counter() - start) * 1000})
            except Exception as exc:
                # Do not record provider messages or credentials; failure is not
                # counted as a successfully generated answer.
                results.append({**base, "status": "error", "error": type(exc).__name__,
                                "latency_ms": (perf_counter() - start) * 1000})
            print(f"Generated/evaluated {case['id']}", file=sys.stderr)
    successful = [r for r in results if r["status"] == "ok"]
    checks = [r["checks"] for r in successful]
    answerable_checks = [r["checks"] for r in successful if r["relevant_ids"]]
    unknown_checks = [r["checks"] for r in successful if not r["relevant_ids"]]
    return {
        "model": model, "mode": "hybrid_rrf", "attempted": len(results), "successful": len(successful),
        "failed": len(results) - len(successful), "cases": results,
        "metrics": {
            "phrase_coverage": mean(c["phrase_coverage"] for c in answerable_checks if c["phrase_coverage"] is not None),
            "citation_validity": mean(c["citation_validity"] for c in checks if c["citation_validity"] is not None),
            "citation_relevance_precision": mean(c["citation_relevance_precision"] for c in answerable_checks if c["citation_relevance_precision"] is not None),
            "answerable_with_relevant_citation": mean(float(c["has_relevant_citation"]) for c in answerable_checks),
            "unanswerable_abstention_signal": mean(float(c["abstention_signal"]) for c in unknown_checks),
        },
        "denominators": {
            "answerable_successful": len(answerable_checks),
            "unanswerable_successful": len(unknown_checks),
            "with_citations": sum(c["citation_validity"] is not None for c in checks),
            "answerable_with_citations": sum(c["citation_relevance_precision"] is not None for c in answerable_checks),
        },
        "latency": {"samples": len(successful), "p50_ms": percentile([r["latency_ms"] for r in successful], .5),
                    "p95_ms": percentile([r["latency_ms"] for r in successful], .95)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--top-k", type=bounded_int(1, 10), default=4)
    parser.add_argument("--repeats", type=bounded_int(1, 5), default=3)
    parser.add_argument("--with-reranker", action="store_true", help="Also run a local cross-encoder comparison")
    parser.add_argument("--with-answers", action="store_true", help="Opt in to billable OpenAI requests over synthetic data")
    parser.add_argument("--answer-limit", type=bounded_int(1, 16), default=4)
    parser.add_argument("--output", type=Path, default=Path("/tmp/knowvia-rag-report.json"))
    args = parser.parse_args()
    if args.with_answers and not os.getenv("OPENAI_API_KEY"):
        parser.error("--with-answers needs OPENAI_API_KEY")
    data, digest = load_dataset()
    modes = ["semantic", "hybrid_rrf"]
    if args.with_reranker:
        modes.append("hybrid_rrf_cross_encoder")
    started = datetime.now(timezone.utc)
    report_modes, answer_sources = retrieval_benchmark(data, modes, args.top_k, args.repeats)
    generation = generation_benchmark(data["cases"], answer_sources, args.answer_limit) if args.with_answers else None
    report = {
        "schema_version": 1, "dataset_version": data["dataset_version"],
        "dataset_sha256": digest, "created_at": started.isoformat(),
        "config": {"top_k": args.top_k, "repeats": args.repeats, "embedding_model": "all-MiniLM-L6-v2",
                   "reranker_model": os.getenv("RAG_RERANKER_MODEL", "cross-encoder/ms-marco-MiniLM-L-6-v2") if args.with_reranker else None,
                   "passage_count": len(data["passages"]), "case_count": len(data["cases"]),
                   "answerable_count": sum(bool(c["relevant_ids"]) for c in data["cases"])},
        "modes": report_modes, "generation": generation,
    }
    # Write a finished report atomically, never leave a partial JSON artifact.
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temp = args.output.with_name(args.output.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        temp.replace(args.output)
    finally:
        temp.unlink(missing_ok=True)
    print(f"Report written to {args.output}")


if __name__ == "__main__":
    main()
