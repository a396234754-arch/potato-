"""Command-line interface."""

from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from .market import compare_market
from .snapshots import LEAGUES, prediction_cutoffs, parse_utc_datetime


DEFAULT_SEASONS = [
    "2021-22",
    "2022-23",
    "2023-24",
    "2024-25",
    "2025-26",
    "2026-27",
]


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Premier League Dixon-Coles forecasting")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("doctor", help="run read-only project readiness checks")

    fetch = subparsers.add_parser("fetch", help="download completed Premier League matches")
    fetch.add_argument("--seasons", nargs="+", default=DEFAULT_SEASONS)
    fetch.add_argument("--cache-dir", type=Path, default=Path("data/cache"))
    fetch.add_argument("--output", type=Path, default=Path("data/epl_matches.csv"))

    enrich_market = subparsers.add_parser(
        "enrich-market-history",
        help="attach cached free historical average odds to completed matches",
    )
    enrich_market.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    enrich_market.add_argument("--cache-dir", type=Path, default=Path("data/cache"))

    sync_results = subparsers.add_parser(
        "sync-official-results",
        help="merge finished football-data.org fixtures into local match history",
    )
    sync_results.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    sync_results.add_argument(
        "--fixtures",
        type=Path,
        default=Path("data/football_data_org/fixtures.json"),
    )

    fetch_xg = subparsers.add_parser(
        "fetch-xg", help="download completed Premier League Understat xG"
    )
    fetch_xg.add_argument(
        "--seasons", nargs="+", type=int, default=[2023, 2024, 2025, 2026]
    )
    fetch_xg.add_argument(
        "--cache-dir", type=Path, default=Path("data/soccerdata/data/Understat")
    )
    fetch_xg.add_argument("--output", type=Path, default=Path("data/epl_xg.csv"))

    fetch_elo = subparsers.add_parser(
        "fetch-elo", help="download a ClubElo cross-league strength snapshot"
    )
    fetch_elo.add_argument("--date", type=date.fromisoformat, default=date.today())
    fetch_elo.add_argument(
        "--cache-dir", type=Path, default=Path("data/soccerdata/data/ClubElo")
    )
    fetch_elo.add_argument("--output", type=Path)

    fetch_elo_history = subparsers.add_parser(
        "fetch-elo-history", help="download ClubElo histories for teams in match data"
    )
    fetch_elo_history.add_argument(
        "--teams-from", type=Path, default=Path("data/epl_matches.csv")
    )
    fetch_elo_history.add_argument(
        "--cache-dir", type=Path, default=Path("data/soccerdata/data/ClubElo")
    )
    fetch_elo_history.add_argument(
        "--output", type=Path, default=Path("data/clubelo/history.csv")
    )

    predict = subparsers.add_parser("predict", help="fit the model and predict one fixture")
    predict.add_argument("home_team")
    predict.add_argument("away_team")
    predict.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    predict.add_argument("--xi", type=float, default=0.001)
    predict.add_argument("--model-out", type=Path, default=Path("models/epl_dixon_coles.pkl"))
    predict.add_argument("--xg-data", type=Path)
    predict.add_argument("--xg-alpha", type=float, default=1.0)
    predict.add_argument("--elo-data", type=Path)
    predict.add_argument("--elo-snapshot", type=Path)
    predict.add_argument("--elo-weight", type=float, default=0.0)
    predict.add_argument("--as-of", type=pd.Timestamp, default=pd.Timestamp.now())
    predict.add_argument("--odds", nargs=3, type=float, metavar=("H", "D", "A"))
    predict.add_argument(
        "--market-probabilities", nargs=3, type=float, metavar=("H", "D", "A")
    )
    predict.add_argument("--odds-snapshot", type=Path)
    predict.add_argument("--fpl-snapshot", type=Path)
    predict.add_argument("--api-football-context", type=Path)
    predict.add_argument("--bankroll", type=float, default=0)
    predict.add_argument("--kelly-multiplier", type=float, default=0.25)
    predict.add_argument("--min-edge", type=float, default=0.03)
    predict.add_argument("--max-selection", type=float, default=0.01)
    predict.add_argument("--max-total", type=float, default=0.02)

    teams = subparsers.add_parser("teams", help="list exact team names available to the model")
    teams.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))

    backtest = subparsers.add_parser("backtest", help="run an expanding-window backtest")
    backtest.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    backtest.add_argument("--test-start", required=True, type=str)
    backtest.add_argument("--test-end", type=str)
    backtest.add_argument("--xi", type=float, default=0.001)
    backtest.add_argument("--refit-every", type=int, default=10)
    backtest.add_argument("--output", type=Path, default=Path("reports/backtest.csv"))
    backtest.add_argument("--xg-data", type=Path)
    backtest.add_argument("--xg-alpha", type=float, default=1.0)
    backtest.add_argument("--elo-data", type=Path)
    backtest.add_argument("--elo-weight", type=float, default=0.0)

    calibrate_market = subparsers.add_parser(
        "calibrate-market",
        help="fit market blend and fatigue weights on rolling backtest output",
    )
    calibrate_market.add_argument(
        "--backtest", type=Path, default=Path("reports/backtest_market.csv")
    )
    calibrate_market.add_argument("--validation-start", type=pd.Timestamp)
    calibrate_market.add_argument("--min-train", type=int, default=100)
    calibrate_market.add_argument(
        "--config-output", type=Path, default=Path("models/market_calibration.json")
    )
    calibrate_market.add_argument(
        "--report-output", type=Path, default=Path("reports/market_calibration.json")
    )

    live_calibration = subparsers.add_parser(
        "calibration-report",
        help="build reliability bins for settled live predictions",
    )
    live_calibration.add_argument(
        "--input", type=Path, default=Path("reports/live_evaluation.csv")
    )
    live_calibration.add_argument(
        "--output", type=Path, default=Path("reports/live_calibration.json")
    )
    live_calibration.add_argument("--bins", type=int, default=10)

    snapshot_plan = subparsers.add_parser(
        "snapshot-plan", help="show the T-24h and T-30m capture times"
    )
    snapshot_plan.add_argument("fixture_id", type=int)
    snapshot_plan.add_argument("kickoff", help="timezone-aware ISO-8601 kickoff")

    free_budget = subparsers.add_parser(
        "api-football-budget", help="show the free API daily request budget"
    )
    free_budget.add_argument(
        "--root", type=Path, default=Path("data/api_football/budget")
    )

    free_coverage = subparsers.add_parser(
        "api-football-coverage", help="check Premier League coverage"
    )
    free_coverage.add_argument("--season", required=True, type=int)
    free_coverage.add_argument(
        "--leagues", nargs="+", choices=sorted(LEAGUES), default=["epl"]
    )

    free_fixtures = subparsers.add_parser(
        "api-football-fixtures", help="download free Premier League fixtures"
    )
    free_fixtures.add_argument("--start", required=True, type=date.fromisoformat)
    free_fixtures.add_argument("--end", required=True, type=date.fromisoformat)
    free_fixtures.add_argument("--season", required=True, type=int)
    free_fixtures.add_argument(
        "--leagues", nargs="+", choices=sorted(LEAGUES), default=["epl"]
    )
    free_fixtures.add_argument(
        "--output", type=Path, default=Path("data/api_football/fixtures.json")
    )

    current_fixtures = subparsers.add_parser(
        "football-data-fixtures",
        help="download current free Premier League fixtures",
    )
    current_fixtures.add_argument("--start", required=True, type=date.fromisoformat)
    current_fixtures.add_argument("--end", required=True, type=date.fromisoformat)
    current_fixtures.add_argument(
        "--leagues", nargs="+", choices=sorted(LEAGUES), default=["epl"]
    )
    current_fixtures.add_argument(
        "--output", type=Path, default=Path("data/football_data_org/fixtures.json")
    )

    free_snapshot = subparsers.add_parser(
        "api-football-snapshot", help="capture free fixture, injury, lineup and odds data"
    )
    free_snapshot.add_argument("fixture_id", type=int)
    free_snapshot.add_argument("kickoff", help="timezone-aware ISO-8601 kickoff")
    free_snapshot.add_argument("--horizon", choices=["24h", "30m"], required=True)
    free_snapshot.add_argument(
        "--root", type=Path, default=Path("data/api_football")
    )

    market = subparsers.add_parser(
        "compare-market", help="de-vig 1X2 odds and calculate constrained stakes"
    )
    market.add_argument("--model", nargs=3, type=float, required=True, metavar=("H", "D", "A"))
    market.add_argument("--odds", nargs=3, type=float, required=True, metavar=("H", "D", "A"))
    market.add_argument(
        "--market-probabilities", nargs=3, type=float, metavar=("H", "D", "A")
    )
    market.add_argument("--bankroll", type=float, default=0)
    market.add_argument("--kelly-multiplier", type=float, default=0.25)
    market.add_argument("--min-edge", type=float, default=0.03)
    market.add_argument("--max-selection", type=float, default=0.01)
    market.add_argument("--max-total", type=float, default=0.02)

    odds_snapshot = subparsers.add_parser(
        "odds-snapshot", help="capture current free Premier League 1X2 odds"
    )
    odds_snapshot.add_argument("--horizon", choices=["24h", "30m"], required=True)
    odds_snapshot.add_argument(
        "--leagues", nargs="+", choices=sorted(LEAGUES), default=["epl"]
    )
    odds_snapshot.add_argument("--regions", default="eu")
    odds_snapshot.add_argument("--tolerance-minutes", type=int)
    odds_snapshot.add_argument("--root", type=Path, default=Path("data/odds"))

    odds_plan = subparsers.add_parser(
        "odds-plan", help="plan future T-24h/T-30m captures without API calls"
    )
    odds_plan.add_argument("--snapshot", type=Path)
    odds_plan.add_argument("--root", type=Path, default=Path("data/odds"))
    odds_plan.add_argument("--days", type=int, default=30)

    batch_predict = subparsers.add_parser(
        "predict-snapshot", help="predict every eligible fixture in one EPL odds snapshot"
    )
    batch_predict.add_argument("--odds-snapshot", type=Path, required=True)
    batch_predict.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    batch_predict.add_argument("--xg-data", type=Path, default=Path("data/epl_xg.csv"))
    batch_predict.add_argument(
        "--elo-data", type=Path, default=Path("data/clubelo/history.csv")
    )
    batch_predict.add_argument("--elo-snapshot", type=Path, required=True)
    batch_predict.add_argument("--fpl-snapshot", type=Path)
    batch_predict.add_argument(
        "--market-calibration", type=Path, default=Path("models/market_calibration.json")
    )
    batch_predict.add_argument("--bankroll", type=float, default=0)
    batch_predict.add_argument("--xi", type=float, default=0.001)
    batch_predict.add_argument("--xg-alpha", type=float, default=1.0)
    batch_predict.add_argument("--elo-weight", type=float, default=0.1)
    batch_predict.add_argument(
        "--output-root", type=Path, default=Path("reports/predictions")
    )

    live_eval = subparsers.add_parser(
        "evaluate-live", help="settle saved predictions against completed EPL results"
    )
    live_eval.add_argument(
        "--predictions-root", type=Path, default=Path("reports/predictions")
    )
    live_eval.add_argument("--data", type=Path, default=Path("data/epl_matches.csv"))
    live_eval.add_argument(
        "--output", type=Path, default=Path("reports/live_evaluation.csv")
    )
    live_eval.add_argument(
        "--report-output", type=Path, default=Path("reports/live_metrics.json")
    )
    live_eval.add_argument("--bootstrap-samples", type=int, default=1000)
    live_eval.add_argument("--bootstrap-seed", type=int, default=20260822)

    temporal_audit = subparsers.add_parser(
        "audit-time", help="audit saved predictions for timestamp and target leakage"
    )
    temporal_audit.add_argument(
        "--predictions-root", type=Path, default=Path("reports/predictions")
    )
    temporal_audit.add_argument(
        "--output", type=Path, default=Path("reports/temporal_audit.json")
    )

    operations = subparsers.add_parser(
        "operations-status", help="check failures, stale artifacts, budgets and temporal integrity"
    )
    operations.add_argument("--root", type=Path, default=Path("."))
    operations.add_argument(
        "--output", type=Path, default=Path("reports/operations_status.json")
    )

    replay = subparsers.add_parser(
        "replay-prediction", help="replay one prediction from immutable audit objects"
    )
    replay.add_argument("source", type=Path)
    replay.add_argument("--tolerance", type=float, default=1e-12)

    release = subparsers.add_parser(
        "release-manifest", help="write source and dependency hashes for a stable candidate"
    )
    release.add_argument("--root", type=Path, default=Path("."))
    release.add_argument(
        "--output", type=Path, default=Path("reports/reproducibility_manifest.json")
    )

    fpl_injuries = subparsers.add_parser(
        "fpl-injuries", help="capture official EPL player availability"
    )
    fpl_injuries.add_argument("--horizon", choices=["24h", "30m"], required=True)
    fpl_injuries.add_argument("--root", type=Path, default=Path("data/fpl/injuries"))
    return parser


