"""
main.py — CLI entry point for the Covasant Partner Outreach Agent.

Two-phase pipeline:
  Phase 1: python main.py discover   — Search, enrich, classify, draft
  Phase 2: python main.py review     — Interactive draft review (no sending)

Optional:
  python main.py status              — Show current state statistics
  python main.py export              — Export approved drafts to a readable file
"""

import argparse
import io
import json
import sys
from datetime import datetime
from pathlib import Path

# Fix Windows terminal encoding
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

from colorama import init, Fore, Style

from utils import setup_logging, load_config, logger
from state import StateManager
from searcher import discover_candidates
from enricher import enrich_all_candidates
from classifier import classify_all_candidates
from drafter import draft_all_emails
from reviewer import review_drafts


# Initialize colorama
init(autoreset=True)


# ---------------------------------------------------------------------------
# Banner
# ---------------------------------------------------------------------------

BANNER = f"""
{Fore.CYAN}{Style.BRIGHT}+==============================================================+
|                                                              |
|   [*] Covasant Partner Outreach Agent                        |
|       Discover > Enrich > Classify > Draft > Review          |
|                                                              |
|   Prototype -- No emails are sent automatically              |
|                                                              |
+==============================================================+{Style.RESET_ALL}
"""


# ---------------------------------------------------------------------------
# Phase 1: Discover Pipeline
# ---------------------------------------------------------------------------

def run_discover(config: dict, state: StateManager):
    """
    Execute the full Phase 1 pipeline:
    1. Search Google CSE for candidate companies
    2. Enrich candidates with website data
    3. Classify candidates by partner track
    4. Draft personalized outreach emails
    """
    print(BANNER)
    print(f"{Fore.WHITE}{Style.BRIGHT}  >> Phase 1: Research & Draft")
    print(f"{Fore.WHITE}  {'-' * 56}")
    print()

    # Step 1: Search
    print(f"{Fore.CYAN}{Style.BRIGHT}  Step 1/4 — Discovering candidate companies...")
    print(f"  {Fore.WHITE}{Style.DIM}Using Google Custom Search API")
    print()

    new_candidates = discover_candidates(config, state)

    if not new_candidates:
        # Check if there are candidates from previous runs at various stages
        discovered = state.get_discovered_candidates()
        enriched = state.get_enriched_candidates()
        classified = state.get_classified_candidates()

        if not discovered and not enriched and not classified:
            print(f"\n  {Fore.YELLOW}No new candidates found and no pending work.")
            print(f"  {Fore.WHITE}{Style.DIM}Try adjusting your search queries in config.yaml")
            _show_stats(state)
            return
        else:
            print(f"\n  {Fore.WHITE}No new candidates, but found pending work from previous runs.")
    else:
        # Add new candidates to state
        for candidate in new_candidates:
            state.add_candidate(candidate["domain"], candidate)

        print(f"\n  {Fore.GREEN}[OK] Found {len(new_candidates)} new candidates")

    # Step 2: Enrich
    print(f"\n{Fore.CYAN}{Style.BRIGHT}  Step 2/4 — Enriching candidates (website scraping)...")
    print(f"  {Fore.WHITE}{Style.DIM}Fetching homepages, about pages, contact pages")
    print(f"  {Fore.WHITE}{Style.DIM}Respecting robots.txt, 2s delay between requests")
    print()

    enriched_count = enrich_all_candidates(state, config)
    print(f"\n  {Fore.GREEN}[OK] Enriched {enriched_count} candidates")

    # Step 3: Classify
    print(f"\n{Fore.CYAN}{Style.BRIGHT}  Step 3/4 — Classifying candidates by partner track...")
    print(f"  {Fore.WHITE}{Style.DIM}Rule-based scoring + LLM for ambiguous cases")
    print()

    classified_count = classify_all_candidates(state, config)
    print(f"\n  {Fore.GREEN}[OK] Classified {classified_count} candidates")

    # Step 4: Draft
    print(f"\n{Fore.CYAN}{Style.BRIGHT}  Step 4/4 — Drafting personalized outreach emails...")
    print(f"  {Fore.WHITE}{Style.DIM}Using local LLM: {config.get('llm', {}).get('model', 'qwen3:8b')}")
    print()

    drafted_count = draft_all_emails(state, config)
    print(f"\n  {Fore.GREEN}[OK] Drafted {drafted_count} emails")

    # Summary
    print(f"\n{'=' * 60}")
    _show_stats(state)

    # Log this run
    state.log_run("discover", {
        "new_candidates": len(new_candidates),
        "enriched": enriched_count,
        "classified": classified_count,
        "drafted": drafted_count,
    })

    if drafted_count > 0:
        print(f"\n  {Fore.WHITE}{Style.BRIGHT}Next step: run {Fore.CYAN}python main.py review{Fore.WHITE} to review drafted emails")
    print()


# ---------------------------------------------------------------------------
# Phase 2: Review
# ---------------------------------------------------------------------------

def run_review(config: dict, state: StateManager):
    """Execute the Phase 2 interactive review."""
    print(BANNER)
    print(f"{Fore.WHITE}{Style.BRIGHT}  >> Phase 2: Draft Review")
    print(f"{Fore.WHITE}  {'-' * 56}")

    result = review_drafts(state)

    if result["approved"] + result["edited"] > 0:
        print(
            f"\n  {Fore.WHITE}{Style.DIM}"
            f"Approved/edited drafts are saved in state.json."
        )
        print(
            f"  {Fore.WHITE}{Style.DIM}"
            f"Run {Fore.CYAN}python main.py export{Fore.WHITE}{Style.DIM} "
            f"to export them to a readable file."
        )


