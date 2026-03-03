# main.py - Main FastAPI application entry point

import os
import sys
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import uvicorn

import config
import database as db_module
import security

# Import all routers
from routers import auth, documents, ai_chat, schedule, constituency, audit

# ============================================================
# STARTUP AND SHUTDOWN EVENTS
# ============================================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs on startup and shutdown"""
    
    print("=" * 60)
    print(f"  {config.APP_NAME} v{config.APP_VERSION}")
    print("=" * 60)
    
    # ---- CHECK USB KEY ON STARTUP ----
    if config.USB_KEY_ENABLED:
        print("[STARTUP] Checking USB security key...")
        usb_result = security.check_usb_key()
        
        if usb_result["kill_switch"]:
            print("[STARTUP] *** KILL SWITCH ACTIVATED - SHUTTING DOWN ***")
            sys.exit(1)  # Hard stop
        
        if not usb_result["authorized"]:
            print(f"[STARTUP] WARNING: {usb_result['message']}")
            print("[STARTUP] USB key not found at startup.")
            print("[STARTUP] Server will start but all requests will be blocked.")
        else:
            print(f"[STARTUP] USB key authorized. Drive: {usb_result['drive_letter']}")
    else:
        print("[STARTUP] USB security check is DISABLED")
    
    # ---- SETUP DATABASE ----
    print("[STARTUP] Setting up database...")
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    os.makedirs(config.VECTORSTORE_DIR, exist_ok=True)
    os.makedirs(config.AUDIT_LOG_DIR, exist_ok=True)
    
    db_module.create_all_tables()
    db_module.create_default_admin()
    
    # ---- CHECK OLLAMA ----
    import ai_engine
    ollama_status = ai_engine.check_ollama_status()
    if ollama_status["running"]:
        print(f"[STARTUP] Ollama AI running. Models: {ollama_status['models']}")
    else:
        print(f"[STARTUP] WARNING: Ollama not running. Run 'ollama serve' in another terminal.")
    
    print("[STARTUP] GovAI Backend is ready!")
    print(f"[STARTUP] API Documentation: http://localhost:8000/docs")
    print("=" * 60)
    
    yield  # Application runs here
    
    # ---- SHUTDOWN ----
    print("[SHUTDOWN] GovAI Backend shutting down...")


# ============================================================
# CREATE FASTAPI APP
# ============================================================

app = FastAPI(
    title="GovAI Co-Pilot API",
    description="AI assistant for government officials and public administrators",
    version=config.APP_VERSION,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc"
)

# ============================================================
# CORS MIDDLEWARE (allows local frontend to connect)
# ============================================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================
# KILL SWITCH MIDDLEWARE
# Every single request is checked for kill switch
# ============================================================

@app.middleware("http")
async def kill_switch_middleware(request: Request, call_next):
    """Check kill switch on every request. If active, block everything."""
    
    if config.USB_KEY_ENABLED:
        usb_result = security.check_usb_key()
        
        if usb_result["kill_switch"]:
            return JSONResponse(
                status_code=503,
                content={
                    "error": "SYSTEM SHUTDOWN",
                    "message": "Kill switch has been activated. All access is blocked.",
                    "contact": "Contact system administrator immediately."
                }
            )
    
    response = await call_next(request)
    return response

# ============================================================
# REGISTER ALL ROUTERS
# ============================================================

app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(ai_chat.router)
app.include_router(schedule.router)
app.include_router(constituency.router)
app.include_router(audit.router)

# ============================================================
# ROOT AND HEALTH CHECK ENDPOINTS
# ============================================================

@app.get("/")
async def root():
    """Root endpoint - system status overview"""
    import ai_engine
    
    usb_status = security.check_usb_key() if config.USB_KEY_ENABLED else {"authorized": True}
    ollama_status = ai_engine.check_ollama_status()
    
    return {
        "system": config.APP_NAME,
        "version": config.APP_VERSION,
        "status": "running",
        "usb_security": {
            "enabled": config.USB_KEY_ENABLED,
            "authorized": usb_status.get("authorized", True),
            "kill_switch": usb_status.get("kill_switch", False)
        },
        "ai_engine": {
            "ollama_running": ollama_status["running"],
            "model": config.OLLAMA_MODEL
        },
        "endpoints": {
            "documentation": "/docs",
            "login": "/auth/login",
            "chat": "/ai/chat",
            "documents": "/documents",
            "schedule": "/schedule/events",
            "constituency": "/constituency/dashboard",
            "audit_logs": "/audit/logs"
        }
    }


@app.get("/health")
async def health_check():
    """Simple health check - returns 200 if server is up"""
    return {"status": "healthy", "timestamp": __import__("datetime").datetime.utcnow().isoformat()}


# ============================================================
# RUN THE SERVER
# ============================================================

if __name__ == "__main__":
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=8000,
        reload=False,       # Set to True during development for auto-reload
        workers=1,          # Single worker for local use
        log_level="info"
    )
```

---

## PHASE 3: SETUP YOUR USB SECURITY KEY

### Step 1: Disable USB Check Temporarily to First Boot

In `config.py`, change this line:
```
USB_KEY_ENABLED = True
```
to:
```
USB_KEY_ENABLED = False
```

### Step 2: Start the Server (First Time)
```
cd C:\GovAI
venv\Scripts\activate
python main.py
```

### Step 3: Create Your USB Key

Open a browser, go to: `http://localhost:8000/docs`

1. Click `POST /auth/login` → Try it out → Enter: `{"username": "admin", "password": "Admin@123"}` → Execute
2. Copy the `access_token` from the response
3. Click `Authorize` button at the top of the docs page → Paste the token
4. Insert your USB drive
5. Click `GET /audit/usb/drives` → Execute → Note your drive letter (like `E:\`)
6. Click `POST /audit/usb/setup` → Enter your drive letter → Execute

### Step 4: Re-enable USB Check

In `config.py`, change back to:
```
USB_KEY_ENABLED = True
```

### Step 5: Restart and Test

Stop the server (Ctrl+C) and restart:
```
python main.py
```

Now the system **only works when your USB is plugged in**.

---

## PHASE 4: RUNNING THE SYSTEM

Every time you want to use GovAI:

**Terminal 1 — Start Ollama AI:**
```
ollama serve
```

**Terminal 2 — Start GovAI Backend:**
```
cd C:\GovAI
venv\Scripts\activate
python main.py
```

Then open: **http://localhost:8000/docs** — this is your full interactive API.

---

## KILL SWITCH USAGE

To emergency shutdown the entire system from anywhere:

1. Create a file called `govai_killswitch.txt` on any USB drive
2. Insert that USB drive into the machine
3. The system will **immediately block all access** on the next request

To deactivate: remove the USB and restart the server.

---

## QUICK SUMMARY — All Files You Need to Create
```
C:\GovAI\
├── config.py
├── database.py
├── security.py
├── document_processor.py
├── ai_engine.py
├── main.py
└── routers\
    ├── __init__.py     (empty file)
    ├── auth.py
    ├── documents.py
    ├── ai_chat.py
    ├── schedule.py
    ├── constituency.py
    └── audit.py