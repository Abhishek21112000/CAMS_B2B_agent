"""
classifier.py — Partner track classification module.

Classifies enriched candidates as Startup Partner, SI Partner, or Skip
using a two-stage approach:
  1. Rule-based keyword/signal scoring (fast, no LLM cost)
  2. LLM-assisted classification (only for ambiguous cases)
"""

import re
import ollama as ollama_client

from utils import logger
from state import StateManager


# ---------------------------------------------------------------------------
# Rule-Based Scoring
# ---------------------------------------------------------------------------

def _score_track(text: str, criteria: dict) -> float:
    """
    Score how well a text matches a partner-track profile.
    
    Returns a score >= 0. Higher = better fit.
    """
    text_lower = text.lower()
    score = 0.0

    # Positive keyword matches
    keywords = criteria.get("keywords", [])
    for kw in keywords:
        count = text_lower.count(kw.lower())
        if count > 0:
            score += 2.0 * min(count, 3)  # Cap contribution per keyword

    # Positive signals
    signals = criteria.get("signals", [])
    for sig in signals:
        if sig.lower() in text_lower:
            score += 1.5

    # Anti-signals (negative)
    anti_signals = criteria.get("anti_signals", [])
    for anti in anti_signals:
        if anti.lower() in text_lower:
            score -= 3.0

    return max(score, 0.0)


def classify_rule_based(candidate: dict, config: dict) -> dict:
    """
    Classify a candidate using rule-based keyword scoring.
    
    Returns:
    {
        "classification": "startup_partner" | "si_partner" | "skip",
        "confidence": "high" | "medium" | "low",
        "startup_score": float,
        "si_score": float,
        "method": "rule_based",
    }
    """
    criteria = config.get("partner_criteria", {})
    startup_criteria = criteria.get("startup", {})
    si_criteria = criteria.get("si", {})

    # Build the text corpus from all available candidate data
    text_parts = [
        candidate.get("company_name", ""),
        candidate.get("snippet", ""),
    ]
    enrichment = candidate.get("enrichment", {})
    if isinstance(enrichment, dict):
        text_parts.extend([
            enrichment.get("description", ""),
            enrichment.get("full_context", ""),
        ])
        text_parts.extend(enrichment.get("page_titles", []))

    text = " ".join(str(p) for p in text_parts if p)

    startup_score = _score_track(text, startup_criteria)
    si_score = _score_track(text, si_criteria)

    # Classification logic
    min_threshold = 3.0  # Minimum score to be considered a fit

    if startup_score < min_threshold and si_score < min_threshold:
        classification = "skip"
        confidence = "high" if max(startup_score, si_score) < 1.0 else "low"
    elif startup_score > si_score * 1.5 and startup_score >= min_threshold:
        classification = "startup_partner"
        confidence = "high" if startup_score > si_score * 2.5 else "medium"
    elif si_score > startup_score * 1.5 and si_score >= min_threshold:
        classification = "si_partner"
        confidence = "high" if si_score > startup_score * 2.5 else "medium"
    elif startup_score >= min_threshold or si_score >= min_threshold:
        # Scores are close — this is ambiguous
        classification = "startup_partner" if startup_score >= si_score else "si_partner"
        confidence = "low"
    else:
        classification = "skip"
        confidence = "low"

    return {
        "classification": classification,
        "confidence": confidence,
        "startup_score": round(startup_score, 1),
        "si_score": round(si_score, 1),
        "method": "rule_based",
    }


# ---------------------------------------------------------------------------
# LLM-Assisted Classification
# ---------------------------------------------------------------------------