# ---------------------------------------------------------------------------
# Status
# ---------------------------------------------------------------------------

def run_status(config: dict, state: StateManager):
    """Display current state statistics."""
    print(BANNER)
    print(f"{Fore.WHITE}{Style.BRIGHT}  [STATS] Current Status")
    print(f"{Fore.WHITE}  {'-' * 56}")
    _show_stats(state)


def _show_stats(state: StateManager):
    """Print state statistics."""
    stats = state.get_stats()
    print()
    print(f"  {Fore.WHITE}Total candidates:    {Style.BRIGHT}{stats['total_candidates']}")
    print(f"  {Fore.WHITE}Queries used today:  {stats['queries_used_today']}")
    print()

    if stats["status_counts"]:
        print(f"  {Fore.WHITE}Status breakdown:")
        status_colors = {
            "discovered": Fore.BLUE,
            "enriched": Fore.CYAN,
            "classified": Fore.MAGENTA,
            "drafted": Fore.YELLOW,
            "approved": Fore.GREEN,
            "edited": Fore.GREEN,
            "skipped": Fore.WHITE + Style.DIM,
        }
        for status, count in sorted(stats["status_counts"].items()):
            color = status_colors.get(status, Fore.WHITE)
            icon = {
                "discovered": "[~]",
                "enriched": "[i]",
                "classified": "[#]",
                "drafted": "[d]",
                "approved": "[+]",
                "edited": "[e]",
                "skipped": "[-]",
            }.get(status, " * ")
            print(f"    {icon} {color}{status:<14} {count}")
    print()


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def run_export(config: dict, state: StateManager):
    """Export approved/edited drafts to a readable text file."""
    print(BANNER)

    candidates = state.get_all_candidates()
    exportable = [
        c for c in candidates.values()
        if c.get("status") in ("approved", "edited", "drafted")
    ]

    if not exportable:
        print(f"  {Fore.YELLOW}No approved or drafted emails to export.")
        return

    export_path = Path("exported_drafts.txt")
    
    with open(export_path, "w", encoding="utf-8") as f:
        f.write("=" * 72 + "\n")
        f.write("  COVASANT PARTNER OUTREACH — EXPORTED DRAFTS\n")
        f.write(f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write("=" * 72 + "\n\n")

        for i, candidate in enumerate(exportable, 1):
            email_draft = candidate.get("email_draft", {})
            classification = candidate.get("classification", "unknown")
            track_label = "Startup Partner" if classification == "startup_partner" else "SI Partner"

            f.write(f"{'─' * 72}\n")
            f.write(f"  Draft #{i} — {candidate.get('company_name', candidate.get('domain'))}\n")
            f.write(f"{'─' * 72}\n")
            f.write(f"  Status:    {candidate.get('status', '?')}\n")
            f.write(f"  Company:   {candidate.get('company_name', '?')}\n")
            f.write(f"  Website:   {candidate.get('url', '?')}\n")
            f.write(f"  Contact:   {candidate.get('contact_email', '?')}\n")
            f.write(f"  Track:     {track_label}\n")
            f.write(f"\n")
            f.write(f"  Subject: {email_draft.get('subject', '[No subject]')}\n")
            f.write(f"{'─' * 40}\n")
            f.write(f"\n{email_draft.get('body', '[No body]')}\n\n")

    print(f"  {Fore.GREEN}[OK] Exported {len(exportable)} drafts to {Fore.CYAN}{export_path}")
    print()


# ---------------------------------------------------------------------------
# CLI Entry Point
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(
        description="Covasant Partner Outreach Agent — Discover, draft, and review partnership emails",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands:
  discover    Search for partner candidates, enrich, classify, and draft emails
  review      Interactively review drafted emails (approve / edit / skip)
  status      Show current pipeline status and statistics
  export      Export approved/drafted emails to a text file
        """,
    )

    parser.add_argument(
        "command",
        choices=["discover", "review", "status", "export"],
        help="Pipeline phase to execute",
    )

    parser.add_argument(
        "--config",
        default="config.yaml",
        help="Path to configuration file (default: config.yaml)",
    )

    parser.add_argument(
        "--state",
        default="state.json",
        help="Path to state file (default: state.json)",
    )

    parser.add_argument(
        "--verbose", "-v",
        action="store_true",
        help="Enable verbose logging",
    )

    args = parser.parse_args()

    # Setup logging
    if args.verbose:
        setup_logging("DEBUG")
    else:
        setup_logging("INFO")

    # Load config
    try:
        config = load_config(args.config)
    except FileNotFoundError as e:
        print(f"{Fore.RED}Error: {e}")
        sys.exit(1)

    # Initialize state
    state = StateManager(args.state)

    # Dispatch command
    commands = {
        "discover": run_discover,
        "review": run_review,
        "status": run_status,
        "export": run_export,
    }

    try:
        commands[args.command](config, state)
    except KeyboardInterrupt:
        print(f"\n\n  {Fore.YELLOW}Interrupted. State has been saved.")
        sys.exit(0)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
