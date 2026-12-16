"""Daily business trend markers, printable report documents, and WhatsApp dispatch service."""

from __future__ import annotations

from datetime import date, timedelta
import html
import json
import os
import re
from typing import Any, Optional
import urllib.parse
import urllib.request

from sqlalchemy.orm import Session

from ..db.models import (
    ActionRecommendation,
    Business,
    CashTransaction,
    ForecastRun,
    HealthScoreSnapshot,
    Invoice,
    NotificationLog,
    NotificationPreference,
)
from ..services.pipeline import run_forecast_and_persist


def get_or_create_preference(db: Session, biz: Business) -> NotificationPreference:
    pref = (
        db.query(NotificationPreference)
        .filter(NotificationPreference.business_id == biz.id)
        .first()
    )
    if pref is None:
        pref = NotificationPreference(
            business_id=biz.id,
            whatsapp_number="",
            daily_whatsapp_enabled=True,
            report_time_ist="20:00",
            language="en",
        )
        db.add(pref)
        db.flush()
    return pref


def compute_daily_trend_markers(db: Session, biz: Business) -> dict[str, Any]:
    """Compute day-to-night cashflow, 7-day trend comparison, and forecast/health markers."""
    fc_row = (
        db.query(ForecastRun)
        .filter(ForecastRun.business_id == biz.id)
        .order_by(ForecastRun.created_at.desc())
        .first()
    )
    if fc_row is None:
        fc_row = run_forecast_and_persist(db, biz)

    hs_row = db.query(HealthScoreSnapshot).filter(HealthScoreSnapshot.forecast_run_id == fc_row.id).first()
    top_act = (
        db.query(ActionRecommendation)
        .filter(ActionRecommendation.forecast_run_id == fc_row.id)
        .order_by(ActionRecommendation.rank.asc())
        .first()
    )
    tx_rows = (
        db.query(CashTransaction)
        .filter(CashTransaction.business_id == biz.id)
        .order_by(CashTransaction.tx_date.desc())
        .all()
    )
    overdue_rows = (
        db.query(Invoice)
        .filter(
            Invoice.business_id == biz.id,
            Invoice.direction == "receivable",
            Invoice.status.in_(["open", "partial", "overdue"]),
        )
        .all()
    )

    latest_day: Optional[date] = tx_rows[0].tx_date if tx_rows else fc_row.as_of_date
    day_inflow = 0.0
    day_outflow = 0.0
    day_tx_count = 0
    prior_7_inflow = 0.0
    prior_7_days: set[date] = set()

    if latest_day is not None:
        window_start = latest_day - timedelta(days=7)
        for tx in tx_rows:
            amt = float(tx.amount_inr)
            if tx.tx_date == latest_day:
                day_tx_count += 1
                if tx.direction == "inflow":
                    day_inflow += amt
                else:
                    day_outflow += amt
            elif window_start <= tx.tx_date < latest_day:
                prior_7_days.add(tx.tx_date)
                if tx.direction == "inflow":
                    prior_7_inflow += amt

    avg_7d_inflow = prior_7_inflow / max(1, len(prior_7_days)) if prior_7_days else day_inflow
    inflow_delta_pct = (
        round(((day_inflow - avg_7d_inflow) / avg_7d_inflow) * 100.0, 1)
        if avg_7d_inflow > 0
        else 0.0
    )
    day_net = day_inflow - day_outflow
    inflow_trend = "up" if inflow_delta_pct > 3 else ("down" if inflow_delta_pct < -3 else "flat")
    net_trend = "up" if day_net > 0 else ("down" if day_net < 0 else "flat")

    overdue_total = 0.0
    overdue_count = 0
    as_of = fc_row.as_of_date
    for inv in overdue_rows:
        rem = float(inv.amount_inr) - float(inv.paid_amount_inr)
        if rem > 0 and inv.due_date < as_of:
            overdue_count += 1
            overdue_total += rem

    return {
        "as_of_date": str(fc_row.as_of_date),
        "latest_tx_date": str(latest_day) if latest_day else str(fc_row.as_of_date),
        "day_inflow_inr": round(day_inflow, 2),
        "day_outflow_inr": round(day_outflow, 2),
        "day_net_inr": round(day_net, 2),
        "day_tx_count": day_tx_count,
        "inflow_delta_pct": inflow_delta_pct,
        "inflow_trend": inflow_trend,
        "net_trend": net_trend,
        "opening_balance_inr": round(float(fc_row.opening_balance_inr), 2),
        "lowest_balance_inr": round(float(fc_row.lowest_balance_inr), 2),
        "lowest_balance_date": str(fc_row.lowest_balance_date),
        "first_shortfall_day": fc_row.first_shortfall_day,
        "health_score": round(float(hs_row.score), 1) if hs_row else 50.0,
        "health_band_label": hs_row.band_label if hs_row else "watch",
        "overdue_count": overdue_count,
        "overdue_total_inr": round(overdue_total, 2),
        "top_action": top_act.action_title if top_act else "Review weekly cashflow and follow up on receivables",
    }


