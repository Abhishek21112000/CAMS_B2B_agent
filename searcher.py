"""
searcher.py — Tavily-powered company discovery module.

Queries the Tavily Search API to find potential Covasant partner companies
matching the configured search terms. Deduplicates against existing state
and tracks monthly credit usage.

Tavily free tier: 1,000 API credits/month, 100 RPM.
"""

from tavily import TavilyClient

from utils import logger, normalize_domain
from state import StateManager


# ---------------------------------------------------------------------------
# Tavily Search
# ---------------------------------------------------------------------------

def search_tavily(
    query: str,
    api_key: str,
    max_results: int = 10,
) -> list[dict]:
    """
    Execute a single Tavily search query.

    Returns a list of result dicts with keys: title, url, content.
    """
    try:
        client = TavilyClient(api_key=api_key)
        response = client.search(
            query=query,
            max_results=max_results,
            search_depth="basic",          # "basic" = 1 credit, "advanced" = 2
            include_answer=False,
            include_raw_content=False,
        )

        results = response.get("results", [])
        logger.info(f"Query '{query[:50]}...' returned {len(results)} results")
        return results

    except Exception as e:
        error_msg = str(e).lower()
        if "rate" in error_msg or "limit" in error_msg:
            logger.error("Tavily rate limit hit — slow down or wait")
        elif "api key" in error_msg or "unauthorized" in error_msg or "401" in error_msg:
            logger.error("Tavily API key invalid — check TAVILY_API_KEY in .env")
        else:
            logger.error(f"Tavily search failed: {e}")
        return []


# ---------------------------------------------------------------------------
# Discovery Pipeline
# ---------------------------------------------------------------------------

def discover_candidates(
    config: dict,
    state: StateManager,
) -> list[dict]:
    """
    Run search queries for both partner tracks, deduplicate against known
    candidates, and return new discoveries.

    Each returned candidate is a dict:
    {
        "company_name": str,
        "url": str,
        "domain": str,
        "snippet": str,
        "source_query": str,
        "track_hint": "startup" | "si",
    }
    """
    api_key = config["_env"]["tavily_api_key"]

    if not api_key:
        logger.error(
            "Missing TAVILY_API_KEY. "
            "Set it in .env or as an environment variable. "
            "Get a free key at https://tavily.com"
        )
        return []

    search_config = config.get("search", {})
    daily_quota = search_config.get("daily_quota", 100)
    target_count = search_config.get("target_candidates", 10)
    max_per_query = search_config.get("max_results_per_query", 10)

    known_domains = state.get_known_domains()
    new_candidates = []
    seen_domains = set(known_domains)  # Track within this run too

    # Combine queries from both tracks
    query_plan = []
    for query in search_config.get("startup_queries", []):
        query_plan.append((query, "startup"))
    for query in search_config.get("si_queries", []):
        query_plan.append((query, "si"))

    logger.info(
        f"Starting discovery: {len(query_plan)} queries planned, "
        f"{state.get_queries_used_today()}/{daily_quota} credits used today, "
        f"{len(known_domains)} known candidates"
    )

    for query_text, track_hint in query_plan:
        # Check quota before each query
        if not state.can_query(daily_quota):
            logger.warning(f"Daily quota ({daily_quota}) reached — stopping searches")
            break

        # Check if we've found enough candidates
        if len(new_candidates) >= target_count:
            logger.info(f"Reached target of {target_count} new candidates — stopping")
            break

        # Execute search via Tavily
        results = search_tavily(
            query=query_text,
            api_key=api_key,
            max_results=max_per_query,
        )
        state.increment_query_count(1)  # 1 credit per basic search

        # Process results
        for item in results:
            url = item.get("url", "")
            title = item.get("title", "")
            snippet = item.get("content", "")  # Tavily uses "content" for snippets

            domain = normalize_domain(url)
            if not domain:
                continue

            # Skip if already known or seen in this run
            if domain in seen_domains:
                logger.debug(f"Skipping known domain: {domain}")
                continue

            # Skip common non-company domains
            if _is_non_company_domain(domain):
                logger.debug(f"Skipping non-company domain: {domain}")
                continue

            # Skip URLs that look like blog posts or articles
            if _is_blog_or_article_url(url) or "blog." in domain.lower():
                logger.debug(f"Skipping likely blog/article URL: {url}")
                continue

            seen_domains.add(domain)

            candidate = {
                "company_name": _clean_title(title),
                "url": url,
                "domain": domain,
                "snippet": snippet,
                "source_query": query_text,
                "track_hint": track_hint,
            }
            new_candidates.append(candidate)
            logger.info(f"New candidate: {candidate['company_name']} ({domain}) [{track_hint}]")

            if len(new_candidates) >= target_count:
                break

    logger.info(
        f"Discovery complete: {len(new_candidates)} new candidates found, "
        f"{state.get_queries_used_today()}/{daily_quota} credits used today"
    )

    return new_candidates


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

