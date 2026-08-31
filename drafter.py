"""
drafter.py — Email drafting module using local Ollama LLM.

Generates personalized partnership outreach emails by combining Covasant's
partner program context with research about each target company. Strips
<think> tags from qwen3 output and extracts only the final email.
"""

import re
import ollama as ollama_client
from datetime import datetime

from utils import logger
from state import StateManager


# ---------------------------------------------------------------------------
# Think-Tag Stripping
# ---------------------------------------------------------------------------

def strip_thinking_tags(text: str) -> str:
    """
    Remove <think>...</think> reasoning blocks from qwen3 output.
    Returns only the final answer portion.
    """
    # Remove all think blocks (including nested ones)
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    return cleaned.strip()


# ---------------------------------------------------------------------------
# Prompt Construction
# ---------------------------------------------------------------------------

def build_email_prompt(candidate: dict, config: dict) -> tuple[str, str]:
    """
    Build the system prompt and user prompt for email generation.
    
    Returns (system_prompt, user_prompt).
    """
    covasant = config.get("covasant", {})
    email_config = config.get("email", {})
    classification = candidate.get("classification", "startup_partner")
    enrichment = candidate.get("enrichment", {}) or {}

    # Determine partner track details
    if classification == "si_partner":
        track_name = "Systems Integrator (SI) Partner"
        benefits = covasant.get("si_partner_benefits", "")
    else:
        track_name = "Startup Partner"
        benefits = covasant.get("startup_partner_benefits", "")

    # Company context from enrichment
    company_name = candidate.get("company_name", "the company")
    description = enrichment.get("description", "")
    context = enrichment.get("full_context", "")[:1500]
    contact_email = candidate.get("contact_email", enrichment.get("contact_email", ""))

    # CTA options
    cta_options = email_config.get("cta_options", ["Reply to start a conversation"])
    cta_text = "\n".join(f"  - {cta}" for cta in cta_options)

    system_prompt = f"""/no_think You are a professional business development writer for Covasant, an AI-native company. You write concise, personalized partnership outreach emails. 

CRITICAL RULES:
1. NEVER invent facts about the recipient company. Only reference what is provided below.
2. Reference something SPECIFIC about the recipient — what they do, who they serve, or a product they offer.
3. Keep the email concise (150-250 words in the body).
4. Be professional but warm — not salesy or pushy.
5. Include a clear, low-friction call to action.
6. Do NOT use generic filler like "I came across your company" — be specific.
7. Output ONLY the email in the exact format specified. No preamble, no explanation."""

    user_prompt = f"""Write a partnership outreach email for the following scenario:

SENDER: {email_config.get('sender_name', 'Covasant Partner Development')}
RECIPIENT COMPANY: {company_name}
RECIPIENT EMAIL: {contact_email}

ABOUT THE RECIPIENT (use these facts — do NOT invent others):
{description}

Additional public context:
{context[:1000]}

PARTNERSHIP BEING OFFERED: Covasant {track_name}
PLATFORM: {covasant.get('platform_name', 'CAMS')}
{covasant.get('platform_summary', '')}

SPECIFIC BENEFITS OF THE {track_name.upper()} PROGRAM:
{benefits}

CTA OPTIONS (pick the most appropriate one or combine):
{cta_text}

Partner contact: {covasant.get('partner_email', 'partners@covasant.com')}

FORMAT YOUR RESPONSE EXACTLY AS:
SUBJECT: [your subject line here]
---
[email body here — start with a greeting, end with a sign-off]

[Placeholder: Physical address and opt-out notice required before production use]"""

    return system_prompt, user_prompt


# ---------------------------------------------------------------------------
# Email Generation
# ---------------------------------------------------------------------------