def build_whatsapp_daily_report(biz: Business, markers: dict[str, Any], lang: str = "en") -> str:
    """Build a crisp, scannable daily WhatsApp report with trend markers."""
    arrow = "▲" if markers["net_trend"] == "up" else ("▼" if markers["net_trend"] == "down" else "•")
    inflow_arrow = "▲" if markers["inflow_trend"] == "up" else ("▼" if markers["inflow_trend"] == "down" else "•")
    delta_sign = "+" if markers["inflow_delta_pct"] > 0 else ""

    if lang == "hi":
        shortfall_line = (
            f"⚠️ अलर्ट: दिन {markers['first_shortfall_day']} पर कैश शून्य से नीचे जा सकता है।"
            if markers.get("first_shortfall_day") is not None
            else "✅ अगले 56 दिनों में कैश शॉर्टफॉल का खतरा नहीं है।"
        )
        return (
            f"*FounderOS दैनिक बिज़नेस रिपोर्ट — {biz.name}*\n"
            f"📅 तारीख: {markers['latest_tx_date']}\n\n"
            f"*आज का दिन-से-रात सारांश ({markers['day_tx_count']} लेनदेन)*\n"
            f"• कुल आमदनी: ₹{markers['day_inflow_inr']:,.0f} ({inflow_arrow} {delta_sign}{markers['inflow_delta_pct']}% बनाम 7-दिन औसत)\n"
            f"• कुल खर्च: ₹{markers['day_outflow_inr']:,.0f}\n"
            f"• शुद्ध बदलाव: {arrow} ₹{markers['day_net_inr']:,.0f}\n\n"
            f"*ट्रेंड और हेल्थ मार्कर*\n"
            f"• मौजूदा कैश: ₹{markers['opening_balance_inr']:,.0f}\n"
            f"• हेल्थ स्कोर: {markers['health_score']:.0f}/100 ({markers['health_band_label']})\n"
            f"• न्यूनतम संभावित बैलेंस: ₹{markers['lowest_balance_inr']:,.0f} ({markers['lowest_balance_date']})\n"
            f"• बकाया इनवॉइस: {markers['overdue_count']} (₹{markers['overdue_total_inr']:,.0f})\n"
            f"{shortfall_line}\n\n"
            f"🎯 *अगला कदम:* {markers['top_action']}"
        )

    shortfall_line = (
        f"⚠️ Early Warning: Cash dip projected on day {markers['first_shortfall_day']}."
        if markers.get("first_shortfall_day") is not None
        else "✅ No cash shortfall projected in the next 56 days."
    )
    return (
        f"*FounderOS Daily Business Report — {biz.name}*\n"
        f"📅 Ledger Date: {markers['latest_tx_date']}\n\n"
        f"*Day-to-Night Activity ({markers['day_tx_count']} transactions)*\n"
        f"• Inflow: ₹{markers['day_inflow_inr']:,.0f} ({inflow_arrow} {delta_sign}{markers['inflow_delta_pct']}% vs 7d avg)\n"
        f"• Outflow: ₹{markers['day_outflow_inr']:,.0f}\n"
        f"• Net Movement: {arrow} ₹{markers['day_net_inr']:,.0f}\n\n"
        f"*Trend Markers & Health*\n"
        f"• Opening Cash: ₹{markers['opening_balance_inr']:,.0f}\n"
        f"• Business Health Score: {markers['health_score']:.0f}/100 ({markers['health_band_label']})\n"
        f"• Projected Lowest Balance: ₹{markers['lowest_balance_inr']:,.0f} on {markers['lowest_balance_date']}\n"
        f"• Overdue Receivables: {markers['overdue_count']} invoices (₹{markers['overdue_total_inr']:,.0f})\n"
        f"{shortfall_line}\n\n"
        f"🎯 *Top Action:* {markers['top_action']}"
    )


