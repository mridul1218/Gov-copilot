# security.py - All security functions: USB key, JWT tokens, passwords, audit logs

import os
import platform
import subprocess
import string
import secrets
import json
from datetime import datetime, timedelta
from typing import Optional, List
from pathlib import Path

from passlib.context import CryptContext
from jose import JWTError, jwt
from fastapi import Depends, HTTPException, status, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

import config
import database as db_module

# ============================================================
# PASSWORD HASHING
# ============================================================

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(plain_password: str) -> str:
    """Convert plain password to secure hash"""
    return pwd_context.hash(plain_password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Check if password matches the stored hash"""
    return pwd_context.verify(plain_password, hashed_password)

# ============================================================
# JWT TOKEN MANAGEMENT
# ============================================================

security_scheme = HTTPBearer()

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Create a JWT token for the logged-in user"""
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=config.ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, config.SECRET_KEY, algorithm=config.ALGORITHM)
    return encoded_jwt


def decode_access_token(token: str) -> Optional[dict]:
    """Decode and verify a JWT token"""
    try:
        payload = jwt.decode(token, config.SECRET_KEY, algorithms=[config.ALGORITHM])
        return payload
    except JWTError:
        return None


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security_scheme),
    db: Session = Depends(db_module.get_db)
) -> db_module.User:
    """FastAPI dependency - gets current logged-in user from token"""
    
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token. Please login again.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    
    token = credentials.credentials
    payload = decode_access_token(token)
    
    if payload is None:
        raise credentials_exception
    
    username: str = payload.get("sub")
    if username is None:
        raise credentials_exception
    
    user = db.query(db_module.User).filter(db_module.User.username == username).first()
    if user is None or not user.is_active:
        raise credentials_exception
    
    return user


def require_role(allowed_roles: List[str]):
    """FastAPI dependency factory - restricts endpoint to specific roles"""
    def role_checker(current_user: db_module.User = Depends(get_current_user)):
        if current_user.role not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required roles: {allowed_roles}"
            )
        return current_user
    return role_checker

# ============================================================
# USB KEY SECURITY SYSTEM
# ============================================================

# Global state tracking
_usb_authorized = False
_kill_switch_triggered = False
_authorized_drive = None

def get_all_drive_letters() -> List[str]:
    """Get all connected USB/removable drives on Windows"""
    drives = []
    
    if platform.system() == "Windows":
        try:
            import win32file
            import win32api
            
            # Get all drives
            drive_bits = win32api.GetLogicalDrives()
            all_letters = [f"{letter}:\\" for letter in string.ascii_uppercase]
            
            for drive_path in all_letters:
                bit_position = ord(drive_path[0]) - ord('A')
                if drive_bits & (1 << bit_position):
                    try:
                        drive_type = win32file.GetDriveType(drive_path)
                        # DRIVE_REMOVABLE = 2
                        if drive_type == 2:
                            drives.append(drive_path)
                    except:
                        pass
        except ImportError:
            # Fallback if win32api not available
            for letter in string.ascii_uppercase:
                drive_path = f"{letter}:\\"
                if os.path.exists(drive_path):
                    drives.append(drive_path)
    else:
        # Linux/Mac - check /media or /mnt
        media_paths = ["/media", "/mnt"]
        for media_path in media_paths:
            if os.path.exists(media_path):
                for item in os.listdir(media_path):
                    full_path = os.path.join(media_path, item)
                    if os.path.isdir(full_path):
                        drives.append(full_path + "/")
    
    return drives