# Domains that are aggregators/directories, not companies themselves
_NON_COMPANY_DOMAINS = {
    "linkedin.com", "twitter.com", "x.com", "facebook.com",
    "crunchbase.com", "g2.com", "capterra.com", "glassdoor.com",
    "indeed.com", "youtube.com", "medium.com", "substack.com",
    "github.com", "reddit.com", "wikipedia.org", "quora.com",
    "techcrunch.com", "venturebeat.com", "forbes.com", "bloomberg.com",
    "reuters.com", "wsj.com", "nytimes.com", "bbc.com",
    "google.com", "bing.com", "yahoo.com",
    "producthunt.com", "ycombinator.com", "angellist.com",
    "clutch.co", "goodfirms.co", "toptal.com",
    "aws.amazon.com", "azure.microsoft.com", "cloud.google.com",
    "microsoft.com", "salesforce.com", "oracle.com", "ibm.com", "sap.com",
    "gartner.com", "forrester.com", "mckinsey.com", "idc.com",
    "geekwire.com", "techtarget.com", "infoworld.com", "zdnet.com", "wired.com",
    "fastcompany.com", "businessinsider.com", "cnbc.com", "techradar.com",
    "towardsdatascience.com", "infoq.com", "cio.com", "computerworld.com",
    "pear.vc", "aifundingtracker.com", "betaboom.com", "cloudwars.com",
    "prnewswire.com", "prnasia.com", "businesswire.com", "globenewswire.com",
    "wsav.com", "instagram.com", "tiktok.com",
    "martechseries.com", "ndtv.com", "turingpost.com",
    "economictimes.indiatimes.com", "m.economictimes.com", "thehindubusinessline.com",
    "globalmarketstudies.com", "marketresearch.com", "grandviewresearch.com",
    "fortunebusinessinsights.com", "market.us",
    "activantcapital.com", "community.hpe.com",
    "covasant.com",  # Don't find ourselves
}


def _is_blog_or_article_url(url: str) -> bool:
    """Check if the URL path strongly suggests it is a blog post, news, or article."""
    url_lower = url.lower()
    blog_indicators = [
        "/blog/", "/news/", "/article/", "/press/", "/insights/",
        "/post/", "/story/", "/opinion/", "/podcast/",
        # common year/month patterns in URLs like /2023/10/ or /2024/01/
        "/2023/", "/2024/", "/2025/", "/2026/"
    ]
    return any(indicator in url_lower for indicator in blog_indicators)


def _is_non_company_domain(domain: str) -> bool:
    """Check if a domain is a known aggregator/directory/non-company."""
    for blocked in _NON_COMPANY_DOMAINS:
        if domain == blocked or domain.endswith("." + blocked):
            return True
    return False


def _clean_title(title: str) -> str:
    """Clean a search result title to extract a company name."""
    # Remove common suffixes
    for sep in [" | ", " - ", " – ", " — ", " :: "]:
        if sep in title:
            title = title.split(sep)[0]
    return title.strip()
