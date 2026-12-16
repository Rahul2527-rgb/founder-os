"""Grounded bilingual business Q&A chat & two-way neural voice endpoint."""

from __future__ import annotations

import asyncio
import base64
from datetime import date, datetime, timezone
import io
import os
import re
import tempfile
import threading
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from ml_engine import build_signal_summary, detect_response_language, explain_action_or_summary
from ml_engine.contracts import (
    ActionCandidate,
    ForecastDayPoint,
    ForecastResult,
    HealthScoreResult,
    InvoiceRecord,
)
from ml_engine.receivables import project_open_receivables

from ...config import get_settings
from ...core.redis_client import get_cache
from ...core.security import get_current_user, get_owned_business
from ...db.models import (
    ActionRecommendation,
    Business,
    ChatMessage,
    ChatSession,
    ForecastRun,
    HealthScoreSnapshot,
    Invoice,
    User,
)
from ...db.session import get_db
from ...schemas.api import (
    ChatHistoryItem,
    ChatHistoryResponse,
    ChatRequest,
    ChatResponse,
    ChatSessionItem,
    ChatSessionListResponse,
    SpeakRequest,
)
from ...services.pipeline import run_forecast_and_persist

router = APIRouter(prefix="/businesses/{business_id}", tags=["chat"])

_WHISPER_MODEL = None
_WHISPER_LOCK = threading.Lock()

VOICE_MAP = {
    ("hi", "female"): "hi-IN-SwaraNeural",
    ("hi", "male"): "hi-IN-MadhurNeural",
    ("en", "female"): "en-IN-NeerjaNeural",
    ("en", "male"): "en-IN-PrabhatNeural",
}


def _get_whisper_model():
    global _WHISPER_MODEL
    if _WHISPER_MODEL is not None:
        return _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is not None:
            return _WHISPER_MODEL
        try:
            from faster_whisper import WhisperModel  # type: ignore

            model_size = get_settings().whisper_model_size or "small"
            threads = min(4, os.cpu_count() or 4)
            try:
                _WHISPER_MODEL = WhisperModel(
                    model_size,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=threads,
                    local_files_only=True,
                )
            except Exception:
                _WHISPER_MODEL = WhisperModel(
                    model_size, device="cpu", compute_type="int8", cpu_threads=threads
                )
            return _WHISPER_MODEL
        except Exception:
            return None


def _warm_whisper() -> None:
    """Load Whisper model and run a tiny warm pass so the first user voice note is fast."""
    model = _get_whisper_model()
    if model is None:
        return
    try:
        import numpy as np

        silence = np.zeros(16000, dtype=np.float32)
        segs, _ = model.transcribe(silence, beam_size=1, vad_filter=False, language="hi")
        list(segs)
    except Exception:
        pass


