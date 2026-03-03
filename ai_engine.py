# ai_engine.py - Main AI chat engine, speech drafting, and insights

import requests
import json
from typing import List, Optional, Dict
from datetime import datetime

import config
from document_processor import search_documents

# ============================================================
# CORE AI CHAT FUNCTION (RAG - Retrieval Augmented Generation)
# ============================================================

def chat_with_ai(
    user_message: str,
    session_history: List[dict] = None,
    use_documents: bool = True,
    language: str = "en"
) -> dict:
    """
    Main chat function. Uses RAG to search documents before answering.
    
    Returns:
        dict with 'response', 'sources', 'context_used'
    """
    
    # ---- STEP 1: SEARCH RELEVANT DOCUMENTS ----
    context_text = ""
    sources = []
    
    if use_documents:
        search_results = search_documents(user_message, n_results=3)
        if search_results:
            context_parts = []
            for result in search_results:
                context_parts.append(
                    f"[From: {result['filename']}]\n{result['text']}"
                )
                sources.append({
                    "filename": result['filename'],
                    "document_id": result['document_id'],
                    "relevance": result['similarity_score']
                })
            context_text = "\n\n---\n\n".join(context_parts)
    
    # ---- STEP 2: BUILD SYSTEM PROMPT ----
    system_prompt = """You are GovAI, an intelligent assistant for a government official or public administrator.

Your responsibilities:
- Answer questions clearly and professionally
- Summarize complex information simply
- Help draft official communications
- Provide insights from uploaded documents
- Support decision-making with data

Guidelines:
- Always be factual and precise
- Flag when you are unsure about something
- Use respectful, formal language appropriate for government use
- Respect confidentiality - do not share sensitive details unnecessarily"""

    # ---- STEP 3: BUILD CONTEXT PROMPT ----
    full_prompt = ""
    
    if context_text:
        full_prompt = f"""RELEVANT DOCUMENTS FROM DATABASE:
{context_text}

Based on the above documents and your knowledge, please answer:
{user_message}"""
    else:
        full_prompt = user_message
    
    # ---- STEP 4: ADD CONVERSATION HISTORY ----
    messages_for_ollama = []
    
    if session_history:
        # Include last 10 messages for context
        for msg in session_history[-10:]:
            messages_for_ollama.append({
                "role": msg["role"],
                "content": msg["message"]
            })
    
    messages_for_ollama.append({
        "role": "user",
        "content": full_prompt
    })
    
    # ---- STEP 5: CALL OLLAMA ----
    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/chat",
            json={
                "model": config.OLLAMA_MODEL,
                "messages": messages_for_ollama,
                "stream": False,
                "system": system_prompt,
                "options": {
                    "temperature": 0.7,
                    "num_predict": 2000
                }
            },
            timeout=180
        )
        response.raise_for_status()
        data = response.json()
        ai_response = data["message"]["content"]
        
        return {
            "response": ai_response,
            "sources": sources,
            "context_used": bool(context_text),
            "model_used": config.OLLAMA_MODEL
        }
    except Exception as e:
        print(f"[AI] Chat error: {e}")
        return {
            "response": f"AI service error: {str(e)}. Make sure Ollama is running.",
            "sources": [],
            "context_used": False,
            "model_used": config.OLLAMA_MODEL
        }


# ============================================================
# SPEECH & OFFICIAL DOCUMENT DRAFTING
# ============================================================

def draft_speech(
    topic: str,
    occasion: str,
    audience: str,
    duration_minutes: int = 5,
    key_points: List[str] = None,
    tone: str = "formal"
) -> str:
    """
    Draft a speech for a public official.
    """
    
    key_points_text = ""
    if key_points:
        key_points_text = "\nKey points to include:\n" + "\n".join(f"- {p}" for p in key_points)
    
    prompt = f"""Draft a {tone} speech for a government official.

Occasion: {occasion}
Target Audience: {audience}
Duration: approximately {duration_minutes} minutes
Topic: {topic}
{key_points_text}

Structure the speech with:
1. Opening greeting
2. Introduction to the topic
3. Main body (3-4 key points)
4. Conclusion with call to action
5. Closing remarks

Write in a {tone} tone suitable for {audience}.
The speech should take approximately {duration_minutes} minutes to deliver at a normal pace."""

    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": config.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.8, "num_predict": 3000}
            },
            timeout=180
        )
        data = response.json()
        return data.get("response", "Speech drafting failed")
    except Exception as e:
        return f"Speech drafting failed: {str(e)}"


