"""Two-layer grounded bilingual LLM explanation & numeric/unit-parity post-check verifier.

Enforces:
1. Only grounded numbers (plus small structural ordinals/planning counts without currency/% units)
   may appear in output; no fabricated INR amounts, percentages, or dates.
2. Exact unit parity: INR values must remain INR (no $, USD, lakhs/crores/k shorthand),
   percentages must match payload percent values, and dates must match payload dates.
3. Bilingual English & Hindi (plus Hinglish) conversational intelligence with 5-year strategy,
   multi-turn follow-up support, and clean out-of-scope refusal.
4. Supports Gemini API (GEMINI_API_KEY), OpenAI API (OPENAI_API_KEY), and an intelligent
   built-in bilingual grounded engine when no external LLM key is configured.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import os
import re
from typing import Callable, Optional
import urllib.request

from .contracts import SignalSummaryPayload

FORBIDDEN_CURRENCY_RE = re.compile(r"(\$|USD|EUR|GBP|€|£)", re.IGNORECASE)
FORBIDDEN_SHORTHAND_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:k|lakh|lakhs|lac|lacs|crore|crores|cr|million|billion|mn|bn)\b",
    re.IGNORECASE,
)
OUT_OF_SCOPE_RE = re.compile(
    r"(?:\b(?:stock\s*market|crypto|bitcoin|ethereum|nifty|sensex|mutual\s*fund|betting|casino|tax\s*evasion|poem|recipe|homework|weather|cricket|movie)\b"
    r"|बिटकॉइन|क्रिप्टो|शेयर\s*बाजार|निफ्टी|सेंसेक्स|म्यूचुअल\s*फंड|सट्टा|मौसम|क्रिकेट|फिल्म|रेसिपी)",
    re.IGNORECASE,
)

DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
PERSO_ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
HINGLISH_MARKERS_RE = re.compile(
    r"\b(kya|kaise|kaun|kitna|kitni|kitne|kab|kyu|kyon|hum|hamari|hamare|hamara|meri|mera|mere|"
    r"naam|paanch|saal|badhana|badha|badhega|karna|karo|karen|batao|bataye|bataiye|paisa|paise|"
    r"bakaya|udhar|kharcha|kamai|vyapar|dukan|madad|namaste|chahiye|hoga|hogi|aaj|abhi|samjhao)\b",
    re.IGNORECASE,
)

DEVANAGARI_DIGITS_MAP = str.maketrans("०१२३४५६७८९", "0123456789")

ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
INR_NUM_RE = re.compile(r"(-?\s*(?:₹|\bINR\b|\bRs\.?)\s*-?\d[\d,]*(?:\.\d+)?)", re.IGNORECASE)
PCT_NUM_RE = re.compile(r"(-?\d[\d,]*(?:\.\d+)?)\s*%")
DAYS_NUM_RE = re.compile(r"\b(\d[\d,]*(?:\.\d+)?)\s*(?:days?|d|दिन|दिनों)\b", re.IGNORECASE)
SCORE_NUM_RE = re.compile(r"\b(?:score|स्कोर)(?:\s+of|\s+is|:)?\s*(\d+(?:\.\d+)?)(?:\s*/\s*100)?\b", re.IGNORECASE)
ANY_NUM_RE = re.compile(r"(?<![A-Za-z0-9_-])-?\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9_-])")

# Non-monetary structural ordinals / calendar planning windows (never allowed with ₹ or % unless in payload)
PLANNING_NUMBERS = [
    0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0,
    15.0, 21.0, 30.0, 40.0, 45.0, 56.0, 60.0, 80.0, 90.0, 100.0, 180.0, 364.0, 365.0,
]

ARCHETYPE_HI = {
    "retail": "रिटेल",
    "restaurant": "रेस्टोरेंट / फूड",
    "wholesale": "होलसेल / थोक",
    "service": "सर्विस / एजेंसी",
    "manufacturing": "मैन्युफैक्चरिंग",
}

BAND_HI = {
    "critical": "गंभीर (Critical)",
    "watch": "निगरानी (Watch)",
    "stable": "स्थिर (Stable)",
    "strong": "मज़बूत (Strong)",
}


@dataclass(frozen=True)
class GroundedExplanationResult:
    text: str
    source: str  # 'llm_verified' | 'deterministic_template'
    guardrail_status: str  # 'passed' | 'fallback' | 'refused'
    violations: list[str]
    detected_language: str = "en"


def detect_response_language(question: Optional[str], preferred_lang: str = "auto") -> str:
    """Resolve user response language ('hi' or 'en') from explicit toggle or spoken/typed text."""
    pref = (preferred_lang or "auto").strip().lower()
    if pref in ("hi", "hindi", "hi-in"):
        return "hi"
    if pref in ("en", "english", "en-in", "en-us"):
        return "en"

    q = (question or "").strip()
    if not q:
        return "en"
    if DEVANAGARI_RE.search(q) or PERSO_ARABIC_RE.search(q):
        return "hi"
    if len(HINGLISH_MARKERS_RE.findall(q)) >= 2:
        return "hi"
    return "en"


def _parse_num(token: str) -> float:
    return float(token.replace(",", ""))


def _matches_any(val: float, allowed: list[float], tol: float = 1.0) -> bool:
    return any(abs(val - a) <= tol or abs(abs(val) - abs(a)) <= tol for a in allowed)


def verify_explanation_grounding(
    text: str,
    payload: SignalSummaryPayload,
) -> tuple[bool, list[str]]:
    """Verify strict numeric AND unit parity of generated text against SignalSummaryPayload."""
    violations: list[str] = []

    if not text or not text.strip():
        return False, ["empty_output"]

    normalized = text.translate(DEVANAGARI_DIGITS_MAP)

    if FORBIDDEN_CURRENCY_RE.search(normalized):
        violations.append("foreign_currency_symbol_used")

    if FORBIDDEN_SHORTHAND_RE.search(normalized):
        violations.append("ungrounded_unit_shorthand")

    allowed_inr = payload.allowed_units.get("inr", [])
    allowed_days = payload.allowed_units.get("days", [])
    allowed_pct = payload.allowed_units.get("percent", [])
    allowed_score = payload.allowed_units.get("score", [])

    # 1. Strip ISO dates first and verify every date is known
    masked = normalized
    for dt_match in ISO_DATE_RE.finditer(normalized):
        dt_str = dt_match.group(1)
        if dt_str not in payload.allowed_dates:
            violations.append(f"ungrounded_date:{dt_str}")
    masked = ISO_DATE_RE.sub(" <DATE> ", masked)

    # 2. Check INR unit parity (strict — structural planning numbers never satisfy ₹ checks)
    for m in INR_NUM_RE.finditer(masked):
        raw_token = m.group(1)
        num_match = re.search(r"-?\d[\d,]*(?:\.\d+)?", raw_token)
        if not num_match:
            continue
        val = _parse_num(num_match.group(0))
        if raw_token.lstrip().startswith("-") and val > 0:
            val = -val
        if not _matches_any(val, allowed_inr, tol=1.0):
            violations.append(f"ungrounded_inr:{m.group(0)}")

    # 3. Check Percentage unit parity (strict)
    for m in PCT_NUM_RE.finditer(masked):
        val = _parse_num(m.group(1))
        if not _matches_any(val, allowed_pct, tol=0.2):
            violations.append(f"ungrounded_percent:{m.group(0)}")

    # 4. Check Days unit parity
    for m in DAYS_NUM_RE.finditer(masked):
        val = _parse_num(m.group(1))
        if not _matches_any(val, allowed_days + [90.0], tol=1.0):
            violations.append(f"ungrounded_days:{m.group(0)}")

    # 5. Check Score unit parity
    for m in SCORE_NUM_RE.finditer(masked):
        val = _parse_num(m.group(1))
        if not _matches_any(val, allowed_score, tol=1.0):
            violations.append(f"ungrounded_score:{m.group(0)}")

    # 6. Check all remaining numbers against union of allowed payload numbers + planning horizons/ordinals
    all_allowed = list(set(allowed_inr + allowed_days + allowed_pct + allowed_score + PLANNING_NUMBERS))

    for line in masked.splitlines():
        cleaned_line = re.sub(r"^\s*[1-9][.)]\s+", "", line)
        for nm in ANY_NUM_RE.finditer(cleaned_line):
            val = _parse_num(nm.group(0))
            if not _matches_any(val, all_allowed, tol=1.0):
                violations.append(f"ungrounded_number:{nm.group(0)}")

    return len(violations) == 0, violations


def _growth_roadmap(payload: SignalSummaryPayload, lang: str) -> str:
    """Build a structured 5-year & near-term growth plan grounded in exact business telemetry."""
    net_56d_positive = payload.forecast_inflow_56d_inr >= payload.forecast_outflow_56d_inr
    arch = payload.archetype
    arch_hi = ARCHETYPE_HI.get(arch, arch)
    band_hi = BAND_HI.get(payload.health_band_label, payload.health_band_label)

    if lang == "hi":
        phase1_cash = (
            f"{payload.top_overdue_customer} से बकाया ₹{payload.top_overdue_amount_inr:,.0f} "
            f"({payload.top_overdue_days} दिन से लंबित) की वसूली तुरंत तेज़ करें"
            if payload.overdue_receivables_count > 0 and payload.top_overdue_customer
            else f"अगले 56 दिनों में संभावित न्यूनतम बैलेंस ₹{payload.lowest_balance_inr:,.0f} ({payload.lowest_balance_date}) को सुरक्षित रखने के लिए कैश बफ़र बढ़ाएं"
        )
        phase2_driver = {
            "retail": "तेज़ बिकने वाले SKU पर फोकस करें, धीमे स्टॉक में फंसा पैसा कम करें, और UPI/दैनिक कलेक्शन की रफ़्तार बढ़ाएं।",
            "service": "माइलस्टोन-आधारित एडवांस बिलिंग लागू करें, रिटेनर क्लाइंट बढ़ाएं, और इनवॉइस कलेक्शन समय को घटाएं।",
            "restaurant": "कच्चे माल की बर्बादी और फिक्स्ड वेंडर खर्च को नियंत्रित करें तथा हाई-मार्जिन मेन्यू पर ध्यान दें।",
            "wholesale": "ग्राहकों के लिए स्पष्ट उधार सीमा तय करें और समय पर भुगतान करने वालों को प्राथमिकता दें।",
            "manufacturing": "बड़े ऑर्डर पर एडवांस पेमेंट शर्त जोड़ें और वर्किंग कैपिटल साइकिल को छोटा रखें।",
        }.get(arch, "नियमित कैश मार्जिन की समीक्षा करें और सबसे कमज़ोर हेल्थ इंडिकेटर को सुधारें।")

        phase3_scale = (
            f"अभी 56 दिनों में अनुमानित आय ₹{payload.forecast_inflow_56d_inr:,.0f} खर्च ₹{payload.forecast_outflow_56d_inr:,.0f} से अधिक है — "
            f"इसी सकारात्मक कैश फ्लो के बाद साल 3 से 5 में नए ग्राहक, नई लोकेशन या अधिक मार्जिन वाले प्रोडक्ट जोड़कर विस्तार करें।"
            if net_56d_positive
            else f"अभी 56 दिनों में खर्च ₹{payload.forecast_outflow_56d_inr:,.0f} अनुमानित आय ₹{payload.forecast_inflow_56d_inr:,.0f} से अधिक है — "
            f"साल 3 से 5 में बड़े विस्तार से पहले पहले कैश मार्जिन को सकारात्मक बनाना सबसे ज़रूरी है।"
        )

        return (
            f"### {payload.business_name} ({arch_hi}) — 5 साल का ग्रोथ रोडमैप\n\n"
            f"- **मौजूदा कैश:** ₹{payload.opening_balance_inr:,.0f}\n"
            f"- **बिज़नेस हेल्थ स्कोर:** {payload.health_score:.0f}/100 ({band_hi})\n"
            f"- **56-दिन अनुमानित आय / खर्च:** ₹{payload.forecast_inflow_56d_inr:,.0f} / ₹{payload.forecast_outflow_56d_inr:,.0f}\n\n"
            f"### चरणबद्ध कार्ययोजना\n"
            f"1. **पहला चरण (अभी से 56 दिन — कैश सुरक्षा):** {phase1_cash}। "
            + (f"पहली प्राथमिकता: **{payload.top_actions[0]['action_title']}**।" if payload.top_actions else "")
            + f"\n2. **दूसरा चरण (साल 1 से 2 — मज़बूत नींव):** हेल्थ स्कोर के सबसे कमज़ोर हिस्से (**{payload.lowest_component}**) को सुधारें। {phase2_driver}\n"
            f"3. **तीसरा चरण (साल 3 से 5 — स्केल और विस्तार):** {phase3_scale}\n\n"
            f"- **नोट:** निर्णय लेने से पहले 21 दिनों के भरोसेमंद पूर्वानुमान और हर हफ्ते लेजर अपडेट की आदत बनाए रखें।"
        )

    phase1_en = (
        f"Accelerate collection of ₹{payload.top_overdue_amount_inr:,.0f} overdue from "
        f"{payload.top_overdue_customer} ({payload.top_overdue_days} days past due) to strengthen liquidity."
        if payload.overdue_receivables_count > 0 and payload.top_overdue_customer
        else f"Protect your 56-day projected lowest cash balance of ₹{payload.lowest_balance_inr:,.0f} on {payload.lowest_balance_date}."
    )
    if payload.top_actions:
        phase1_en += f" Top action right now: {payload.top_actions[0]['action_title']}."

    phase2_en = {
        "retail": "Shift working capital toward high-velocity SKUs, trim slow-moving inventory days, and align supplier credit cycles with daily UPI receipts.",
        "service": "Move clients onto milestone deposits and monthly retainers so receivable lag stops draining working capital.",
        "restaurant": "Tighten food/vendor cost discipline on top-selling items and match supplier payables to weekend peak inflows.",
        "wholesale": "Enforce customer credit limits by payment history and prioritize fast-paying repeat accounts.",
        "manufacturing": "Collect upfront order deposits and match raw-material purchases strictly to confirmed purchase orders.",
    }.get(arch, "Strengthen your weakest financial driver and protect monthly cash margin.")

    phase3_en = (
        f"With 56-day projected inflows of ₹{payload.forecast_inflow_56d_inr:,.0f} exceeding outflows of ₹{payload.forecast_outflow_56d_inr:,.0f}, "
        f"reinvest verified cash surpluses in Years 3–5 into higher-margin offerings, repeat-customer retention, and controlled capacity expansion."
        if net_56d_positive
        else f"Because 56-day projected outflows (₹{payload.forecast_outflow_56d_inr:,.0f}) currently exceed projected inflows (₹{payload.forecast_inflow_56d_inr:,.0f}), "
        f"focus Years 1–2 on unit-margin repair before funding Year 3–5 expansion."
    )

    return (
        f"### 5-Year Growth Roadmap — {payload.business_name}\n\n"
        f"- **Business Profile:** {arch} ({payload.revenue_mode})\n"
        f"- **Opening Cash:** ₹{payload.opening_balance_inr:,.0f}\n"
        f"- **Health Score:** {payload.health_score:.0f}/100 ({payload.health_band_label})\n\n"
        f"### Strategic Phases\n"
        f"1. **Immediate Cash Protection (Next 56 Days):** {phase1_en}\n"
        f"2. **Foundation & Margins (Years 1–2):** Fix your weakest Health Score area (**{payload.lowest_component}** — {payload.lowest_component_reason}) {phase2_en}\n"
        f"3. **Compounding Scale (Years 3–5):** {phase3_en}\n\n"
        f"- **Reliability Window:** Keep uploading weekly bank and invoice ledgers so early warnings stay sharp over each {payload.high_confidence_window_days}-day window."
    )


def build_deterministic_summary(
    payload: SignalSummaryPayload,
    question: Optional[str] = None,
    language: str = "auto",
    history: Optional[list[dict[str, str]]] = None,
) -> str:
    """Produce a conversational, bilingual (Hindi/English) grounded MSME answer from verified payload numbers."""
    lang = detect_response_language(question, language)
    q_raw = (question or "").strip()
    q_low = q_raw.lower()
    arch_hi = ARCHETYPE_HI.get(payload.archetype, payload.archetype)
    band_hi = BAND_HI.get(payload.health_band_label, payload.health_band_label)

    if q_raw and OUT_OF_SCOPE_RE.search(q_low):
        if lang == "hi":
            return (
                f"मैं केवल {payload.business_name} के कैश फ्लो पूर्वानुमान, बकाया इनवॉइस, बिज़नेस हेल्थ स्कोर और ग्रोथ रणनीति से जुड़े सवालों का जवाब दे सकता हूँ। "
                f"मैं शेयर बाजार, क्रिप्टो या निजी निवेश की सलाह नहीं दे सकता।"
            )
        return (
            "I can only answer questions grounded in your business's cash-flow forecast, "
            "receivables ledger, Business Health Score, and working-capital actions. "
            "I cannot provide stock market, crypto, or personal investment advice."
        )

    if not q_low:
        q_low = "summary"

    # Multi-turn follow-up resolution using conversation history (Gemini/Claude-style context)
    is_followup = len(q_low.split()) <= 5 and any(
        k in q_low
        for k in (
            "why", "how", "explain", "more", "detail", "details", "elaborate", "what else", "next",
            "क्यों", "कैसे", "समझाओ", "विस्तार", "आगे", "और बताओ",
        )
    )
    if is_followup and history:
        recent_ctx = " ".join(m.get("content", "").lower() for m in history[-3:])
        if any(k in recent_ctx for k in ("overdue", "receivable", "बकाया", "ग्राहक")):
            q_low += " overdue customer action"
        elif any(k in recent_ctx for k in ("shortfall", "lowest", "dip", "कमी", "न्यूनतम")):
            q_low += " shortfall cash action"
        elif any(k in recent_ctx for k in ("health", "score", "हेल्थ", "स्कोर")):
            q_low += " health score action"
        elif any(k in recent_ctx for k in ("roadmap", "5-year", "5 साल", "ग्रोथ")):
            q_low += " 5 year growth"

    # Multi-intent classification across English, Hindi (Devanagari), and Hinglish
    asks_growth = any(
        k in q_low
        for k in (
            "grow", "growth", "5 year", "five year", "upcoming", "scale", "expand",
            "roadmap", "strategy", "future", "next year", "profit", "increase sales",
            "ग्रो", "बढ़ा", "बढ़ना", "पांच साल", "5 साल", "पाँच साल", "आगे", "विकास", "रणनीति", "मुनाफा", "योजना", "प्लान",
            "badhna", "badhana", "paanch saal", "5 saal", "aage",
        )
    )
    asks_identity = any(
        k in q_low
        for k in (
            "company", "business name", "name of", "which business", "archetype", "what business", "who am i",
            "कंपनी", "नाम", "बिज़नेस का नाम", "व्यापार का नाम", "कौन सी कंपनी", "कौन सा बिज़नेस",
            "naam kya", "company ka naam",
        )
    )
    asks_actions = any(
        k in q_low
        for k in (
            "what should i do", "what do i have to do", "what to do", "action", "priority",
            "recommend", "next step", "today", "this week", "how do i fix", "how can i improve",
            "improve", "extension", "supplier", "obligation", "gst", "rent", "salary", "emi",
            "क्या करना", "क्या करूं", "क्या करूँ", "अगला कदम", "कदम", "सुझाव", "सलाह", "प्राथमिकता", "सुधार", "आज",
            "kya karna", "kya karu", "madad",
        )
    )
    asks_overdue = any(
        k in q_low
        for k in (
            "overdue", "over due", "customer", "client", "invoice", "collect", "receivable", "who owes", "owes", "pending payment",
            "बकाया", "उधार", "ग्राहक", "इनवॉइस", "वसूली", "पैसा किसका", "किससे लेना", "बकाया पैसा",
            "bakaya", "udhar", "grahak",
        )
    )
    asks_health = any(
        k in q_low
        for k in (
            "health", "score", "band", "rating", "grade",
            "हेल्थ", "स्कोर", "सेहत", "स्थिति", "रेटिंग",
        )
    )
    asks_shortfall = any(
        k in q_low
        for k in (
            "shortfall", "run out", "dip", "negative", "lowest", "runway", "cash position",
            "forecast", "3 weeks", "21 days", "protect cash", "balance", "cash",
            "कैश", "बैलेंस", "कमी", "खतरा", "अनुमान", "तीन हफ्ते", "हफ्ते", "न्यूनतम", "कब कम", "पैसा",
            "paisa", "paise",
        )
    )
    asks_flows = any(
        k in q_low
        for k in (
            "inflow", "outflow", "expense", "burn", "revenue", "sales", "haircut", "spend", "income",
            "आमदनी", "खर्च", "कमाई", "बिक्री", "आय", "व्यय",
            "kharcha", "kamai",
        )
    )
    asks_greeting = (
        q_low in ("hi", "hello", "hey", "namaste", "good morning", "good evening", "help", "नमस्ते", "नमस्कार", "हेलो", "हाय", "मदद")
        or any(k in q_low for k in ("what can you", "who are you", "तुम कौन", "क्या कर सकते", "कैसे मदद"))
    )

    if asks_greeting:
        if lang == "hi":
            return (
                f"### नमस्ते! {payload.business_name} ({arch_hi}) बिज़नेस को-पायलट\n\n"
                f"- **मौजूदा कैश:** ₹{payload.opening_balance_inr:,.0f}\n"
                f"- **बिज़नेस हेल्थ स्कोर:** {payload.health_score:.0f}/100 ({band_hi})\n\n"
                f"### आप मुझसे क्या पूछ सकते हैं\n"
                f"1. **आज की प्राथमिकता:** मुझे आज कैश बचाने के लिए क्या करना चाहिए?\n"
                f"2. **कैश पूर्वानुमान:** क्या अगले 21 दिनों में कैश की कमी होगी?\n"
                f"3. **5-साल ग्रोथ प्लान:** {payload.business_name} को अगले 5 साल में कैसे बढ़ाएं?"
            )
        return (
            f"### Hello! {payload.business_name} ({payload.archetype}) Business Copilot\n\n"
            f"- **Opening Cash:** ₹{payload.opening_balance_inr:,.0f}\n"
            f"- **Health Score:** {payload.health_score:.0f}/100 ({payload.health_band_label})\n\n"
            f"### How I Can Help Right Now\n"
            f"1. **Daily Action Plan:** Ask what you should prioritize today to protect cash.\n"
            f"2. **56-Day Cash Radar:** Check shortfall dates and projected inflows/outflows.\n"
            f"3. **5-Year Growth Strategy:** Get a phased roadmap tailored to your ledger."
        )

    # Pure growth or combined growth + identity -> deliver the dedicated structured roadmap directly!
    if asks_growth and not (asks_overdue or asks_shortfall or asks_flows or asks_health):
        return _growth_roadmap(payload, lang)

    parts: list[str] = []

    if asks_identity:
        if lang == "hi":
            parts.append(
                f"आपकी कंपनी का नाम {payload.business_name} है, जो एक {arch_hi} बिज़नेस ({payload.revenue_mode}) है। "
                f"अभी {payload.data_coverage_days} दिनों के लेजर डेटा के आधार पर शुरुआती कैश ₹{payload.opening_balance_inr:,.0f} है।"
            )
        else:
            parts.append(
                f"You are viewing {payload.business_name}, a {payload.archetype} business ({payload.revenue_mode}) "
                f"with {payload.data_coverage_days} days of ledger history and ₹{payload.opening_balance_inr:,.0f} in opening cash."
            )

    if asks_growth:
        parts.append(_growth_roadmap(payload, lang))

    if asks_overdue:
        if payload.overdue_receivables_count > 0 and payload.top_overdue_customer:
            if lang == "hi":
                parts.append(
                    f"आपके कुल {payload.overdue_receivables_count} इनवॉइस में ₹{payload.overdue_receivables_total_inr:,.0f} बकाया हैं। "
                    f"सबसे पहली प्राथमिकता {payload.top_overdue_customer} हैं, जिन पर ₹{payload.top_overdue_amount_inr:,.0f} ({payload.top_overdue_days} दिन से लंबित) बाकी हैं।"
                )
            else:
                parts.append(
                    f"You have {payload.overdue_receivables_count} overdue receivables totaling ₹{payload.overdue_receivables_total_inr:,.0f}. "
                    f"Priority follow-up: {payload.top_overdue_customer} owes ₹{payload.top_overdue_amount_inr:,.0f} "
                    f"({payload.top_overdue_days} days overdue)."
                )
        else:
            if lang == "hi":
                parts.append(
                    f"{payload.business_name} पर अभी कोई ग्राहक इनवॉइस ओवरड्यू नहीं है। "
                    f"अगले 56 दिनों में अनुमानित आय ({payload.haircut_pct:.1f}% हेयरकट के बाद) ₹{payload.forecast_inflow_56d_inr:,.0f} है।"
                )
            else:
                parts.append(
                    f"No overdue customer invoices are currently recorded for {payload.business_name}. "
                    f"Your 56-day projected inflow is ₹{payload.forecast_inflow_56d_inr:,.0f} (after a {payload.haircut_pct:.1f}% haircut)."
                )

    if asks_health:
        if lang == "hi":
            parts.append(
                f"आपका बिज़नेस हेल्थ स्कोर {payload.health_score:.0f}/100 ({band_hi}) है। "
                f"सबसे कमज़ोर हिस्सा {payload.lowest_component} है।"
            )
        else:
            parts.append(
                f"Your Business Health Score is {payload.health_score:.0f} out of 100 (band {payload.health_band}, {payload.health_band_label}). "
                f"{payload.lowest_component_reason}"
            )

    if asks_shortfall:
        if payload.first_shortfall_day is not None:
            if lang == "hi":
                parts.append(
                    f"सावधानी: दिन {payload.first_shortfall_day} ({payload.first_shortfall_date}) पर कैश शून्य से नीचे जाने का अनुमान है, "
                    f"और सबसे कम बैलेंस {payload.lowest_balance_date} को ₹{payload.lowest_balance_inr:,.0f} रह सकता है (अगले {payload.high_confidence_window_days} दिनों तक अधिक सटीक)।"
                )
            else:
                parts.append(
                    f"Early warning: cash is projected to dip below zero on day {payload.first_shortfall_day} ({payload.first_shortfall_date}), "
                    f"reaching a low of ₹{payload.lowest_balance_inr:,.0f} on {payload.lowest_balance_date} "
                    f"(most reliable over the next {payload.high_confidence_window_days} days)."
                )
        else:
            if lang == "hi":
                parts.append(
                    f"अगले 56 दिनों में कैश खत्म होने का खतरा नहीं दिख रहा है; सबसे कम अनुमानित बैलेंस {payload.lowest_balance_date} को ₹{payload.lowest_balance_inr:,.0f} है "
                    f"(अगले {payload.high_confidence_window_days} दिनों का अनुमान सबसे भरोसेमंद है)।"
                )
            else:
                parts.append(
                    f"No shortfall is projected over the next 56 days; projected lowest balance is ₹{payload.lowest_balance_inr:,.0f} "
                    f"on {payload.lowest_balance_date} (most reliable over the next {payload.high_confidence_window_days} days)."
                )

    if asks_flows:
        if lang == "hi":
            parts.append(
                f"अगले 56 दिनों में अनुमानित आय ₹{payload.forecast_inflow_56d_inr:,.0f} ({payload.haircut_pct:.1f}% सुरक्षा कटौती के बाद) "
                f"और अनुमानित खर्च ₹{payload.forecast_outflow_56d_inr:,.0f} है।"
            )
        else:
            parts.append(
                f"Over the next 56 days, projected inflows are ₹{payload.forecast_inflow_56d_inr:,.0f} (with a {payload.haircut_pct:.1f}% haircut) "
                f"against projected outflows of ₹{payload.forecast_outflow_56d_inr:,.0f}."
            )

    if asks_actions and not asks_growth:
        if payload.top_actions:
            if lang == "hi":
                a1 = payload.top_actions[0]
                impact_txt = f" (प्रभाव ₹{a1['impact_inr']:,.0f})" if a1.get("impact_inr", 0) > 0 else ""
                parts.append(
                    f"आज की सबसे बड़ी प्राथमिकता{impact_txt}: {a1['action_title']}। "
                    f"अपना कैश स्कोर ({payload.health_score:.0f}/100) और लिक्विडिटी बेहतर करने के लिए इसे पहले पूरा करें।"
                )
            else:
                action_lines = []
                for a in payload.top_actions[:2]:
                    impact_txt = f" (impact ₹{a['impact_inr']:,.0f})" if a.get("impact_inr", 0) > 0 else ""
                    action_lines.append(f"{a['rank']}. {a['action_title']}{impact_txt}: {a['why_summary']}")
                parts.append("Here is what you should do next: " + " ".join(action_lines))

    if parts:
        if lang == "hi":
            snapshot = (
                f"### {payload.business_name} ({arch_hi}) — मुख्य विश्लेषण\n\n"
                f"- **मौजूदा कैश:** ₹{payload.opening_balance_inr:,.0f}\n"
                f"- **बिज़नेस हेल्थ स्कोर:** {payload.health_score:.0f}/100 ({band_hi})\n"
                f"- **56-दिन अनुमानित आय / खर्च:** ₹{payload.forecast_inflow_56d_inr:,.0f} / ₹{payload.forecast_outflow_56d_inr:,.0f}\n\n"
                f"### आपके सवाल का उत्तर\n"
                + "\n".join(f"- {p}" for p in parts)
            )
            if payload.top_actions:
                act_lines = "\n".join(
                    f"{a['rank']}. **{a['action_title']}** — {a['why_summary']}"
                    for a in payload.top_actions[:2]
                )
                snapshot += f"\n\n### अगले कदम\n{act_lines}"
            return snapshot

        snapshot = (
            f"### {payload.business_name} — Grounded Analysis\n\n"
            f"- **Opening Cash:** ₹{payload.opening_balance_inr:,.0f}\n"
            f"- **Health Score:** {payload.health_score:.0f}/100 ({payload.health_band_label})\n"
            f"- **56-Day Forecast (Inflow / Outflow):** ₹{payload.forecast_inflow_56d_inr:,.0f} / ₹{payload.forecast_outflow_56d_inr:,.0f}\n\n"
            f"### Direct Answer\n"
            + "\n".join(f"- {p}" for p in parts)
        )
        if payload.top_actions and not asks_actions:
            act_lines = "\n".join(
                f"{a['rank']}. **{a['action_title']}** — {a['why_summary']}"
                for a in payload.top_actions[:2]
            )
            snapshot += f"\n\n### Recommended Next Steps\n{act_lines}"
        return snapshot

    # Smart conversational response when user asks an open/unclassified business question or follow-up
    _ = history  # kept for LLM & future intent disambiguation
    if lang == "hi":
        top_act = payload.top_actions[0]["action_title"] if payload.top_actions else "साप्ताहिक लेजर अपडेट रखें"
        return (
            f"### {payload.business_name} ({arch_hi}) — ताज़ा स्थिति ({payload.as_of_date})\n\n"
            f"- **मौजूदा कैश:** ₹{payload.opening_balance_inr:,.0f}\n"
            f"- **बिज़नेस हेल्थ स्कोर:** {payload.health_score:.0f}/100 ({band_hi})\n"
            f"- **56-दिन अनुमानित आय बनाम खर्च:** ₹{payload.forecast_inflow_56d_inr:,.0f} बनाम ₹{payload.forecast_outflow_56d_inr:,.0f}\n"
            f"- **न्यूनतम संभावित बैलेंस:** {payload.lowest_balance_date} को ₹{payload.lowest_balance_inr:,.0f}\n\n"
            f"### अगला प्रमुख कदम\n"
            f"1. **{top_act}**\n"
            f"2. आप कंपनी की **5 साल की ग्रोथ**, **बकाया ग्राहकों**, या **कैश पूर्वानुमान** के बारे में आगे पूछ सकते हैं।"
        )

    shortfall_line = (
        f"**Early Warning:** Cash is projected to dip below zero on day {payload.first_shortfall_day} ({payload.first_shortfall_date}), "
        f"reaching a low of ₹{payload.lowest_balance_inr:,.0f} on {payload.lowest_balance_date}."
        if payload.first_shortfall_day is not None
        else f"**Cash Runway:** No shortfall is projected over the next 56 days; projected lowest balance is ₹{payload.lowest_balance_inr:,.0f} on {payload.lowest_balance_date}."
    )
    top_act_line = ""
    if payload.top_actions:
        a1 = payload.top_actions[0]
        top_act_line = f"\n\n### Top Priority Action\n1. **{a1['action_title']}** — {a1['why_summary']}"

    return (
        f"### {payload.business_name} — Financial Snapshot ({payload.as_of_date})\n\n"
        f"- **Opening Cash:** ₹{payload.opening_balance_inr:,.0f}\n"
        f"- **Business Health Score:** {payload.health_score:.0f}/100 ({payload.health_band_label})\n"
        f"- {shortfall_line}\n"
        f"- **Reliability:** Most reliable over the next {payload.high_confidence_window_days} days."
        f"{top_act_line}"
    )


def explain_action_or_summary(
    payload: SignalSummaryPayload,
    question: Optional[str] = None,
    llm_callable: Optional[Callable[[str, str], str]] = None,
    language: str = "auto",
    history: Optional[list[dict[str, str]]] = None,
) -> GroundedExplanationResult:
    """Call Gemini/OpenAI if configured, enforce numeric+unit parity, else run bilingual grounded strategist."""
    lang = detect_response_language(question, language)

    if question and OUT_OF_SCOPE_RE.search(question):
        return GroundedExplanationResult(
            text=build_deterministic_summary(payload, question, language=lang, history=history),
            source="deterministic_template",
            guardrail_status="refused",
            violations=["out_of_scope_query"],
            detected_language=lang,
        )

    caller = llm_callable or _default_llm_caller()
    if caller is None:
        return GroundedExplanationResult(
            text=build_deterministic_summary(payload, question, language=lang, history=history),
            source="deterministic_template",
            guardrail_status="passed",
            violations=[],
            detected_language=lang,
        )

    lang_instruction = (
        "Respond in natural, clear Hindi (Devanagari script, warm business advisor tone). Keep INR amounts as ₹ with exact digits (e.g., ₹79,752)."
        if lang == "hi"
        else "Respond in clear, natural conversational English tailored to an Indian MSME owner."
    )

    system_prompt = (
        "You are FounderOS Business Copilot, an empathetic and sharp AI advisor for Indian MSMEs. "
        f"{lang_instruction} "
        "STRICT RULES: "
        "1. Answer the user's ACTUAL question directly using clean Markdown structure (`###` section headings, bullet points, bold key figures, and numbered action steps) — never repeat a generic summary unless asked for an overview. "
        "2. For any financial figure you state, use ONLY exact numbers and dates present in the JSON payload. "
        "3. Preserve exact units: INR amounts MUST use ₹ (never $, USD, lakhs, crores, or k shorthand). "
        "4. Never invent revenue targets or fake INR projections; ground growth advice in the business's archetype, Health Score weakest component, overdue collections, and net 56-day flow. "
        "5. Label cash forecasts as early warnings (most reliable for 21 days), never guarantees. "
        "6. Refuse stock/crypto/investment/unrelated queries."
    )
    user_prompt = json.dumps(
        {
            "response_language": lang,
            "question": question or "Summarize the business cash position and top priority action.",
            "recent_conversation": (history or [])[-6:],
            "payload": asdict(payload),
        },
        ensure_ascii=False,
    )

    try:
        candidate = caller(system_prompt, user_prompt)
    except Exception:
        return GroundedExplanationResult(
            text=build_deterministic_summary(payload, question, language=lang, history=history),
            source="deterministic_template",
            guardrail_status="fallback",
            violations=["llm_call_failed"],
            detected_language=lang,
        )

    ok, violations = verify_explanation_grounding(candidate, payload)
    if ok:
        return GroundedExplanationResult(
            text=candidate.strip(),
            source="llm_verified",
            guardrail_status="passed",
            violations=[],
            detected_language=lang,
        )

    return GroundedExplanationResult(
        text=build_deterministic_summary(payload, question, language=lang, history=history),
        source="deterministic_template",
        guardrail_status="fallback",
        violations=violations,
        detected_language=lang,
    )


def _default_llm_caller() -> Optional[Callable[[str, str], str]]:
    """Return Gemini or OpenAI caller when an API key is configured; else None."""
    gemini_key = (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()
    if gemini_key:
        def _call_gemini(system_prompt: str, user_prompt: str) -> str:
            model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={gemini_key}"
            body = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": 0.25, "maxOutputTokens": 600},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            candidates = data.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            return ""

        return _call_gemini

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    if openai_key:
        def _call_openai(system_prompt: str, user_prompt: str) -> str:
            from openai import OpenAI  # type: ignore

            client = OpenAI(api_key=openai_key)
            model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
                max_tokens=500,
            )
            return resp.choices[0].message.content or ""

        return _call_openai

    return None