def _clean_text_for_tts(text: str, lang: str) -> str:
    cleaned = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
    cleaned = cleaned.replace("|", ". ").replace("*", " ").replace("#", " ").replace("—", ", ")
    if lang == "hi":
        cleaned = re.sub(r"₹\s*(\d[\d,]*(?:\.\d+)?)", r"\1 रुपये", cleaned)
        cleaned = re.sub(r"(\d+(?:\.\d+)?)\s*/\s*100", r"100 में से \1", cleaned)
        cleaned = re.sub(r"\n+", "। ", cleaned)
    else:
        cleaned = re.sub(r"₹\s*(\d[\d,]*(?:\.\d+)?)", r"\1 rupees", cleaned)
        cleaned = re.sub(r"(\d+(?:\.\d+)?)\s*/\s*100", r"\1 out of 100", cleaned)
        cleaned = re.sub(r"\n+", ". ", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


async def _synthesize_voice_bytes(text: str, lang: str = "en", voice_gender: str = "female") -> Optional[bytes]:
    """Generate natural neural MP3 voice bytes using edge-tts for Hindi/English."""
    if not text or not text.strip():
        return None
    try:
        import edge_tts  # type: ignore

        voice = VOICE_MAP.get((lang if lang in ("hi", "en") else "en", voice_gender), "en-IN-NeerjaNeural")
        spoken = _clean_text_for_tts(text, lang)
        comm = edge_tts.Communicate(spoken, voice=voice, rate="+2%")
        chunks: list[bytes] = []
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                chunks.append(chunk["data"])
        audio_bytes = b"".join(chunks)
        return audio_bytes if audio_bytes else None
    except Exception:
        return None


def _build_payload_from_persisted(db: Session, biz: Business):
    """Load the exact same ForecastRun, HealthScoreSnapshot, and Actions shown on /dashboard."""
    fc_row = (
        db.query(ForecastRun)
        .filter(ForecastRun.business_id == biz.id)
        .order_by(ForecastRun.created_at.desc())
        .first()
    )
    if fc_row is None:
        fc_row = run_forecast_and_persist(db, biz)

    hs_row = db.query(HealthScoreSnapshot).filter(HealthScoreSnapshot.forecast_run_id == fc_row.id).first()
    act_rows = (
        db.query(ActionRecommendation)
        .filter(ActionRecommendation.forecast_run_id == fc_row.id)
        .order_by(ActionRecommendation.rank.asc())
        .all()
    )
    inv_rows = db.query(Invoice).filter(Invoice.business_id == biz.id).all()

    invoices = [
        InvoiceRecord(
            invoice_number=inv.invoice_number,
            direction=inv.direction,
            counterparty_name=inv.counterparty_name,
            issue_date=inv.issue_date,
            due_date=inv.due_date,
            amount_inr=float(inv.amount_inr),
            paid_amount_inr=float(inv.paid_amount_inr),
            paid_date=inv.paid_date,
            status=inv.status,
        )
        for inv in inv_rows
    ]
    _, overdue_list = project_open_receivables(invoices, fc_row.as_of_date, fc_row.horizon_days)

    series = [
        ForecastDayPoint(
            day=date.fromisoformat(d["date"]),
            day_index=int(d["day_index"]),
            p10_balance_inr=float(d["p10_balance_inr"]),
            base_balance_inr=float(d["base_balance_inr"]),
            p90_balance_inr=float(d["p90_balance_inr"]),
            forecast_inflow_inr=float(d["forecast_inflow_inr"]),
            forecast_outflow_inr=float(d["forecast_outflow_inr"]),
            receivable_inflow_inr=float(d.get("receivable_inflow_inr", 0.0)),
            payable_outflow_inr=float(d.get("payable_outflow_inr", 0.0)),
        )
        for d in fc_row.daily_series
    ]
    total_in = sum(p.forecast_inflow_inr for p in series)
    total_out = sum(p.forecast_outflow_inr for p in series)

    fc = ForecastResult(
        as_of_date=fc_row.as_of_date,
        horizon_days=fc_row.horizon_days,
        model_tier=fc_row.model_tier,
        haircut_applied=float(fc_row.haircut_applied),
        opening_balance_inr=float(fc_row.opening_balance_inr),
        data_coverage_days=fc_row.data_coverage_days,
        confidence_tier=fc_row.confidence_tier,
        high_confidence_window_days=21,
        first_shortfall_day=fc_row.first_shortfall_day,
        first_shortfall_date=fc_row.first_shortfall_date,
        lowest_balance_inr=float(fc_row.lowest_balance_inr),
        lowest_balance_date=fc_row.lowest_balance_date,
        snaive_risk_flag=fc_row.snaive_risk_flag,
        total_forecast_inflow_inr=round(total_in, 2),
        total_forecast_outflow_inr=round(total_out, 2),
        daily_sigma_inr=0.0,
        daily_series=series,
    )

    raw_metrics = dict(hs_row.raw_metrics or {})
    reason = str(raw_metrics.pop("lowest_component_reason", ""))
    hs = HealthScoreResult(
        as_of_date=hs_row.as_of_date,
        score=float(hs_row.score),
        band=hs_row.band,
        band_label=hs_row.band_label,
        lowest_component=hs_row.lowest_component,
        lowest_component_reason=reason,
        components=dict(hs_row.components or {}),
        raw_metrics=raw_metrics,
        data_coverage_days=hs_row.data_coverage_days,
        is_partial=hs_row.is_partial,
    )

    actions = [
        ActionCandidate(
            rank=a.rank,
            urgency=a.urgency,
            category=a.category,
            impact_inr=float(a.impact_inr),
            target_date=a.target_date,
            action_title=a.action_title,
            why_summary=a.why_summary,
            structured_payload=dict(a.structured_payload or {}),
            deterministic_explanation=a.grounded_explanation,
        )
        for a in act_rows
    ]

    return build_signal_summary(biz.name, biz.archetype, biz.revenue_mode, fc, hs, actions, overdue_list)


def _derive_session_meta(question: str) -> tuple[str, str]:
    """Generate a concise Gemini-style session title and planning purpose tag."""
    q = re.sub(r"\s+", " ", (question or "").strip())
    q_low = q.lower()
    if any(k in q_low for k in ("grow", "5 year", "five year", "roadmap", "scale", "ग्रो", "पांच साल", "5 साल", "विकास")):
        purpose = "Growth & Planning"
    elif any(k in q_low for k in ("overdue", "customer", "invoice", "receivable", "बकाया", "ग्राहक", "इनवॉइस")):
        purpose = "Receivables"
    elif any(k in q_low for k in ("shortfall", "cash", "runway", "balance", "forecast", "कैश", "बैलेंस", "अनुमान")):
        purpose = "Cash Forecast"
    elif any(k in q_low for k in ("health", "score", "action", "do", "priority", "हेल्थ", "स्कोर", "सुझाव")):
        purpose = "Health & Actions"
    else:
        purpose = "Business Overview"

    if not q:
        return "Business Copilot Session", purpose
    title = q[:56].rstrip(" .,?!") + ("…" if len(q) > 56 else "")
    return title, purpose


def _recent_history(db: Session, biz_id, session_id: Optional[UUID] = None) -> list[dict[str, str]]:
    query = db.query(ChatMessage).filter(ChatMessage.business_id == biz_id)
    if session_id is not None:
        query = query.filter(ChatMessage.session_id == session_id)
    rows = query.order_by(ChatMessage.created_at.desc()).limit(6).all()
    return [{"role": r.role, "content": r.content} for r in reversed(rows)]


async def _execute_chat_turn(
    req: ChatRequest,
    biz: Business,
    current_user: User,
    db: Session,
    transcript_override: Optional[str] = None,
) -> ChatResponse:
    if not get_cache().check_rate_limit(f"fos:rl:chat:{current_user.id}", limit=30, window_seconds=60):
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Chat rate limit exceeded")

    session_obj: Optional[ChatSession] = None
    if req.session_id is not None:
        session_obj = (
            db.query(ChatSession)
            .filter(ChatSession.id == req.session_id, ChatSession.business_id == biz.id)
            .first()
        )
    if session_obj is None:
        title, purpose = _derive_session_meta(req.message)
        session_obj = ChatSession(business_id=biz.id, title=title, purpose=purpose)
        db.add(session_obj)
        db.flush()
    else:
        session_obj.updated_at = datetime.now(timezone.utc)

    payload = _build_payload_from_persisted(db, biz)
    history = _recent_history(db, biz.id, session_id=session_obj.id)
    result = explain_action_or_summary(
        payload,
        question=req.message,
        language=req.language,
        history=history,
    )

    citations = [
        f"opening_balance_inr: ₹{payload.opening_balance_inr:,.0f}",
        f"health_score: {payload.health_score:.0f}/100 ({payload.health_band})",
        f"lowest_balance_inr: ₹{payload.lowest_balance_inr:,.0f} on {payload.lowest_balance_date}",
    ]
    if payload.overdue_receivables_count > 0:
        citations.append(
            f"overdue_receivables: {payload.overdue_receivables_count} invoices (₹{payload.overdue_receivables_total_inr:,.0f})"
        )

    db.add(
        ChatMessage(
            business_id=biz.id,
            session_id=session_obj.id,
            role="user",
            content=req.message,
            cited_metrics=[],
            guardrail_status="passed",
        )
    )
    db.add(
        ChatMessage(
            business_id=biz.id,
            session_id=session_obj.id,
            role="assistant",
            content=result.text,
            cited_metrics=citations,
            guardrail_status=result.guardrail_status,
        )
    )
    db.commit()

    audio_b64: Optional[str] = None
    audio_mime: Optional[str] = None
    if req.include_audio:
        mp3_bytes = await _synthesize_voice_bytes(result.text, result.detected_language, req.voice_gender)
        if mp3_bytes:
            audio_b64 = base64.b64encode(mp3_bytes).decode("ascii")
            audio_mime = "audio/mpeg"

    return ChatResponse(
        answer=result.text,
        transcript=transcript_override if transcript_override is not None else req.message,
        citations=citations,
        guardrail_status=result.guardrail_status,  # type: ignore[arg-type]
        source=result.source,
        detected_language=result.detected_language,
        audio_base64=audio_b64,
        audio_mime=audio_mime,
        session_id=session_obj.id,
        session_title=session_obj.title,
        session_purpose=session_obj.purpose,
    )


@router.get("/chat/sessions", response_model=ChatSessionListResponse)
def list_business_chat_sessions(
    q: Optional[str] = Query(default=None, max_length=120),
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatSessionListResponse:
    """List saved chat sessions with optional keyword search across title, purpose, and messages."""
    _ = current_user
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.business_id == biz.id)
        .order_by(ChatSession.updated_at.desc())
        .all()
    )
    needle = (q or "").strip().lower()
    items: list[ChatSessionItem] = []
    for s in sessions:
        msgs = (
            db.query(ChatMessage)
            .filter(ChatMessage.business_id == biz.id, ChatMessage.session_id == s.id)
            .order_by(ChatMessage.created_at.asc())
            .all()
        )
        if needle:
            matched = (
                needle in s.title.lower()
                or needle in s.purpose.lower()
                or any(needle in m.content.lower() for m in msgs)
            )
            if not matched:
                continue
        preview = ""
        if msgs:
            raw_prev = re.sub(r"[#*_`]+", "", msgs[-1].content).replace("\n", " ").strip()
            preview = raw_prev[:110] + ("…" if len(raw_prev) > 110 else "")
        items.append(
            ChatSessionItem(
                id=s.id,
                title=s.title,
                purpose=s.purpose,
                message_count=len(msgs),
                preview=preview,
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
        )
    return ChatSessionListResponse(business_id=biz.id, total_count=len(items), sessions=items)


@router.delete("/chat/sessions/{session_id}")
def delete_business_chat_session(
    session_id: UUID,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Delete a specific saved chat session and its messages."""
    _ = current_user
    s = (
        db.query(ChatSession)
        .filter(ChatSession.id == session_id, ChatSession.business_id == biz.id)
        .first()
    )
    if s is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found")
    db.query(ChatMessage).filter(ChatMessage.session_id == s.id).delete(synchronize_session=False)
    db.delete(s)
    db.commit()
    return {"status": "deleted", "session_id": str(session_id)}


@router.get("/chat/history", response_model=ChatHistoryResponse)
def get_business_chat_history(
    session_id: Optional[UUID] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatHistoryResponse:
    """Return persisted chronological chat history for a business or specific session."""
    _ = current_user
    query = db.query(ChatMessage).filter(ChatMessage.business_id == biz.id)
    if session_id is not None:
        query = query.filter(ChatMessage.session_id == session_id)
    total_count = query.count()
    rows = query.order_by(ChatMessage.created_at.desc()).limit(limit).all()
    items = [
        ChatHistoryItem(
            id=r.id,
            session_id=r.session_id,
            role="assistant" if r.role == "assistant" else "user",
            content=r.content,
            citations=list(r.cited_metrics or []),
            guardrail_status=(
                r.guardrail_status
                if r.guardrail_status in ("passed", "fallback", "refused")
                else "passed"
            ),  # type: ignore[arg-type]
            detected_language=detect_response_language(r.content, "auto"),
            created_at=r.created_at,
        )
        for r in reversed(rows)
    ]
    return ChatHistoryResponse(
        business_id=biz.id,
        session_id=session_id,
        total_count=total_count,
        messages=items,
    )


@router.delete("/chat/history")
def clear_business_chat_history(
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Clear all saved chat sessions and messages for the active business."""
    _ = current_user
    deleted = (
        db.query(ChatMessage)
        .filter(ChatMessage.business_id == biz.id)
        .delete(synchronize_session=False)
    )
    db.query(ChatSession).filter(ChatSession.business_id == biz.id).delete(synchronize_session=False)
    db.commit()
    return {"status": "cleared", "deleted_count": int(deleted)}


@router.post("/chat", response_model=ChatResponse)
async def ask_business_chat(
    req: ChatRequest,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatResponse:
    return await _execute_chat_turn(req=req, biz=biz, current_user=current_user, db=db)


@router.post("/chat/speak")
async def speak_business_chat(
    req: SpeakRequest,
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
) -> Response:
    """Synthesize neural Hindi or English voice MP3 on demand for any copilot reply."""
    _ = biz, current_user
    lang = detect_response_language(req.text, req.language)
    mp3_bytes = await _synthesize_voice_bytes(req.text, lang=lang, voice_gender=req.voice_gender)
    if not mp3_bytes:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Neural TTS voice service is temporarily unavailable.",
        )
    return Response(content=mp3_bytes, media_type="audio/mpeg")


def _transcribe_audio_bytes(audio_bytes: bytes, filename: str, language: str = "auto") -> Optional[str]:
    """Transcribe voice note cleanly in Hindi/English/Hinglish via OpenAI Whisper or faster-whisper."""
    if not audio_bytes:
        return None

    lang_hint = language.strip().lower() if language else "auto"

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if api_key:
        try:
            from openai import OpenAI  # type: ignore

            client = OpenAI(api_key=api_key)
            buf = io.BytesIO(audio_bytes)
            buf.name = filename or "voice_note.webm"
            kwargs: dict[str, object] = {
                "model": "whisper-1",
                "file": buf,
                "prompt": "FounderOS Indian MSME business voice note in Hindi or English.",
            }
            if lang_hint in ("hi", "en"):
                kwargs["language"] = lang_hint
            res = client.audio.transcriptions.create(**kwargs)  # type: ignore[arg-type]
            text = getattr(res, "text", None)
            if isinstance(text, str) and text.strip():
                return text.strip()
        except Exception:
            pass

    model = _get_whisper_model()
    if model is not None:
        suffix = os.path.splitext(filename or "voice_note.webm")[1] or ".webm"
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
                tmp.write(audio_bytes)
                tmp_path = tmp.name

            tx_kwargs: dict[str, object] = {
                "beam_size": 1,
                "vad_filter": False,
                "condition_on_previous_text": False,
                "without_timestamps": True,
                "task": "transcribe",
            }
            if lang_hint == "hi":
                tx_kwargs["language"] = "hi"
                tx_kwargs["initial_prompt"] = "नमस्ते, मेरी कंपनी का नाम, कैश फ्लो, बकाया इनवॉइस और बिज़नेस हेल्थ स्कोर।"
            elif lang_hint == "en":
                tx_kwargs["language"] = "en"
                tx_kwargs["initial_prompt"] = "FounderOS business name, cash flow forecast, overdue invoices, Business Health Score."

            segments, _ = model.transcribe(tmp_path, **tx_kwargs)  # type: ignore[arg-type]
            joined = " ".join(seg.text.strip() for seg in segments if seg.text).strip()
            if joined:
                return joined
        except Exception:
            return None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
    return None


@router.post("/chat/voice", response_model=ChatResponse)
async def ask_business_chat_voice(
    audio: UploadFile = File(...),
    transcript: Optional[str] = Form(default=None),
    language: str = Form(default="auto"),
    voice_gender: str = Form(default="female"),
    include_audio: bool = Form(default=True),
    session_id: Optional[str] = Form(default=None),
    biz: Business = Depends(get_owned_business),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ChatResponse:
    """Transcribe uploaded voice note via bilingual Whisper STT first (fallback to client transcript) and return grounded answer + neural audio."""
    parsed_session_id: Optional[UUID] = None
    if session_id and session_id.strip():
        try:
            parsed_session_id = UUID(session_id.strip())
        except ValueError:
            parsed_session_id = None
    raw_bytes = await audio.read()
    if not raw_bytes:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Voice note audio is empty.")

    lang_norm = language if language in ("auto", "hi", "en") else "auto"
    gender_norm = voice_gender if voice_gender in ("female", "male") else "female"

    # Fast path: when user explicitly selected Hindi or English and browser SpeechRecognition
    # already produced a multi-word transcript in that exact language, respond immediately (<0.5s).
    # In 'auto' mode (or when browser transcript is empty), run Whisper STT on the audio bytes.
    client_tx = (transcript or "").strip()
    if lang_norm in ("hi", "en") and len(client_tx.split()) >= 2:
        resolved_text = client_tx
    else:
        resolved_text = (
            await asyncio.to_thread(_transcribe_audio_bytes, raw_bytes, audio.filename or "voice_note.webm", lang_norm)
        ) or ""
        if not resolved_text:
            resolved_text = client_tx

    if not resolved_text:
        msg_en = (
            "I could not detect clear speech in that voice note. Please hold or tap the mic, "
            "speak clearly in Hindi or English, or type your question."
        )
        msg_hi = "आपकी आवाज़ स्पष्ट सुनाई नहीं दी। कृपया माइक दबाकर हिंदी या अंग्रेज़ी में स्पष्ट बोलें, या अपना सवाल लिखें।"
        reply = msg_hi if lang_norm == "hi" else msg_en
        return ChatResponse(
            answer=reply,
            transcript=None,
            citations=[],
            guardrail_status="fallback",
            source="deterministic_template",
            detected_language="hi" if lang_norm == "hi" else "en",
        )

    return await _execute_chat_turn(
        req=ChatRequest(
            message=resolved_text,
            language=lang_norm,  # type: ignore[arg-type]
            voice_gender=gender_norm,  # type: ignore[arg-type]
            include_audio=include_audio,
            session_id=parsed_session_id,
        ),
        biz=biz,
        current_user=current_user,
        db=db,
        transcript_override=resolved_text,
    )
