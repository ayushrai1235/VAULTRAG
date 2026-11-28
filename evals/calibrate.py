import argparse
import asyncio
import json
import sys

from app.core.config import get_settings
from evals.runner import EvalConfig, EvalRunner


async def calibrate_threshold(dataset: str = "ci_smoke_v1", split: str = "validation") -> dict[str, float]:
    """Sweep reranker threshold tau on the validation split to maximize harmonic mean of (Abstention F1, Recall@5)."""
    settings = get_settings()
    orig_threshold = settings.RERANK_THRESHOLD
    candidates = [round(-2.0 + 0.5 * i, 2) for i in range(13)]  # -2.0 to 4.0

    best_tau = orig_threshold
    best_score = -1.0
    history: list[dict[str, float]] = []

    try:
        for tau in candidates:
            settings.RERANK_THRESHOLD = tau
            metrics = await EvalRunner(
                EvalConfig(dataset_name=dataset, pipeline_mode="E7", split=split)
            ).run()
            rec5 = float(metrics.get("recall_at_5", 0.0))
            abst = float(metrics.get("abstention_recall", 0.0))
            harmonic = (2 * rec5 * abst / (rec5 + abst)) if (rec5 + abst) > 0 else 0.0
            history.append({"tau": tau, "recall_at_5": rec5, "abstention_recall": abst, "harmonic": round(harmonic, 4)})
            if harmonic > best_score:
                best_score = harmonic
                best_tau = tau
    finally:
        settings.RERANK_THRESHOLD = orig_threshold

    return {"calibrated_tau": best_tau, "best_harmonic_mean": round(best_score, 4), "trials": len(history)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Calibrate reranker threshold on validation split")
    parser.add_argument("--dataset", default="ci_smoke_v1")
    parser.add_argument("--split", default="validation")
    args = parser.parse_args()
    result = asyncio.run(calibrate_threshold(dataset=args.dataset, split=args.split))
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