def main() -> None:
    args = _parser().parse_args()
    if args.command == "doctor":
        from .doctor import project_health

        health = project_health()
        print(json.dumps(health, ensure_ascii=False, indent=2))
        if health["failures"]:
            raise SystemExit(1)
        return
    if args.command == "snapshot-plan":
        kickoff = parse_utc_datetime(args.kickoff)
        cutoffs = prediction_cutoffs(kickoff)
        print(
            json.dumps(
                {
                    "fixture_id": args.fixture_id,
                    "kickoff_utc": kickoff.isoformat(),
                    "cutoffs": {
                        name: value.isoformat() for name, value in cutoffs.items()
                    },
                },
                indent=2,
            )
        )
        return

    if args.command == "compare-market":
        comparison = compare_market(
            args.model,
            args.odds,
            market_probabilities=args.market_probabilities,
            bankroll=args.bankroll,
            kelly_multiplier=args.kelly_multiplier,
            min_edge=args.min_edge,
            max_selection_fraction=args.max_selection,
            max_total_fraction=args.max_total,
        )
        print(json.dumps(comparison.to_dict(), indent=2))
        return

    if args.command == "odds-snapshot":
        from .the_odds_api import (
            OddsApiClient,
            capture_odds_snapshot,
            save_odds_snapshot,
        )

        client = OddsApiClient.from_env()
        snapshot = capture_odds_snapshot(
            client,
            leagues=args.leagues,
            horizon=args.horizon,
            regions=args.regions,
            tolerance_minutes=args.tolerance_minutes,
        )
        destination = save_odds_snapshot(snapshot, args.root)
        print(
            json.dumps(
                {
                    "horizon": args.horizon,
                    "events": {
                        league: len(data["events"])
                        for league, data in snapshot["leagues"].items()
                    },
                    "summaries": {
                        league: len(data["summaries"])
                        for league, data in snapshot["leagues"].items()
                    },
                    "eligible": {
                        league: len(data["eligible_summaries"])
                        for league, data in snapshot["leagues"].items()
                    },
                    "tolerance_minutes": snapshot["tolerance_minutes"],
                    "quota": snapshot["quota"],
                    "output": str(destination),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "odds-plan":
        from .the_odds_api import latest_odds_snapshot, plan_odds_captures

        source = args.snapshot or latest_odds_snapshot(args.root)
        snapshot = json.loads(source.read_text(encoding="utf-8"))
        plan = plan_odds_captures(snapshot, days=args.days)
        print(
            json.dumps(
                {"source": str(source), **plan},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "fpl-injuries":
        from .fpl import FplClient, capture_availability, save_availability

        snapshot = capture_availability(FplClient(), horizon=args.horizon)
        destination = save_availability(snapshot, args.root)
        print(
            json.dumps(
                {
                    "horizon": args.horizon,
                    "players": snapshot["player_count"],
                    "unavailable": snapshot["unavailable_count"],
                    "confirmed_lineup_available": False,
                    "output": str(destination),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "predict-snapshot":
        from .batch import predict_odds_snapshot, save_batch_predictions
        from .data import load_matches

        payload = predict_odds_snapshot(
            args.odds_snapshot,
            load_matches(args.data),
            args.xg_data,
            args.elo_data,
            args.elo_snapshot,
            matches_source=args.data,
            fpl_source=args.fpl_snapshot,
            calibration_source=args.market_calibration,
            bankroll=args.bankroll,
            xi=args.xi,
            xg_alpha=args.xg_alpha,
            elo_weight=args.elo_weight,
        )
        destination = save_batch_predictions(payload, args.output_root)
        print(
            json.dumps(
                {
                    "horizon": payload["horizon"],
                    "predictions": payload["prediction_count"],
                    "output": str(destination),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "evaluate-live":
        from .data import load_matches
        from .live_eval import evaluate_saved_predictions
        from .metrics import live_metrics_report

        results, summary = evaluate_saved_predictions(
            args.predictions_root, load_matches(args.data)
        )
        if not results.empty:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            results.to_csv(args.output, index=False)
        report = live_metrics_report(
            results,
            bootstrap_samples=args.bootstrap_samples,
            seed=args.bootstrap_seed,
        )
        args.report_output.parent.mkdir(parents=True, exist_ok=True)
        report_temporary = args.report_output.with_suffix(args.report_output.suffix + ".tmp")
        report_temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        report_temporary.replace(args.report_output)
        print(
            json.dumps(
                {
                    **summary,
                    "output": None if results.empty else str(args.output),
                    "report_output": str(args.report_output),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "audit-time":
        from .temporal_audit import audit_prediction_tree

        report = audit_prediction_tree(args.predictions_root)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(args.output)
        print(json.dumps({**report, "results": f"{len(report['results'])} artifact reports", "output": str(args.output)}, ensure_ascii=False, indent=2))
        if report["failures"]:
            raise SystemExit(1)
        return

    if args.command == "operations-status":
        from .operations import operations_status, save_operations_status

        report = operations_status(args.root)
        save_operations_status(report, args.output)
        print(json.dumps({**report, "output": str(args.output)}, ensure_ascii=False, indent=2))
        if report["failures"]:
            raise SystemExit(1)
        return

    if args.command == "replay-prediction":
        from .replay import replay_prediction

        report = replay_prediction(args.source, tolerance=args.tolerance)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        if not report.get("matched"):
            raise SystemExit(1)
        return

    if args.command == "release-manifest":
        from .release import reproducibility_manifest, save_manifest

        report = reproducibility_manifest(args.root)
        save_manifest(report, args.output)
        print(json.dumps({**report, "files": f"{len(report['files'])} hashed files", "output": str(args.output)}, ensure_ascii=False, indent=2))
        return

    if args.command == "api-football-budget":
        from .api_football import DailyRequestBudget

        budget = DailyRequestBudget(args.root)
        print(
            json.dumps(
                {
                    "date_utc": budget.day.isoformat(),
                    "used": budget.used(),
                    "remaining": budget.remaining(),
                    "limit": budget.limit,
                },
                indent=2,
            )
        )
        return

    if args.command == "api-football-coverage":
        from .api_football import ApiFootballClient

        client = ApiFootballClient.from_env()
        coverage = {
            key: client.league_coverage(key, args.season) for key in args.leagues
        }
        print(
            json.dumps(
                {
                    "season": args.season,
                    "coverage": coverage,
                    "remaining": client.budget.remaining(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "api-football-fixtures":
        from .api_football import ApiFootballClient

        client = ApiFootballClient.from_env()
        fixtures = client.fixtures_between(
            args.start,
            args.end,
            season=args.season,
            leagues=args.leagues,
        )
        payload = {
            "schema_version": 1,
            "provider": "api-football-free",
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "season": args.season,
            "leagues": args.leagues,
            "fixtures": fixtures,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "fixtures": len(fixtures),
                    "remaining": client.budget.remaining(),
                    "output": str(args.output),
                },
                indent=2,
            )
        )
        return

    if args.command == "football-data-fixtures":
        from .football_data_org import FootballDataOrgClient

        client = FootballDataOrgClient.from_env()
        fixtures = client.matches_between(
            args.start,
            args.end,
            leagues=args.leagues,
        )
        payload = {
            "schema_version": 1,
            "provider": "football-data.org-free",
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "leagues": args.leagues,
            "fixtures": fixtures,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {"fixtures": len(fixtures), "output": str(args.output)},
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "api-football-snapshot":
        from .api_football import ApiFootballClient, save_api_football_snapshot

        client = ApiFootballClient.from_env()
        snapshot = client.capture_prediction_snapshot(
            args.fixture_id,
            horizon=args.horizon,
            kickoff=parse_utc_datetime(args.kickoff),
        )
        destination = save_api_football_snapshot(snapshot, args.root)
        print(
            json.dumps(
                {
                    "fixture_id": args.fixture_id,
                    "horizon": args.horizon,
                    "timing_error_seconds": snapshot["timing_error_seconds"],
                    "remaining": client.budget.remaining(),
                    "output": str(destination),
                },
                indent=2,
            )
        )
        return

    if args.command == "fetch":
        from .data import fetch_matches, save_matches

        matches = fetch_matches(args.seasons, args.cache_dir)
        save_matches(matches, args.output)
        print(json.dumps({"matches": len(matches), "output": str(args.output)}, ensure_ascii=False))
        return

    if args.command == "fetch-xg":
        from .xg import fetch_epl_xg, save_xg

        matches = fetch_epl_xg(args.seasons, cache_dir=args.cache_dir)
        save_xg(matches, args.output)
        print(
            json.dumps(
                {"matches": len(matches), "output": str(args.output)},
                ensure_ascii=False,
            )
        )
        return

    if args.command == "enrich-market-history":
        from .data import enrich_matches_with_market_odds, load_matches, save_matches

        matches = enrich_matches_with_market_odds(load_matches(args.data), args.cache_dir)
        save_matches(matches, args.data)
        covered = int(
            matches[["market_home_odds", "market_draw_odds", "market_away_odds"]]
            .notna()
            .all(axis=1)
            .sum()
        )
        print(
            json.dumps(
                {"matches": len(matches), "market_odds_matches": covered, "output": str(args.data)},
                ensure_ascii=False,
            )
        )
        return

    if args.command == "sync-official-results":
        from .data import load_matches, merge_completed_fixture_results, save_matches

        try:
            payload = json.loads(args.fixtures.read_text(encoding="utf-8"))
            fixtures = payload["fixtures"]
        except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
            raise ValueError(f"invalid fixture snapshot: {args.fixtures}") from error
        if not isinstance(fixtures, list):
            raise ValueError("fixture snapshot fixtures must be a list")
        before = load_matches(args.data)
        matches = merge_completed_fixture_results(before, fixtures)
        save_matches(matches, args.data)
        print(
            json.dumps(
                {
                    "matches_before": len(before),
                    "matches_after": len(matches),
                    "added": len(matches) - len(before),
                    "output": str(args.data),
                },
                ensure_ascii=False,
            )
        )
        return

    if args.command == "calibrate-market":
        from .calibration import fit_market_calibration, save_calibration_config

        backtest = pd.read_csv(args.backtest, parse_dates=["date"])
        config, report = fit_market_calibration(
            backtest,
            validation_start=args.validation_start,
            min_train=args.min_train,
        )
        save_calibration_config(config, args.config_output)
        args.report_output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.report_output.with_suffix(args.report_output.suffix + ".tmp")
        temporary.write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(args.report_output)
        print(
            json.dumps(
                {
                    "sample_size": config.sample_size,
                    "model_weight": config.model_weight,
                    "fatigue_weight": config.fatigue_weight,
                    "config_output": str(args.config_output),
                    "report_output": str(args.report_output),
                    "validation_metrics": report["validation_metrics"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return

    if args.command == "calibration-report":
        from .calibration import reliability_report

        if args.input.is_file():
            report = reliability_report(pd.read_csv(args.input), bins=args.bins)
            report["status"] = "ready" if int(report["matches"]) >= 200 else "collecting"
        else:
            report = {
                "matches": 0,
                "bins": args.bins,
                "multiclass_ece": None,
                "outcomes": {},
                "status": "collecting",
            }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        temporary.replace(args.output)
        print(json.dumps({**report, "output": str(args.output)}, ensure_ascii=False, indent=2))
        return

    if args.command == "fetch-elo":
        from .elo import fetch_clubelo, save_clubelo

        ratings = fetch_clubelo(args.date, cache_dir=args.cache_dir)
        output = args.output or Path("data/clubelo") / f"{args.date.isoformat()}.csv"
        save_clubelo(ratings, output)
        print(
            json.dumps(
                {"date": args.date.isoformat(), "teams": len(ratings), "output": str(output)},
                ensure_ascii=False,
            )
        )
        return

    if args.command == "fetch-elo-history":
        from .data import load_matches
        from .elo import fetch_clubelo_history, save_clubelo_history

        matches = load_matches(args.teams_from)
        teams = set(matches["home_team"]) | set(matches["away_team"])
        history = fetch_clubelo_history(teams, cache_dir=args.cache_dir)
        save_clubelo_history(history, args.output)
        print(
            json.dumps(
                {
                    "teams": int(history["team"].nunique()),
                    "ratings": len(history),
                    "output": str(args.output),
                },
                ensure_ascii=False,
            )
        )
        return

    from .data import load_matches

    matches = load_matches(args.data)
    if args.command == "teams":
        print("\n".join(sorted(set(matches["home_team"]) | set(matches["away_team"]))))
        return

    if args.command == "predict":
        from .model import fit_model, predict_1x2, predict_hybrid_1x2, save_model
        from .team_names import resolve_team_name, trained_teams

        all_teams = set(matches["home_team"]) | set(matches["away_team"])
        model_teams = trained_teams(matches)
        home_team = resolve_team_name(args.home_team, all_teams)
        away_team = resolve_team_name(args.away_team, all_teams)
        unknown_teams = [team for team in (home_team, away_team) if team not in model_teams]
        if unknown_teams:
            if args.elo_data is None or args.elo_snapshot is None:
                raise ValueError(
                    "teams without Premier League history require --elo-data and --elo-snapshot: "
                    + ", ".join(unknown_teams)
                )
            from .elo import load_clubelo, load_clubelo_history
            from .elo_fallback import predict_with_elo_fallback

            output = predict_with_elo_fallback(
                matches,
                load_clubelo_history(args.elo_data),
                load_clubelo(args.elo_snapshot),
                home_team,
                away_team,
                kickoff=args.as_of,
            )
            home_team = str(output["home_team"])
            away_team = str(output["away_team"])
            probabilities = tuple(float(output[label]) for label in ("home", "draw", "away"))
        else:
            model = fit_model(matches, xi=args.xi)
            save_model(model, args.model_out)
            if args.xg_data is None and (args.elo_data is None or args.elo_weight == 0):
                prediction = predict_1x2(model, home_team, away_team)
                model_kind = "dixon-coles"
            else:
                from .xg import load_xg
                from .elo import load_clubelo_history

                prediction = predict_hybrid_1x2(
                    model,
                    None if args.xg_data is None else load_xg(args.xg_data),
                    home_team,
                    away_team,
                    as_of=args.as_of,
                    xg_alpha=args.xg_alpha,
                    elo_history=(
                        None if args.elo_data is None else load_clubelo_history(args.elo_data)
                    ),
                    elo_weight=args.elo_weight,
                )
                model_kind = "dixon-coles-hybrid"
            output = prediction.to_dict()
            output["model_kind"] = model_kind
            probabilities = (prediction.home, prediction.draw, prediction.away)
        odds = args.odds
        market_probabilities = args.market_probabilities
        market_metadata = None
        if args.odds_snapshot is not None:
            if odds is not None or market_probabilities is not None:
                raise ValueError("use either --odds-snapshot or manual market inputs")
            from .the_odds_api import load_market_summary

            market, market_metadata = load_market_summary(
                args.odds_snapshot, home_team, away_team
            )
            odds = market["best_available_odds"]
            market_probabilities = market["consensus_probabilities"]
        if market_probabilities is not None and odds is None:
            raise ValueError("--market-probabilities requires --odds")
        if odds is not None:
            comparison = compare_market(
                probabilities,
                odds,
                market_probabilities=market_probabilities,
                bankroll=args.bankroll,
                kelly_multiplier=args.kelly_multiplier,
                min_edge=args.min_edge,
                max_selection_fraction=args.max_selection,
                max_total_fraction=args.max_total,
            )
            output["market"] = comparison.to_dict()
            output["market_snapshot"] = market_metadata
        if args.fpl_snapshot is not None or args.api_football_context is not None:
            from .prematch import load_api_football_context, load_fpl_context

            kickoff = args.as_of.to_pydatetime()
            context = {}
            if args.fpl_snapshot is not None:
                context["availability"] = load_fpl_context(
                    args.fpl_snapshot,
                    home_team,
                    away_team,
                    kickoff=kickoff,
                )
            if args.api_football_context is not None:
                context["api_football"] = load_api_football_context(
                    args.api_football_context,
                    home_team,
                    away_team,
                    kickoff=kickoff,
                )
            context["probability_adjustment_applied"] = False
            context["reason"] = (
                "context is reported separately until a player-impact model is validated"
            )
            output["prematch_context"] = context
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return

    if args.refit_every < 1:
        raise ValueError("--refit-every must be at least 1")
    from .model import rolling_backtest

    xg_matches = None
    if args.xg_data is not None:
        from .xg import load_xg

        xg_matches = load_xg(args.xg_data)
    elo_history = None
    if args.elo_data is not None:
        from .elo import load_clubelo_history

        elo_history = load_clubelo_history(args.elo_data)
    results, summary = rolling_backtest(
        matches,
        test_start=pd.Timestamp(args.test_start),
        test_end=None if args.test_end is None else pd.Timestamp(args.test_end),
        xi=args.xi,
        refit_every=args.refit_every,
        xg_matches=xg_matches,
        xg_alpha=args.xg_alpha,
        elo_history=elo_history,
        elo_weight=args.elo_weight,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    results.to_csv(args.output, index=False)
    print(json.dumps({**summary, "output": str(args.output)}, indent=2))


if __name__ == "__main__":
    main()
