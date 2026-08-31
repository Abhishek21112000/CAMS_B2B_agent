"""
state.py — JSON-based state persistence for the Covasant Partner Outreach Agent.

Manages the single source of truth (state.json) for all discovered candidates,
their enrichment data, classification, drafted emails, and review status.
Prevents duplicate work across re-runs and tracks Google CSE quota usage.
"""

import json
import os
from datetime import datetime, date
from pathlib import Path
from typing import Optional

from utils import logger, normalize_domain


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

STATE_FILE = "state.json"

# Valid status progression
STATUSES = [
    "discovered",   # Found via Google CSE
    "enriched",     # Website scraped, contact info extracted
    "classified",   # Assigned a partner track (or skipped)
    "drafted",      # Email drafted by LLM
    "approved",     # Human approved the draft
    "edited",       # Human edited and approved the draft
    "skipped",      # Human chose to skip
]


# ---------------------------------------------------------------------------
# State Manager
# ---------------------------------------------------------------------------

class StateManager:
    """Manages persistent state for all outreach candidates."""

    def __init__(self, state_path: str = STATE_FILE):
        self.state_path = Path(state_path)
        self._state: dict = self._load()

    # --- Persistence ---

    def _load(self) -> dict:
        """Load state from disk, or initialize empty state."""
        if self.state_path.exists():
            try:
                with open(self.state_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                logger.info(f"Loaded state: {len(data.get('candidates', {}))} candidates")
                return data
            except (json.JSONDecodeError, KeyError) as e:
                logger.warning(f"Corrupted state file, backing up and starting fresh: {e}")
                backup = self.state_path.with_suffix(".json.bak")
                self.state_path.rename(backup)
                return self._empty_state()
        return self._empty_state()

    def _empty_state(self) -> dict:
        """Return a fresh empty state structure."""
        return {
            "candidates": {},          # keyed by domain
            "quota": {
                "date": str(date.today()),
                "queries_used": 0,
            },
            "run_history": [],
        }

    def save(self):
        """Persist state to disk with atomic write."""
        # Write to temp file first, then rename for atomicity
        tmp_path = self.state_path.with_suffix(".json.tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(self._state, f, indent=2, ensure_ascii=False, default=str)
        # Atomic rename (works on Windows with replace)
        if os.name == "nt":
            # Windows: os.replace is atomic
            os.replace(str(tmp_path), str(self.state_path))
        else:
            os.replace(str(tmp_path), str(self.state_path))
        logger.debug("State saved to disk")

    # --- Quota Tracking ---

    def get_queries_used_today(self) -> int:
        """Get the number of Google CSE queries used today."""
        quota = self._state.get("quota", {})
        if quota.get("date") != str(date.today()):
            # New day — reset counter
            self._state["quota"] = {
                "date": str(date.today()),
                "queries_used": 0,
            }
            return 0
        return quota.get("queries_used", 0)

    def increment_query_count(self, count: int = 1):
        """Increment the daily query counter."""
        if self._state["quota"].get("date") != str(date.today()):
            self._state["quota"] = {
                "date": str(date.today()),
                "queries_used": 0,
            }
        self._state["quota"]["queries_used"] += count
        self.save()

    def can_query(self, daily_limit: int = 100) -> bool:
        """Check if we're within the daily query quota."""
        return self.get_queries_used_today() < daily_limit

    # --- Candidate Management ---

    def get_all_candidates(self) -> dict:
        """Return all candidates."""
        return self._state.get("candidates", {})

    def get_candidate(self, domain: str) -> Optional[dict]:
        """Get a candidate by domain."""
        return self._state.get("candidates", {}).get(domain)

    def has_candidate(self, domain: str) -> bool:
        """Check if a candidate domain already exists in state."""
        return domain in self._state.get("candidates", {})

    def add_candidate(self, domain: str, data: dict):
        """Add a new candidate to state."""
        if "candidates" not in self._state:
            self._state["candidates"] = {}

        now = datetime.now().isoformat()
        data.setdefault("domain", domain)
        data.setdefault("discovered_at", now)
        data.setdefault("status", "discovered")
        data.setdefault("status_history", [])
        data["status_history"].append({"status": "discovered", "at": now})

        self._state["candidates"][domain] = data
        self.save()
        logger.info(f"Added candidate: {domain}")

    def update_candidate(self, domain: str, updates: dict):
        """Update fields on an existing candidate."""
        if domain not in self._state.get("candidates", {}):
            logger.warning(f"Cannot update unknown candidate: {domain}")
            return

        candidate = self._state["candidates"][domain]
        candidate.update(updates)
        self.save()

    def set_status(self, domain: str, status: str):
        """Set the status of a candidate and log it in history."""
        if domain not in self._state.get("candidates", {}):
            return

        now = datetime.now().isoformat()
        candidate = self._state["candidates"][domain]
        candidate["status"] = status
        candidate.setdefault("status_history", []).append(
            {"status": status, "at": now}
        )
        self.save()
        logger.debug(f"{domain} → {status}")

    # --- Filtered Queries ---

    def get_candidates_by_status(self, status: str) -> list[dict]:
        """Return all candidates with a given status."""
        return [
            c for c in self._state.get("candidates", {}).values()
            if c.get("status") == status
        ]

    def get_pending_drafts(self) -> list[dict]:
        """Return all candidates with drafted emails awaiting review."""
        return self.get_candidates_by_status("drafted")

    def get_discovered_candidates(self) -> list[dict]:
        """Return candidates that need enrichment."""
        return self.get_candidates_by_status("discovered")

    def get_enriched_candidates(self) -> list[dict]:
        """Return candidates that need classification."""
        return self.get_candidates_by_status("enriched")

    def get_classified_candidates(self) -> list[dict]:
        """Return candidates that need email drafting."""
        return self.get_candidates_by_status("classified")

    def get_known_domains(self) -> set[str]:
        """Return set of all known candidate domains."""
        return set(self._state.get("candidates", {}).keys())

    # --- Run History ---

    def log_run(self, phase: str, summary: dict):
        """Log a pipeline run for audit trail."""
        self._state.setdefault("run_history", []).append({
            "phase": phase,
            "timestamp": datetime.now().isoformat(),
            "summary": summary,
        })
        self.save()

    # --- Statistics ---

    def get_stats(self) -> dict:
        """Return a summary of current state."""
        candidates = self._state.get("candidates", {})
        status_counts = {}
        for c in candidates.values():
            s = c.get("status", "unknown")
            status_counts[s] = status_counts.get(s, 0) + 1

        return {
            "total_candidates": len(candidates),
            "status_counts": status_counts,
            "queries_used_today": self.get_queries_used_today(),
        }
