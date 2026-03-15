"""
Stock Prediction Engine – CLI entry point.

Usage
-----
  python main.py train            # Ingest data, train model, evaluate
  python main.py predict          # Load model, generate today's predictions
  python main.py full             # train → predict in one shot

Options
-------
  --config PATH   Path to YAML config file (default: config/settings.yaml)
"""

import argparse
import sys

from src.pipeline.runner import Pipeline

try:
    from sentiment_engine.pipeline import SentimentPipeline as _SentimentPipeline
except Exception:
    _SentimentPipeline = None


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="stock-prediction-engine",
        description="Daily stock direction prediction pipeline",
    )
    parser.add_argument(
        "mode",
        choices=["train", "predict", "full"],
        help="Pipeline mode: train | predict | full (train then predict)",
    )
    parser.add_argument(
        "--config",
        default="config/settings.yaml",
        metavar="PATH",
        help="Path to YAML config file (default: config/settings.yaml)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    pipeline = Pipeline(config_path=args.config)

    if args.mode in ("train", "full"):
        metrics = pipeline.run_training()
        print("\n✓ Training complete")
        print(f"  AUC-ROC  : {metrics.get('auc_roc', 'n/a')}")
        print(f"  Accuracy : {metrics.get('accuracy', 'n/a')}")
        print(f"  F1       : {metrics.get('f1', 'n/a')}")
        print(f"  Samples  : {metrics.get('n_samples', 'n/a')}")

    if args.mode in ("predict", "full"):
        preds = pipeline.run_prediction()
        print("\n✓ Predictions generated")
        if not preds.empty:
            print(preds.head(10).to_string(index=False))

    if args.mode in ("predict", "full") and _SentimentPipeline is not None:
        try:
            _SentimentPipeline().predict()
            print("\n✓ Sentiment predictions updated")
        except Exception as exc:
            print(f"\n⚠ Sentiment pipeline skipped: {exc}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
