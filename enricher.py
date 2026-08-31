"""
enricher.py — Website scraping and contact extraction module.

For each discovered candidate, fetches their public website pages
(respecting robots.txt), extracts contact emails and company context
for use in personalized outreach.
"""

import re
import time
import requests
from urllib.parse import urlparse, urljoin
from urllib.robotparser import RobotFileParser
from bs4 import BeautifulSoup

from utils import (
    logger,
    RateLimiter,
    extract_emails,
    pick_best_email,
    normalize_domain,
    build_page_urls,
    clean_text,
)
from state import StateManager


# ---------------------------------------------------------------------------
# Robots.txt Checker
# ---------------------------------------------------------------------------

class RobotsChecker:
    """Checks robots.txt compliance for a given domain."""

    def __init__(self, user_agent: str):
        self.user_agent = user_agent
        self._cache: dict[str, RobotFileParser] = {}

    def can_fetch(self, url: str) -> bool:
        """Check if the user agent is allowed to fetch the given URL."""
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"

        if base not in self._cache:
            rp = RobotFileParser()
            robots_url = f"{base}/robots.txt"
            rp.set_url(robots_url)
            try:
                rp.read()
            except Exception as e:
                logger.debug(f"Could not read robots.txt for {base}: {e}")
                # If we can't read robots.txt, assume access is allowed
                self._cache[base] = None
                return True
            self._cache[base] = rp

        rp = self._cache[base]
        if rp is None:
            return True
        return rp.can_fetch(self.user_agent, url)


# ---------------------------------------------------------------------------
# Page Fetcher
# ---------------------------------------------------------------------------

def fetch_page(
    url: str,
    user_agent: str,
    timeout: int = 15,
) -> tuple[str, str]:
    """
    Fetch a single page and return (html_content, final_url).
    Returns ("", "") on failure.
    """
    headers = {
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        response = requests.get(
            url,
            headers=headers,
            timeout=timeout,
            allow_redirects=True,
        )
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "")
        if "text/html" not in content_type and "application/xhtml" not in content_type:
            logger.debug(f"Non-HTML content at {url}: {content_type}")
            return "", ""

        return response.text, response.url

    except requests.exceptions.HTTPError as e:
        status = e.response.status_code if e.response else "?"
        logger.debug(f"HTTP {status} fetching {url}")
        return "", ""

    except requests.exceptions.RequestException as e:
        logger.debug(f"Failed to fetch {url}: {e}")
        return "", ""


# ---------------------------------------------------------------------------
# Content Extraction
# ---------------------------------------------------------------------------

def extract_company_info(html: str, url: str) -> dict:
    """
    Extract useful information from an HTML page:
    - emails found on the page
    - meta description
    - main text content (cleaned)
    - page title
    """
    soup = BeautifulSoup(html, "html.parser")

    # Remove script/style/nav/footer elements to get cleaner text
    for tag in soup(["script", "style", "nav", "footer", "header", "iframe", "noscript"]):
        tag.decompose()

    info = {
        "emails": [],
        "title": "",
        "meta_description": "",
        "text_content": "",
    }

    # Page title
    title_tag = soup.find("title")
    if title_tag and title_tag.string:
        info["title"] = title_tag.string.strip()

    # Meta description
    meta_desc = soup.find("meta", attrs={"name": re.compile(r"description", re.I)})
    if meta_desc:
        info["meta_description"] = (meta_desc.get("content") or "").strip()

    # OG description as fallback
    if not info["meta_description"]:
        og_desc = soup.find("meta", attrs={"property": "og:description"})
        if og_desc:
            info["meta_description"] = (og_desc.get("content") or "").strip()

    # Extract emails from the full HTML (catches mailto: links too)
    info["emails"] = extract_emails(html)

    # Also extract from mailto: links specifically
    for link in soup.find_all("a", href=True):
        href = link["href"]
        if href.startswith("mailto:"):
            email = href.replace("mailto:", "").split("?")[0].strip()
            if email and email not in info["emails"]:
                info["emails"].append(email.lower())

    # Main text content — get visible text
    text = soup.get_text(separator=" ", strip=True)
    info["text_content"] = clean_text(text, max_length=3000)

    return info


