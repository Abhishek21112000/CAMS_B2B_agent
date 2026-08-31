"""
utils.py — Shared helpers for the Covasant Partner Outreach Agent.

Provides logging setup, rate limiting, email extraction, URL normalization,
and configuration loading.
"""

import logging
import re
import time
import yaml
import os
from pathlib import Path
from urllib.parse import urlparse, urljoin
from dotenv import load_dotenv


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def setup_logging(level: str = "INFO") -> logging.Logger:
    """Configure and return the application logger."""
    logger = logging.getLogger("covasant_outreach")
    if not logger.handlers:
        handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s  %(levelname)-8s  %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    return logger


logger = setup_logging()


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def load_config(config_path: str = "config.yaml") -> dict:
    """Load YAML configuration and merge with environment variables."""
    config_file = Path(config_path)
    if not config_file.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with open(config_file, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)

    # Load .env file if it exists
    env_path = config_file.parent / ".env"
    if env_path.exists():
        load_dotenv(env_path)

    # Inject environment variables into config
    config["_env"] = {
        "tavily_api_key": os.getenv("TAVILY_API_KEY", ""),
        "sender_email": os.getenv("SENDER_EMAIL", config.get("email", {}).get("sender_email", "")),
    }

    return config


# ---------------------------------------------------------------------------
# Rate Limiting
# ---------------------------------------------------------------------------

class RateLimiter:
    """Simple rate limiter that enforces a minimum delay between calls."""

    def __init__(self, delay_seconds: float = 2.0):
        self.delay = delay_seconds
        self._last_call: float = 0.0

    def wait(self):
        """Block until the minimum delay has elapsed since the last call."""
        elapsed = time.time() - self._last_call
        if elapsed < self.delay:
            sleep_time = self.delay - elapsed
            logger.debug(f"Rate limiter: sleeping {sleep_time:.1f}s")
            time.sleep(sleep_time)
        self._last_call = time.time()


# ---------------------------------------------------------------------------
# Email Extraction
# ---------------------------------------------------------------------------

# Regex for email addresses — intentionally broad, filtered afterward
_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}",
    re.IGNORECASE,
)

# Preferred prefixes for partnership/business contact emails (ranked)
_PREFERRED_PREFIXES = [
    "partners", "partnerships", "partner",
    "hello", "hi",
    "contact", "info", "business", "sales",
    "general", "enquiries", "inquiries",
]

# Email addresses to ignore (common false positives)
_IGNORE_EMAILS = {
    "example@example.com",
    "your@email.com",
    "email@example.com",
    "name@company.com",
    "user@domain.com",
}

# Domains that are not real contact emails
_IGNORE_DOMAINS = {
    "example.com", "sentry.io", "wixpress.com", "w3.org",
    "schema.org", "googleapis.com", "gravatar.com",
    "facebook.com", "twitter.com", "github.com",
}


def extract_emails(text: str) -> list[str]:
    """Extract email addresses from text, filtered and deduplicated."""
    raw = _EMAIL_RE.findall(text)
    seen = set()
    result = []
    for email in raw:
        email_lower = email.lower().strip()
        domain = email_lower.split("@")[1] if "@" in email_lower else ""
        if email_lower in seen:
            continue
        if email_lower in _IGNORE_EMAILS:
            continue
        if domain in _IGNORE_DOMAINS:
            continue
        # Skip image/file extensions masquerading as emails
        if domain.endswith((".png", ".jpg", ".svg", ".gif", ".css", ".js")):
            continue
        seen.add(email_lower)
        result.append(email_lower)
    return result


def pick_best_email(emails: list[str], company_domain: str = "") -> str | None:
    """Pick the best contact email from a list, preferring generic business addresses."""
    if not emails:
        return None

    # Score each email
    scored = []
    for email in emails:
        prefix = email.split("@")[0].lower()
        domain = email.split("@")[1].lower() if "@" in email else ""
        score = 0

        # Prefer emails on the company's own domain
        if company_domain and company_domain in domain:
            score += 10

        # Prefer generic business prefixes
        for i, pref in enumerate(_PREFERRED_PREFIXES):
            if prefix.startswith(pref):
                score += 20 - i  # Higher score for earlier prefixes
                break

        # Penalize personal-looking emails (first.last@ or single-name@)
        if "." in prefix and len(prefix.split(".")) == 2:
            parts = prefix.split(".")
            if all(p.isalpha() and len(p) > 2 for p in parts):
                score -= 5  # Likely a personal email

        scored.append((score, email))

    scored.sort(key=lambda x: x[0], reverse=True)
    return scored[0][1]


# ---------------------------------------------------------------------------
# URL Helpers
# ---------------------------------------------------------------------------

def normalize_domain(url: str) -> str:
    """Extract and normalize the domain from a URL."""
    parsed = urlparse(url)
    domain = parsed.netloc or parsed.path
    domain = domain.lower().strip()
    if domain.startswith("www."):
        domain = domain[4:]
    # Remove port if present
    if ":" in domain:
        domain = domain.split(":")[0]
    return domain


def build_page_urls(base_url: str, paths: list[str]) -> list[str]:
    """Build full URLs for a list of relative paths from a base URL."""
    # Ensure base URL has a scheme
    if not base_url.startswith(("http://", "https://")):
        base_url = "https://" + base_url
    return [urljoin(base_url, path) for path in paths]


def clean_text(text: str, max_length: int = 2000) -> str:
    """Clean extracted text: collapse whitespace, truncate."""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_length:
        text = text[:max_length] + "..."
    return text
