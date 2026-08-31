"""
reviewer.py — Interactive draft review module.

Presents each drafted email one-at-a-time in the terminal and lets the
user approve, edit, or skip. This is a prototype — no emails are sent.
Approved/edited drafts are marked in state for future reference.
"""

import os
import sys
import tempfile
import subprocess
from datetime import datetime

from colorama import init, Fore, Style, Back

from utils import logger
from state import StateManager


# Initialize colorama for Windows color support
init(autoreset=True)


# ---------------------------------------------------------------------------
# Display Helpers
# ---------------------------------------------------------------------------

def _separator(char: str = "=", width: int = 72) -> str:
    return char * width


def _display_candidate(candidate: dict, index: int, total: int):
    """Display a single candidate's draft email in a formatted block."""
    domain = candidate.get("domain", "?")
    company_name = candidate.get("company_name", domain)
    classification = candidate.get("classification", "unknown")
    contact_email = candidate.get("contact_email", "no email")
    url = candidate.get("url", "")
    enrichment = candidate.get("enrichment", {}) or {}
    email_draft = candidate.get("email_draft", {}) or {}

    track_color = Fore.CYAN if classification == "startup_partner" else Fore.YELLOW
    track_label = "Startup Partner" if classification == "startup_partner" else "SI Partner"

    print()
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print(f"  [DRAFT] {index}/{total} -- {Fore.GREEN}{Style.BRIGHT}{company_name}")
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print()
    print(f"  {Fore.WHITE}Company:     {Style.BRIGHT}{company_name}")
    print(f"  {Fore.WHITE}Website:     {Fore.BLUE}{url}")
    print(f"  {Fore.WHITE}Contact:     {Fore.GREEN}{contact_email}")
    print(f"  {Fore.WHITE}Track:       {track_color}{Style.BRIGHT}{track_label}")
    print(f"  {Fore.WHITE}Confidence:  {candidate.get('classification_confidence', '?')}")
    print()

    # Company context summary
    description = enrichment.get("description", "")
    if description:
        print(f"  {Fore.WHITE}{Style.DIM}Company Context:")
        # Wrap description to ~65 chars
        words = description[:300].split()
        line = "    "
        for word in words:
            if len(line) + len(word) + 1 > 68:
                print(f"  {Fore.WHITE}{Style.DIM}{line}")
                line = "    "
            line += word + " "
        if line.strip():
            print(f"  {Fore.WHITE}{Style.DIM}{line}")
        print()

    # Email draft
    subject = email_draft.get("subject", "[No subject]")
    body = email_draft.get("body", "[No body]")

    print(f"  {_separator('-')}")
    print(f"  {Fore.WHITE}{Style.BRIGHT}Subject: {Fore.CYAN}{subject}")
    print(f"  {_separator('-')}")
    print()

    # Print body with indentation
    for line in body.split("\n"):
        print(f"    {Fore.WHITE}{line}")

    print()
    print(f"  {_separator('-')}")
    print()


def _display_summary(approved: list, edited: list, skipped: list, remaining: int):
    """Display a summary of the review session."""
    print()
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print(f"  [SUMMARY] REVIEW SESSION")
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print()
    print(f"  {Fore.GREEN}[+] Approved:  {len(approved)}")
    if approved:
        for c in approved:
            print(f"      - {c.get('company_name', c.get('domain'))}")
    print(f"  {Fore.CYAN}[e] Edited:    {len(edited)}")
    if edited:
        for c in edited:
            print(f"      - {c.get('company_name', c.get('domain'))}")
    print(f"  {Fore.YELLOW}[-] Skipped:   {len(skipped)}")
    if skipped:
        for c in skipped:
            print(f"      - {c.get('company_name', c.get('domain'))}")
    print(f"  {Fore.WHITE}[ ] Remaining: {remaining}")
    print()
    print(f"  {Fore.WHITE}{Style.DIM}Note: This is a prototype -- no emails were sent.")
    print(f"  {Fore.WHITE}{Style.DIM}Approved drafts are saved in state.json for reference.")
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print()


# ---------------------------------------------------------------------------
# Editor
# ---------------------------------------------------------------------------

def _edit_email(current_subject: str, current_body: str) -> tuple[str, str]:
    """
    Let the user edit the email subject and body.
    
    Opens the content in the system's default text editor (notepad on Windows,
    $EDITOR or nano on Linux/Mac).
    """
    # Create a temp file with the current content
    content = f"SUBJECT: {current_subject}\n---\n{current_body}"

    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".txt",
            prefix="covasant_email_",
            delete=False,
            encoding="utf-8",
        ) as f:
            f.write(content)
            temp_path = f.name

        # Open editor
        if os.name == "nt":
            editor = os.environ.get("EDITOR", "notepad")
        else:
            editor = os.environ.get("EDITOR", "nano")

        print(f"\n  {Fore.CYAN}Opening editor ({editor})... Save and close to continue.")
        subprocess.call([editor, temp_path])

        # Read back
        with open(temp_path, "r", encoding="utf-8") as f:
            edited_content = f.read()

        # Parse subject and body
        subject = current_subject
        body = edited_content

        if edited_content.upper().startswith("SUBJECT:"):
            lines = edited_content.split("\n", 1)
            subject = lines[0].replace("SUBJECT:", "").strip()
            rest = lines[1] if len(lines) > 1 else ""
            if rest.strip().startswith("---"):
                body = rest.split("---", 1)[1].strip() if "---" in rest else rest.strip()
            else:
                body = rest.strip()
        
        return subject, body

    except Exception as e:
        logger.error(f"Editor failed: {e}")
        print(f"\n  {Fore.RED}Editor failed. Using original content.")
        return current_subject, current_body

    finally:
        try:
            os.unlink(temp_path)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Review Loop
