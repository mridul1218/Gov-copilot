# routers/ai_chat.py - AI chat, speech drafting, translation, and insights

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
import uuid

import database as db_module
import security
import ai_engine
import config

router = APIRouter(prefix="/ai", tags=["AI Engine"])

# ============================================================
# PYDANTIC MODELS
# ============================================================

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    language: str = "en"
    use_documents: bool = True

class ChatResponse(BaseModel):
    response: str
    session_id: str
    sources: List[dict]
    language_used: str

class SpeechRequest(BaseModel):
    topic: str
    occasion: str
    audience: str
    duration_minutes: int = 5
    key_points: Optional[List[str]] = None
    tone: str = "formal"
    language: str = "en"

class ResponseDraftRequest(BaseModel):
    original_communication: str
    response_type: str = "letter"
    sender_name: str = ""
    recipient_name: str = ""
    additional_instructions: str = ""
    language: str = "en"

class InsightRequest(BaseModel):
    data_summary: str
    context: str = ""

class TranslationRequest(BaseModel):
    text: str
    source_language: str
    target_language: str

# ============================================================
# MAIN CHAT ENDPOINT
# ============================================================

@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: Request,
    chat_request: ChatRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """
    Main AI chat endpoint.
    Searches documents for context, then generates AI response.
    Supports all Indian languages via Bhashini.
    """
    
    # Generate session ID if not provided
    session_id = chat_request.session_id or str(uuid.uuid4())
    
    # ---- GET CHAT HISTORY FOR THIS SESSION ----
    history = db.query(db_module.ChatHistory).filter(
        db_module.ChatHistory.session_id == session_id,
        db_module.ChatHistory.user_id == current_user.id
    ).order_by(db_module.ChatHistory.timestamp.asc()).limit(20).all()
    
    history_for_ai = [
        {"role": h.role, "message": h.message}
        for h in history
    ]
    
    # ---- GET AI RESPONSE ----
    if chat_request.language != "en":
        result = ai_engine.chat_in_language(
            chat_request.message,
            chat_request.language,
            history_for_ai
        )
        ai_response = result["response"]
        sources = result.get("sources", [])
    else:
        result = ai_engine.chat_with_ai(
            chat_request.message,
            history_for_ai,
            chat_request.use_documents
        )
        ai_response = result["response"]
        sources = result.get("sources", [])
    
    # ---- SAVE TO CHAT HISTORY ----
    user_msg = db_module.ChatHistory(
        user_id=current_user.id,
        session_id=session_id,
        role="user",
        message=chat_request.message,
        language=chat_request.language
    )
    
    ai_msg = db_module.ChatHistory(
        user_id=current_user.id,
        session_id=session_id,
        role="assistant",
        message=ai_response,
        language=chat_request.language
    )
    
    db.add(user_msg)
    db.add(ai_msg)
    db.commit()
    
    # ---- AUDIT LOG ----
    security.log_action(
        db, "AI_CHAT",
        user_id=current_user.id,
        username=current_user.username,
        resource="ai_chat",
        resource_id=session_id,
        ip_address=security.get_client_ip(request),
        details=f"Query: {chat_request.message[:100]}"
    )
    
    return ChatResponse(
        response=ai_response,
        session_id=session_id,
        sources=sources,
        language_used=chat_request.language
    )


# ============================================================
# GET CHAT HISTORY
# ============================================================

@router.get("/chat/history/{session_id}")
async def get_chat_history(
    session_id: str,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Get all messages in a chat session."""
    
    history = db.query(db_module.ChatHistory).filter(
        db_module.ChatHistory.session_id == session_id,
        db_module.ChatHistory.user_id == current_user.id
    ).order_by(db_module.ChatHistory.timestamp.asc()).all()
    
    return {
        "session_id": session_id,
        "messages": [
            {
                "role": h.role,
                "message": h.message,
                "timestamp": h.timestamp.isoformat(),
                "language": h.language
            }
            for h in history
        ]
    }


# ============================================================
# SPEECH DRAFTING
# ============================================================

@router.post("/draft/speech")
async def draft_speech(
    request: Request,
    speech_request: SpeechRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Draft a speech for a public official."""
    
    speech = ai_engine.draft_speech(
        topic=speech_request.topic,
        occasion=speech_request.occasion,
        audience=speech_request.audience,
        duration_minutes=speech_request.duration_minutes,
        key_points=speech_request.key_points,
        tone=speech_request.tone
    )
    
    # Translate if needed
    if speech_request.language != "en":
        translation = ai_engine.translate_text_bhashini(
            speech, "en", speech_request.language
        )
        if translation["success"]:
            speech = translation["translated_text"]
    
    security.log_action(
        db, "SPEECH_DRAFTED",
        user_id=current_user.id,
        username=current_user.username,
        resource="speech_drafting",
        ip_address=security.get_client_ip(request),
        details=f"Topic: {speech_request.topic[:100]}"
    )
    
    return {
        "speech": speech,
        "topic": speech_request.topic,
        "occasion": speech_request.occasion,
        "language": speech_request.language
    }


# ============================================================
# OFFICIAL RESPONSE DRAFTING
# ============================================================

@router.post("/draft/response")
async def draft_response(
    request: Request,
    response_request: ResponseDraftRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Draft an official response to a letter or query."""
    
    drafted = ai_engine.draft_official_response(
        original_letter_or_query=response_request.original_communication,
        response_type=response_request.response_type,
        sender_name=response_request.sender_name,
        recipient_name=response_request.recipient_name,
        additional_instructions=response_request.additional_instructions
    )
    
    if response_request.language != "en":
        translation = ai_engine.translate_text_bhashini(
            drafted, "en", response_request.language
        )
        if translation["success"]:
            drafted = translation["translated_text"]
    
    security.log_action(
        db, "RESPONSE_DRAFTED",
        user_id=current_user.id,
        username=current_user.username,
        resource="response_drafting",
        ip_address=security.get_client_ip(request)
    )
    
    return {
        "drafted_response": drafted,
        "response_type": response_request.response_type,
        "language": response_request.language
    }


# ============================================================
# DATA INSIGHTS
# ============================================================

@router.post("/insights")
async def generate_insights(
    request: Request,
    insight_request: InsightRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Generate AI insights from constituency data or any data summary."""
    
    insights = ai_engine.generate_insights(
        insight_request.data_summary,
        insight_request.context
    )
    
    security.log_action(
        db, "INSIGHTS_GENERATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="insights",
        ip_address=security.get_client_ip(request)
    )
    
    return {"insights": insights, "context": insight_request.context}


# ============================================================
# TRANSLATION
# ============================================================

@router.post("/translate")
async def translate_text(
    request: Request,
    translation_request: TranslationRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Translate text between Indian languages using Bhashini."""
    
    result = ai_engine.translate_text_bhashini(
        translation_request.text,
        translation_request.source_language,
        translation_request.target_language
    )
    
    security.log_action(
        db, "TEXT_TRANSLATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="translation",
        ip_address=security.get_client_ip(request),
        details=f"{translation_request.source_language} -> {translation_request.target_language}"
    )
    
    return result


# ============================================================
# OLLAMA STATUS CHECK
# ============================================================

@router.get("/status")
async def check_ai_status():
    """Check if Ollama AI is running. No auth required for health check."""
    return ai_engine.check_ollama_status()