# config.py - All configuration settings for GovAI

import os
import secrets

# ============================================================
# APPLICATION SETTINGS
# ============================================================

APP_NAME = "GovAI Co-Pilot"
APP_VERSION = "1.0.0"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ============================================================
# SECURITY SETTINGS
# ============================================================

# JWT Token secret - change this to any random long string
SECRET_KEY = "govai-super-secret-key-change-this-in-production-2024"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 480  # 8 hours session

# ============================================================
# USB KEY SETTINGS
# ============================================================

USB_KEY_ENABLED = False  # Set to False to disable USB requirement
USB_KEY_FILE_NAME = "govai_key.txt"  # File that must exist on USB
USB_KEY_SECRET_CONTENT = "GOVAI-SECURE-KEY-7X9K2M4P"  # Must match this content
KILL_SWITCH_FILE = "govai_killswitch.txt"  # If this file exists on USB, app shuts down

# ============================================================
# DATABASE SETTINGS
# ============================================================

DATABASE_URL = f"sqlite:///{BASE_DIR}/govai_database.db"

# ============================================================
# FILE UPLOAD SETTINGS
# ============================================================

UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
ALLOWED_EXTENSIONS = [".pdf", ".txt", ".docx", ".doc"]
MAX_FILE_SIZE_MB = 50

# ============================================================
# VECTOR DATABASE SETTINGS (ChromaDB)
# ============================================================

VECTORSTORE_DIR = os.path.join(BASE_DIR, "vectorstore")
EMBEDDING_MODEL = "nomic-embed-text"  # Ollama embedding model
COLLECTION_NAME = "govai_documents"

# ============================================================
# OLLAMA LLM SETTINGS
# ============================================================

OLLAMA_BASE_URL = "http://localhost:11434"
OLLAMA_MODEL = "llama3"  # Model to use for chat and summarization

# ============================================================
# BHASHINI API SETTINGS (Indian Languages)
# ============================================================

BHASHINI_USER_ID = "your_bhashini_user_id"        # Get from bhashini.gov.in
BHASHINI_API_KEY = "your_bhashini_api_key"         # Get from bhashini.gov.in
BHASHINI_PIPELINE_ID = "your_pipeline_id"          # Get from bhashini.gov.in
BHASHINI_BASE_URL = "https://dhruva-api.bhashini.gov.in/services/inference/pipeline"

# Supported Indian languages
SUPPORTED_LANGUAGES = {
    "hi": "Hindi",
    "bn": "Bengali",
    "te": "Telugu",
    "mr": "Marathi",
    "ta": "Tamil",
    "gu": "Gujarati",
    "kn": "Kannada",
    "ml": "Malayalam",
    "pa": "Punjabi",
    "or": "Odia",
    "en": "English"
}

# ============================================================
# AUDIT LOG SETTINGS
# ============================================================

AUDIT_LOG_DIR = os.path.join(BASE_DIR, "audit_logs")
AUDIT_LOG_FILE = os.path.join(AUDIT_LOG_DIR, "audit.log")

# ============================================================
# SCHEDULE SETTINGS
# ============================================================

CALENDAR_REMINDER_MINUTES = 30  # Remind 30 minutes before event

print(f"[CONFIG] GovAI Configuration loaded successfully")
print(f"[CONFIG] Base Directory: {BASE_DIR}")
print(f"[CONFIG] USB Key Required: {USB_KEY_ENABLED}")