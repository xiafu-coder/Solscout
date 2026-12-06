"""CLI entry point.

    python -m solscout.cli run            # one-shot scan + brief
    python -m solscout.cli run --pages 3 --top 14
    python -m solscout.cli watch --interval 1800
"""

from __future__ import annotations

import argparse
import os
import sys
import time

from .brief import render_brief
from .cg import CoinGeckoClient
from .scout import load_ruleset, run_scan, save_run


def _do_run(args) -> int:
    rules = load_ruleset(args.ruleset)
    client = CoinGeckoClient.from_env()
    result = run_scan(client, rules, pages=args.pages, top=args.top)
    result.api_call_lines = [c.as_line() for c in client.log]

    out_dir = args.out
    os.makedirs(out_dir, exist_ok=True)
    stamp = result.finished_at.replace(":", "").replace(" ", "-")[:15]
    brief_path = os.path.join(out_dir, f"brief-{stamp}.md")
    with open(brief_path, "w", encoding="utf-8") as fh:
        fh.write(render_brief(result))
    json_path = save_run(result, out_dir, client.log)

    print(
        f"Screened: {len(result.screened)}  watchlist: {len(result.watchlist)}  "
        f"incomplete: {len(result.incomplete)}  dropped: {len(result.dropped)}"
    )
    print(f"API calls: {len(client.log)}")
    print(f"Brief: {brief_path}")
    print(f"Audit JSON: {json_path}")
    if args.telegram:
        from .telegram import send_brief  # optional

        send_brief(render_brief(result))
        print("Telegram: sent")
    return 0


def _do_watch(args) -> int:
    rules = load_ruleset(args.ruleset)
    while True:
        try:
            _do_run(args)
        except Exception as exc:  # keep the loop alive
            print(f"run failed: {exc}", file=sys.stderr)
        time.sleep(args.interval)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="solscout")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="one-shot scan and brief")
    p_run.add_argument("--pages", type=int, default=3, help="megafilter pages (20 pools/page)")
    p_run.add_argument("--top", type=int, default=14, help="deep-screen the N most liquid new pools")
    p_run.add_argument("--out", default="reports", help="output directory")
    p_run.add_argument("--ruleset", default=None, help="path to a custom ruleset.yml")
    p_run.add_argument("--telegram", action="store_true", help="also post the brief to Telegram")

    p_watch = sub.add_parser("watch", help="run in a loop")
    p_watch.add_argument("--interval", type=int, default=1800, help="seconds between scans")
    p_watch.add_argument("--pages", type=int, default=3)
    p_watch.add_argument("--top", type=int, default=14)
    p_watch.add_argument("--out", default="reports")
    p_watch.add_argument("--ruleset", default=None)
    p_watch.add_argument("--telegram", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "run":
        return _do_run(args)
    return _do_watch(args)


if __name__ == "__main__":
    raise SystemExit(main())