def check_usb_key() -> dict:
    """
    Main USB key check function.
    Returns dict with: authorized, kill_switch, drive_letter, message
    """
    global _usb_authorized, _kill_switch_triggered, _authorized_drive
    
    # If USB check is disabled in config, always authorize
    if not config.USB_KEY_ENABLED:
        _usb_authorized = True
        return {
            "authorized": True,
            "kill_switch": False,
            "drive_letter": None,
            "message": "USB check disabled in config"
        }
    
    drives = get_all_drive_letters()
    
    if not drives:
        _usb_authorized = False
        return {
            "authorized": False,
            "kill_switch": False,
            "drive_letter": None,
            "message": "No USB drives detected. Please insert your security key."
        }
    
    for drive in drives:
        # ---- CHECK KILL SWITCH FIRST ----
        kill_switch_path = os.path.join(drive, config.KILL_SWITCH_FILE)
        if os.path.exists(kill_switch_path):
            _kill_switch_triggered = True
            _usb_authorized = False
            log_usb_event("killswitch", drive, "Kill switch file detected! Shutting down.")
            return {
                "authorized": False,
                "kill_switch": True,
                "drive_letter": drive,
                "message": "KILL SWITCH ACTIVATED. System is shutting down."
            }
        
        # ---- CHECK VALID KEY FILE ----
        key_file_path = os.path.join(drive, config.USB_KEY_FILE_NAME)
        if os.path.exists(key_file_path):
            try:
                with open(key_file_path, 'r') as f:
                    key_content = f.read().strip()
                
                if key_content == config.USB_KEY_SECRET_CONTENT:
                    _usb_authorized = True
                    _authorized_drive = drive
                    return {
                        "authorized": True,
                        "kill_switch": False,
                        "drive_letter": drive,
                        "message": f"USB key authorized. Drive: {drive}"
                    }
                else:
                    log_usb_event("invalid", drive, f"Wrong key content: {key_content[:20]}...")
            except Exception as e:
                log_usb_event("invalid", drive, f"Error reading key file: {str(e)}")
    
    # No valid key found
    _usb_authorized = False
    return {
        "authorized": False,
        "kill_switch": False,
        "drive_letter": None,
        "message": "No valid USB security key found. Access denied."
    }


def is_usb_authorized() -> bool:
    """Quick check - is a valid USB key present right now?"""
    result = check_usb_key()
    return result["authorized"]


def is_kill_switch_active() -> bool:
    """Check if kill switch has been triggered"""
    return _kill_switch_triggered


def log_usb_event(event_type: str, drive: str, details: str):
    """Log USB events to the database"""
    try:
        db_session = db_module.SessionLocal()
        usb_log = db_module.USBKeyLog(
            event_type=event_type,
            drive_letter=drive,
            details=details
        )
        db_session.add(usb_log)
        db_session.commit()
        db_session.close()
        print(f"[USB] Event logged: {event_type} on {drive}")
    except Exception as e:
        print(f"[USB] Failed to log event: {e}")


def create_usb_key_file(target_drive: str) -> bool:
    """
    Create a USB key file on a drive.
    Run this once to set up your USB security key.
    """
    try:
        key_file_path = os.path.join(target_drive, config.USB_KEY_FILE_NAME)
        with open(key_file_path, 'w') as f:
            f.write(config.USB_KEY_SECRET_CONTENT)
        print(f"[USB] Key file created at: {key_file_path}")
        print(f"[USB] Content: {config.USB_KEY_SECRET_CONTENT}")
        return True
    except Exception as e:
        print(f"[USB] Failed to create key file: {e}")
        return False


# USB middleware check - used in FastAPI
def usb_security_check():
    """FastAPI dependency - blocks request if USB key not present"""
    if config.USB_KEY_ENABLED:
        result = check_usb_key()
        
        if result["kill_switch"]:
            raise HTTPException(
                status_code=503,
                detail="SYSTEM SHUTDOWN: Kill switch activated."
            )
        
        if not result["authorized"]:
            raise HTTPException(
                status_code=423,
                detail=f"ACCESS DENIED: {result['message']}"
            )
    return True

# ============================================================
# AUDIT LOGGING
# ============================================================

def log_action(
    db: Session,
    action: str,
    user_id: Optional[int] = None,
    username: Optional[str] = None,
    resource: Optional[str] = None,
    resource_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    status: str = "success",
    details: Optional[str] = None
):
    """
    Create an audit log entry. Call this after every important action.
    """
    try:
        usb_present = is_usb_authorized() if config.USB_KEY_ENABLED else True
        
        audit_entry = db_module.AuditLog(
            user_id=user_id,
            username=username,
            action=action,
            resource=resource,
            resource_id=str(resource_id) if resource_id else None,
            ip_address=ip_address,
            user_agent=user_agent,
            status=status,
            details=details,
            usb_detected=usb_present
        )
        
        db.add(audit_entry)
        db.commit()
        
        # Also write to file for backup
        log_line = f"[{datetime.utcnow().isoformat()}] USER={username} ACTION={action} RESOURCE={resource} STATUS={status}\n"
        os.makedirs(config.AUDIT_LOG_DIR, exist_ok=True)
        with open(config.AUDIT_LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(log_line)
            
    except Exception as e:
        print(f"[AUDIT] Failed to log action: {e}")


def get_client_ip(request: Request) -> str:
    """Extract client IP address from request"""
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    return request.client.host if request.client else "unknown"