def draft_email(candidate: dict, config: dict) -> dict:
    """
    Generate a personalized outreach email for a candidate using the local LLM.
    
    Returns:
    {
        "subject": str,
        "body": str,
        "track": str,
        "drafted_at": str,
        "model": str,
    }
    """
    llm_config = config.get("llm", {})
    model = llm_config.get("model", "qwen3:8b")
    temperature = llm_config.get("temperature", 0.7)
    max_tokens = llm_config.get("max_tokens", 1500)

    system_prompt, user_prompt = build_email_prompt(candidate, config)

    logger.info(f"Drafting email for {candidate.get('company_name', candidate.get('domain'))}...")

    try:
        response = ollama_client.chat(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            options={
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        )

        raw_output = response.message.content
        logger.debug(f"Raw LLM output length: {len(raw_output)} chars")

        # Strip <think> tags
        cleaned_output = strip_thinking_tags(raw_output)

        # Parse subject and body
        subject, body = _parse_email_output(cleaned_output)

        if not subject or not body:
            logger.warning(
                f"Failed to parse email structure for {candidate.get('domain')}. "
                "Using raw output as body."
            )
            subject = config.get("email", {}).get("subject_templates", {}).get(
                candidate.get("classification", "startup"), ""
            ).format(company_name=candidate.get("company_name", "Partner"))
            body = cleaned_output

        return {
            "subject": subject,
            "body": body,
            "track": candidate.get("classification", "unknown"),
            "drafted_at": datetime.now().isoformat(),
            "model": model,
        }

    except Exception as e:
        logger.error(f"LLM drafting failed for {candidate.get('domain')}: {e}")
        return {
            "subject": "",
            "body": "",
            "track": candidate.get("classification", "unknown"),
            "drafted_at": datetime.now().isoformat(),
            "model": model,
            "error": str(e),
        }


def _parse_email_output(text: str) -> tuple[str, str]:
    """
    Parse the LLM output to extract subject line and email body.
    
    Expected format:
    SUBJECT: ...
    ---
    [body]
    """
    subject = ""
    body = ""

    # Try to find SUBJECT: line
    subject_match = re.search(r"^SUBJECT:\s*(.+)$", text, re.MULTILINE | re.IGNORECASE)
    if subject_match:
        subject = subject_match.group(1).strip()

    # Try to split on --- separator
    if "---" in text:
        parts = text.split("---", 1)
        body = parts[1].strip() if len(parts) > 1 else ""
    elif subject_match:
        # No separator, take everything after the subject line
        after_subject = text[subject_match.end():].strip()
        body = after_subject
    else:
        # No structure found — use the whole text
        body = text.strip()

    # Clean up body
    body = body.strip()

    # Remove any leading/trailing quotes the LLM might add
    if body.startswith('"') and body.endswith('"'):
        body = body[1:-1].strip()

    return subject, body


# ---------------------------------------------------------------------------
# Drafting Pipeline
# ---------------------------------------------------------------------------

def draft_all_emails(
    state: StateManager,
    config: dict,
) -> int:
    """
    Draft emails for all classified candidates.
    Returns the count of successfully drafted emails.
    """
    candidates = state.get_classified_candidates()
    if not candidates:
        logger.info("No candidates to draft emails for")
        return 0

    logger.info(f"Drafting emails for {len(candidates)} candidates...")
    drafted_count = 0

    for candidate in candidates:
        domain = candidate["domain"]

        # Skip if no contact email was found
        contact_email = candidate.get("contact_email") or \
            (candidate.get("enrichment", {}) or {}).get("contact_email")
        
        if not contact_email:
            logger.warning(f"No contact email for {domain} — skipping draft")
            state.set_status(domain, "skipped")
            state.update_candidate(domain, {
                "skip_reason": "no_contact_email",
            })
            continue

        try:
            email_draft = draft_email(candidate, config)

            if email_draft.get("error"):
                logger.error(f"Draft error for {domain}: {email_draft['error']}")
                continue

            if not email_draft.get("body"):
                logger.warning(f"Empty email body for {domain} — skipping")
                continue

            # Update state
            state.update_candidate(domain, {
                "email_draft": email_draft,
                "contact_email": contact_email,
            })
            state.set_status(domain, "drafted")
            drafted_count += 1

            logger.info(
                f"Drafted email for {candidate.get('company_name', domain)} "
                f"({candidate.get('classification')})"
            )

        except Exception as e:
            logger.error(f"Failed to draft email for {domain}: {e}")

    logger.info(f"Drafting complete: {drafted_count}/{len(candidates)} emails drafted")
    return drafted_count