def classify_with_llm(candidate: dict, config: dict) -> dict:
    """
    Use the local LLM to classify an ambiguous candidate.
    
    Only called when rule-based classification has low confidence.
    """
    llm_config = config.get("llm", {})
    model = llm_config.get("model", "qwen3:8b")
    endpoint = llm_config.get("endpoint", "http://localhost:11434")

    # Build context about the candidate
    enrichment = candidate.get("enrichment", {})
    company_name = candidate.get("company_name", "Unknown")
    description = enrichment.get("description", "") if isinstance(enrichment, dict) else ""
    context = enrichment.get("full_context", "")[:1500] if isinstance(enrichment, dict) else ""

    prompt = f"""You are classifying a company for a partnership program. Based on the information below, classify this company into ONE of these categories:

1. **startup_partner** — An early-stage AI/agentic startup or ISV building vertical AI products. They would benefit from embedding an enterprise agent-governance/orchestration platform (like CAMS) instead of building one themselves.

2. **si_partner** — A regional or boutique systems integrator / AI consultancy that delivers enterprise AI implementations. They serve industries like BFSI, healthcare, manufacturing, or retail, and could deliver CAMS deployments for their clients.

3. **skip** — The company does not fit either partner profile (e.g., too large, wrong industry, not AI-related, or is a competitor).

Company: {company_name}
Website: {candidate.get('url', '')}
Description: {description}
Additional context: {context[:1000]}

Respond with ONLY a JSON object in this exact format (no other text):
{{"classification": "startup_partner" or "si_partner" or "skip", "reason": "one sentence explanation"}}"""

    try:
        response = ollama_client.chat(
            model=model,
            messages=[
                {"role": "system", "content": "/no_think You are a precise classification assistant. Respond only with the requested JSON."},
                {"role": "user", "content": prompt},
            ],
            options={
                "temperature": 0.3,  # Low temp for classification
                "num_predict": 200,
            },
        )

        raw_response = response.message.content.strip()

        # Strip thinking tags if present
        raw_response = _strip_thinking(raw_response)

        # Parse JSON from response
        import json
        # Try to find JSON in the response
        json_match = re.search(r"\{[^}]+\}", raw_response)
        if json_match:
            result = json.loads(json_match.group())
            classification = result.get("classification", "skip")
            reason = result.get("reason", "")

            if classification not in ("startup_partner", "si_partner", "skip"):
                classification = "skip"

            return {
                "classification": classification,
                "confidence": "medium",
                "reason": reason,
                "method": "llm",
            }

    except Exception as e:
        logger.warning(f"LLM classification failed for {candidate.get('domain')}: {e}")

    # Fallback to skip if LLM fails
    return {
        "classification": "skip",
        "confidence": "low",
        "reason": "LLM classification failed",
        "method": "llm_fallback",
    }


def _strip_thinking(text: str) -> str:
    """Remove <think>...</think> blocks from qwen3 output."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()


# ---------------------------------------------------------------------------
# Classification Pipeline
# ---------------------------------------------------------------------------

def classify_candidate(candidate: dict, config: dict) -> dict:
    """
    Classify a single candidate using the two-stage approach.
    
    Stage 1: Rule-based scoring (fast)
    Stage 2: LLM confirmation (only if Stage 1 is ambiguous)
    """
    # Stage 1: Rule-based
    result = classify_rule_based(candidate, config)

    logger.debug(
        f"Rule-based: {candidate.get('domain')} → {result['classification']} "
        f"(confidence={result['confidence']}, "
        f"startup={result['startup_score']}, si={result['si_score']})"
    )

    # Stage 2: LLM (only for low-confidence or skip-with-some-signal cases)
    if result["confidence"] == "low" and result["classification"] != "skip":
        logger.info(
            f"Ambiguous classification for {candidate.get('domain')} — consulting LLM"
        )
        llm_result = classify_with_llm(candidate, config)
        if llm_result["classification"] != "skip":
            result = llm_result
            result["startup_score"] = result.get("startup_score", 0)
            result["si_score"] = result.get("si_score", 0)

    return result


def classify_all_candidates(
    state: StateManager,
    config: dict,
) -> int:
    """
    Classify all enriched candidates.
    Returns the count of classified (non-skipped) candidates.
    """
    candidates = state.get_enriched_candidates()
    if not candidates:
        logger.info("No candidates to classify")
        return 0

    logger.info(f"Classifying {len(candidates)} candidates...")
    classified_count = 0
    skipped_count = 0

    for candidate in candidates:
        domain = candidate["domain"]
        try:
            result = classify_candidate(candidate, config)

            # Update state with classification
            state.update_candidate(domain, {
                "classification": result["classification"],
                "classification_confidence": result.get("confidence", "unknown"),
                "classification_detail": result,
            })

            if result["classification"] == "skip":
                state.set_status(domain, "skipped")
                skipped_count += 1
                logger.info(f"Skipped {domain}: not a partner fit")
            else:
                state.set_status(domain, "classified")
                classified_count += 1
                logger.info(
                    f"Classified {domain} as {result['classification']} "
                    f"(confidence: {result.get('confidence', '?')})"
                )

        except Exception as e:
            logger.error(f"Failed to classify {domain}: {e}")

    logger.info(
        f"Classification complete: {classified_count} classified, "
        f"{skipped_count} skipped"
    )
    return classified_count