def draft_official_response(
    original_letter_or_query: str,
    response_type: str = "letter",
    sender_name: str = "",
    recipient_name: str = "",
    additional_instructions: str = ""
) -> str:
    """
    Draft an official response to a letter, query, or complaint.
    """
    
    prompt = f"""Draft an official {response_type} in response to the following.

From: {sender_name if sender_name else 'Government Office'}
To: {recipient_name if recipient_name else 'Recipient'}

Original communication:
{original_letter_or_query}

{f'Additional instructions: {additional_instructions}' if additional_instructions else ''}

Please draft a professional, formal {response_type} that:
1. Acknowledges the original communication
2. Addresses all points raised
3. Provides clear information or decisions
4. Outlines next steps if applicable
5. Closes formally

Format as a proper official {response_type}."""

    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": config.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.5, "num_predict": 2000}
            },
            timeout=180
        )
        data = response.json()
        return data.get("response", "Response drafting failed")
    except Exception as e:
        return f"Response drafting failed: {str(e)}"


def generate_insights(data_summary: str, context: str = "") -> str:
    """
    Generate AI insights from constituency or community data.
    """
    
    prompt = f"""You are an analyst for a government official. 
Analyze the following data and provide actionable insights.

{f'Context: {context}' if context else ''}

Data:
{data_summary}

Provide:
1. Key findings (top 3-5 insights)
2. Trends or patterns noticed
3. Areas of concern requiring immediate attention
4. Recommendations for action
5. Priority actions (rank by urgency)

Be specific, data-driven, and actionable in your analysis."""

    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": config.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.4, "num_predict": 1500}
            },
            timeout=120
        )
        data = response.json()
        return data.get("response", "Insight generation failed")
    except Exception as e:
        return f"Insight generation failed: {str(e)}"


# ============================================================
# BHASHINI INTEGRATION (Indian Language Translation)
# ============================================================

def translate_text_bhashini(
    text: str,
    source_language: str,
    target_language: str
) -> dict:
    """
    Translate text using Bhashini API (supports all Indian languages).
    Register at: https://bhashini.gov.in to get API keys.
    """
    
    if source_language == target_language:
        return {"success": True, "translated_text": text, "note": "Same language"}
    
    if config.BHASHINI_API_KEY == "your_bhashini_api_key":
        return {
            "success": False,
            "translated_text": text,
            "error": "Bhashini API not configured. Please add your API keys in config.py"
        }
    
    payload = {
        "pipelineTasks": [
            {
                "taskType": "translation",
                "config": {
                    "language": {
                        "sourceLanguage": source_language,
                        "targetLanguage": target_language
                    }
                }
            }
        ],
        "inputData": {
            "input": [{"source": text}],
            "audio": []
        }
    }
    
    headers = {
        "userID": config.BHASHINI_USER_ID,
        "ulcaApiKey": config.BHASHINI_API_KEY,
        "Content-Type": "application/json"
    }
    
    try:
        response = requests.post(
            config.BHASHINI_BASE_URL,
            json=payload,
            headers=headers,
            timeout=30
        )
        response.raise_for_status()
        data = response.json()
        
        # Extract translated text from response
        translated = data.get("pipelineResponse", [{}])[0]
        output_data = translated.get("output", [{}])[0]
        translated_text = output_data.get("target", text)
        
        return {
            "success": True,
            "translated_text": translated_text,
            "source_language": source_language,
            "target_language": target_language
        }
    except Exception as e:
        print(f"[BHASHINI] Translation error: {e}")
        return {
            "success": False,
            "translated_text": text,
            "error": str(e)
        }


def chat_in_language(
    user_message: str,
    user_language: str = "en",
    session_history: List[dict] = None
) -> dict:
    """
    Full multilingual chat pipeline:
    1. Translate input to English
    2. Process with AI
    3. Translate response back to user's language
    """
    
    original_message = user_message
    english_message = user_message
    
    # Step 1: Translate to English if needed
    if user_language != "en":
        translation_result = translate_text_bhashini(user_message, user_language, "en")
        if translation_result["success"]:
            english_message = translation_result["translated_text"]
    
    # Step 2: Get AI response in English
    ai_result = chat_with_ai(english_message, session_history)
    english_response = ai_result["response"]
    
    # Step 3: Translate response back to user's language
    final_response = english_response
    if user_language != "en":
        back_translation = translate_text_bhashini(english_response, "en", user_language)
        if back_translation["success"]:
            final_response = back_translation["translated_text"]
    
    return {
        "response": final_response,
        "response_in_english": english_response,
        "original_message": original_message,
        "translated_message": english_message,
        "sources": ai_result.get("sources", []),
        "language_used": user_language
    }


# ============================================================
# OLLAMA STATUS CHECK
# ============================================================

def check_ollama_status() -> dict:
    """Check if Ollama is running and which models are available"""
    try:
        response = requests.get(f"{config.OLLAMA_BASE_URL}/api/tags", timeout=5)
        models = [m["name"] for m in response.json().get("models", [])]
        return {
            "running": True,
            "models": models,
            "recommended_model": config.OLLAMA_MODEL,
            "model_available": config.OLLAMA_MODEL in " ".join(models)
        }
    except Exception as e:
        return {
            "running": False,
            "error": str(e),
            "message": "Run 'ollama serve' to start Ollama"
        }
```

---

### FILE 6: `routers/auth.py`

First create the routers folder:
```
mkdir C:\GovAI\routers