# ---------------------------------------------------------------------------

def review_drafts(state: StateManager) -> dict:
    """
    Interactive review loop for drafted emails.
    
    Returns a summary dict with counts of approved, edited, skipped, remaining.
    """
    drafts = state.get_pending_drafts()

    if not drafts:
        print(f"\n  {Fore.YELLOW}No drafted emails to review.")
        print(f"  {Fore.WHITE}{Style.DIM}Run 'python main.py discover' first to find and draft candidates.")
        return {"approved": 0, "edited": 0, "skipped": 0, "remaining": 0}

    print(f"\n{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")
    print(f"  [REVIEW] COVASANT PARTNER OUTREACH -- DRAFT REVIEW")
    print(f"  {Fore.WHITE}{Style.DIM}  {len(drafts)} email(s) awaiting review")
    print(f"  {Fore.WHITE}{Style.DIM}  Prototype mode -- no emails will be sent")
    print(f"{Fore.WHITE}{Style.BRIGHT}{_separator('=')}")

    approved = []
    edited = []
    skipped = []

    for i, candidate in enumerate(drafts, 1):
        _display_candidate(candidate, i, len(drafts))

        while True:
            prompt = (
                f"  {Fore.WHITE}{Style.BRIGHT}"
                f"[{Fore.GREEN}A{Fore.WHITE}]pprove  "
                f"[{Fore.CYAN}E{Fore.WHITE}]dit  "
                f"[{Fore.YELLOW}S{Fore.WHITE}]kip  "
                f"[{Fore.RED}Q{Fore.WHITE}]uit"
                f"\n  {Fore.WHITE}Your choice: "
            )

            try:
                choice = input(prompt).strip().lower()
            except (EOFError, KeyboardInterrupt):
                choice = "q"

            if choice in ("a", "approve"):
                domain = candidate["domain"]
                state.set_status(domain, "approved")
                approved.append(candidate)
                print(f"\n  {Fore.GREEN}[OK] Approved: {candidate.get('company_name', domain)}")
                break

            elif choice in ("e", "edit"):
                email_draft = candidate.get("email_draft", {})
                new_subject, new_body = _edit_email(
                    email_draft.get("subject", ""),
                    email_draft.get("body", ""),
                )

                # Update the draft in state
                domain = candidate["domain"]
                email_draft["subject"] = new_subject
                email_draft["body"] = new_body
                email_draft["edited_at"] = datetime.now().isoformat()
                state.update_candidate(domain, {"email_draft": email_draft})

                # Show updated version
                print(f"\n  {Fore.CYAN}Updated draft:")
                print(f"  Subject: {new_subject}")
                print(f"  {_separator('-', 40)}")
                for line in new_body.split("\n")[:5]:
                    print(f"    {line}")
                if new_body.count("\n") > 5:
                    print(f"    {Fore.WHITE}{Style.DIM}... (truncated)")
                print()

                # Ask again after edit
                confirm = input(
                    f"  {Fore.WHITE}Approve this edited version? "
                    f"[{Fore.GREEN}Y{Fore.WHITE}]es / "
                    f"[{Fore.YELLOW}N{Fore.WHITE}]o: "
                ).strip().lower()

                if confirm in ("y", "yes"):
                    state.set_status(domain, "edited")
                    edited.append(candidate)
                    print(f"\n  {Fore.GREEN}[OK] Approved (edited): {candidate.get('company_name', domain)}")
                    break
                else:
                    print(f"  {Fore.YELLOW}Back to review options...")
                    continue

            elif choice in ("s", "skip"):
                domain = candidate["domain"]
                state.set_status(domain, "skipped")
                skipped.append(candidate)
                print(f"\n  {Fore.YELLOW}[-] Skipped: {candidate.get('company_name', domain)}")
                break

            elif choice in ("q", "quit"):
                remaining = len(drafts) - i
                print(f"\n  {Fore.RED}Quitting review. {remaining} draft(s) remain unreviewed.")
                _display_summary(approved, edited, skipped, remaining)
                state.log_run("review", {
                    "approved": len(approved),
                    "edited": len(edited),
                    "skipped": len(skipped),
                    "remaining": remaining,
                    "quit_early": True,
                })
                return {
                    "approved": len(approved),
                    "edited": len(edited),
                    "skipped": len(skipped),
                    "remaining": remaining,
                }

            else:
                print(f"  {Fore.RED}Invalid choice. Use A/E/S/Q.")

    remaining = 0
    _display_summary(approved, edited, skipped, remaining)
    state.log_run("review", {
        "approved": len(approved),
        "edited": len(edited),
        "skipped": len(skipped),
        "remaining": remaining,
        "quit_early": False,
    })

    return {
        "approved": len(approved),
        "edited": len(edited),
        "skipped": len(skipped),
        "remaining": remaining,
    }