# ---------------------------------------------------------------------------
# Enrichment Pipeline
# ---------------------------------------------------------------------------

def enrich_candidate(
    candidate: dict,
    config: dict,
    robots_checker: RobotsChecker,
    rate_limiter: RateLimiter,
) -> dict:
    """
    Enrich a single candidate with website data.

    Fetches multiple pages (home, about, contact) and aggregates
    emails + company context.

    Returns an enrichment dict to be stored in the candidate's state.
    """
    crawl_config = config.get("crawling", {})
    user_agent = crawl_config.get("user_agent", "CovasantPartnerBot/1.0")
    timeout = crawl_config.get("timeout", 15)
    target_pages = crawl_config.get("target_pages", ["/", "/about", "/contact"])

    base_url = candidate.get("url", "")
    domain = candidate.get("domain", "")

    if not base_url:
        return {"error": "No URL provided"}

    # Build page URLs to fetch
    page_urls = build_page_urls(base_url, target_pages)

    all_emails = []
    all_text = []
    meta_description = ""
    page_titles = []
    pages_fetched = 0

    for page_url in page_urls:
        # Check robots.txt
        if not robots_checker.can_fetch(page_url):
            logger.debug(f"Blocked by robots.txt: {page_url}")
            continue

        # Rate limit
        rate_limiter.wait()

        # Fetch
        html, final_url = fetch_page(page_url, user_agent, timeout)
        if not html:
            continue

        pages_fetched += 1

        # Extract info
        page_info = extract_company_info(html, final_url)

        # Aggregate
        all_emails.extend(page_info["emails"])
        if page_info["text_content"]:
            all_text.append(page_info["text_content"])
        if page_info["meta_description"] and not meta_description:
            meta_description = page_info["meta_description"]
        if page_info["title"]:
            page_titles.append(page_info["title"])

    # Deduplicate emails
    unique_emails = list(dict.fromkeys(all_emails))

    # Pick the best contact email
    best_email = pick_best_email(unique_emails, domain)

    # Combine text content (truncate to keep state manageable)
    combined_text = " ".join(all_text)
    combined_text = clean_text(combined_text, max_length=4000)

    # Build enrichment result
    enrichment = {
        "contact_email": best_email,
        "all_emails": unique_emails[:10],  # Keep up to 10
        "description": meta_description or combined_text[:500],
        "full_context": combined_text,
        "page_titles": page_titles,
        "pages_fetched": pages_fetched,
        "enriched_at": __import__("datetime").datetime.now().isoformat(),
    }

    logger.info(
        f"Enriched {domain}: {pages_fetched} pages, "
        f"{len(unique_emails)} emails found, "
        f"best contact: {best_email or 'none'}"
    )

    return enrichment


def enrich_all_candidates(
    state: StateManager,
    config: dict,
) -> int:
    """
    Enrich all discovered (un-enriched) candidates.
    Returns the count of successfully enriched candidates.
    """
    crawl_config = config.get("crawling", {})
    user_agent = crawl_config.get("user_agent", "CovasantPartnerBot/1.0")
    delay = crawl_config.get("request_delay", 2.0)

    robots_checker = RobotsChecker(user_agent)
    rate_limiter = RateLimiter(delay)

    candidates = state.get_discovered_candidates()
    if not candidates:
        logger.info("No candidates to enrich")
        return 0

    logger.info(f"Enriching {len(candidates)} candidates...")
    enriched_count = 0

    for candidate in candidates:
        domain = candidate["domain"]
        try:
            enrichment = enrich_candidate(
                candidate, config, robots_checker, rate_limiter
            )

            # Update state
            state.update_candidate(domain, {"enrichment": enrichment})

            if enrichment.get("contact_email"):
                state.update_candidate(domain, {
                    "contact_email": enrichment["contact_email"]
                })

            state.set_status(domain, "enriched")
            enriched_count += 1

        except Exception as e:
            logger.error(f"Failed to enrich {domain}: {e}")
            state.update_candidate(domain, {
                "enrichment": {"error": str(e)}
            })

    logger.info(f"Enrichment complete: {enriched_count}/{len(candidates)} candidates enriched")
    return enriched_count