def build_wa_me_url(whatsapp_number: Optional[str], report_text: str) -> str:
    digits = re.sub(r"\D+", "", whatsapp_number or "")
    encoded = urllib.parse.quote(report_text)
    if digits:
        return f"https://wa.me/{digits}?text={encoded}"
    return f"https://wa.me/?text={encoded}"


def build_report_document_html(biz: Business, markers: dict[str, Any], report_text: str) -> str:
    escaped_name = html.escape(biz.name)
    escaped_body = html.escape(report_text).replace("\n", "<br/>")
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>FounderOS Daily Business Report — {escaped_name}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background:#090b0f; color:#f4f4f5; padding:32px; max-width:760px; margin:auto; }}
    .card {{ border:1px solid #27272a; border-radius:16px; padding:24px; background:#111318; }}
    .grid {{ display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; margin:20px 0; }}
    .stat {{ border:1px solid #27272a; border-radius:12px; padding:12px 16px; background:#090b0f; }}
    .label {{ font-size:11px; text-transform:uppercase; color:#a1a1aa; }}
    .val {{ font-size:20px; font-weight:700; margin-top:4px; }}
    .report {{ font-size:14px; line-height:1.6; border-top:1px solid #27272a; padding-top:16px; color:#e4e4e7; }}
  </style>
</head>
<body>
  <div class="card">
    <h1 style="margin:0 0 4px 0; font-size:20px;">FounderOS Daily Trend &amp; WhatsApp Report</h1>
    <p style="margin:0; font-size:13px; color:#a1a1aa;">{escaped_name} • Ledger Date: {html.escape(str(markers['latest_tx_date']))}</p>
    <div class="grid">
      <div class="stat"><div class="label">Day Inflow</div><div class="val">₹{markers['day_inflow_inr']:,.0f}</div></div>
      <div class="stat"><div class="label">Day Outflow</div><div class="val">₹{markers['day_outflow_inr']:,.0f}</div></div>
      <div class="stat"><div class="label">Opening Cash</div><div class="val">₹{markers['opening_balance_inr']:,.0f}</div></div>
      <div class="stat"><div class="label">Health Score</div><div class="val">{markers['health_score']:.0f}/100 ({html.escape(str(markers['health_band_label']))})</div></div>
    </div>
    <div class="report">{escaped_body}</div>
  </div>
</body>
</html>"""


def dispatch_whatsapp_report(db: Session, biz: Business, pref: NotificationPreference) -> tuple[NotificationLog, str]:
    """Generate and deliver (via WhatsApp Cloud API if configured, else ready_for_whatsapp log + deep link)."""
    markers = compute_daily_trend_markers(db, biz)
    report_text = build_whatsapp_daily_report(biz, markers, lang=pref.language)
    wa_url = build_wa_me_url(pref.whatsapp_number, report_text)

    delivery_status = "ready_for_whatsapp"
    wa_token = os.getenv("WHATSAPP_API_TOKEN", "").strip()
    wa_phone_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    target_digits = re.sub(r"\D+", "", pref.whatsapp_number or "")

    if wa_token and wa_phone_id and target_digits:
        try:
            url = f"https://graph.facebook.com/v19.0/{wa_phone_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "to": target_digits,
                "type": "text",
                "text": {"body": report_text},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {wa_token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                if 200 <= resp.status < 300:
                    delivery_status = "sent"
        except Exception:
            delivery_status = "ready_for_whatsapp"

    log = NotificationLog(
        business_id=biz.id,
        channel="whatsapp",
        title=f"Daily Business Report • {markers['latest_tx_date']}",
        summary_text=report_text,
        trend_markers=markers,
        delivery_status=delivery_status,
    )
    db.add(log)
    db.commit()
    db.refresh(log)
    return log, wa_url
