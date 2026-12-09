"""CLI entrypoint for `python -m evaluation`."""

from __future__ import annotations

import argparse

from .run_eval import run_trials, save


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Orbis offline closure-replanning evaluation.")
    parser.add_argument("-n", "--trials", type=int, default=30, help="Number of trials to run (default: 30).")
    parser.add_argument("--seed", type=int, default=0, help="Random seed (default: 0).")
    parser.add_argument("--alns-iterations", type=int, default=30, help="Baseline ALNS iterations (default: 30).")
    args = parser.parse_args()

    results = run_trials(n=args.trials, seed=args.seed, alns_iterations=args.alns_iterations)
    json_path, md_path = save(results)
    hl = results["headlines"]
    print(f"Saved {json_path} and {md_path} ({results['n_trials']} trials, seed={results['seed']}).")
    print(
        f"Headlines: stability={hl['repair_stability_pct']:.1f}% "
        f"(scratch {hl['scratch_stability_pct']:.1f}%), "
        f"value_retained={hl['repair_value_retained_pct']:.1f}%, "
        f"feasible={hl['repair_feasible_pct']:.1f}%"
    )


if __name__ == "__main__":
    main()
