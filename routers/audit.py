# routers/audit.py - Audit log viewing and USB key management

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta

import database as db_module
import security
import config

router = APIRouter(prefix="/audit", tags=["Audit & Security"])

# ============================================================
# VIEW AUDIT LOGS
# ============================================================

@router.get("/logs")
async def get_audit_logs(
    limit: int = 100,
    skip: int = 0,
    username: Optional[str] = None,
    action: Optional[str] = None,
    status: Optional[str] = None,
    days_back: int = 30,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """
    View all audit logs. Admin only.
    Shows who did what and when.
    """
    
    cutoff_date = datetime.utcnow() - timedelta(days=days_back)
    
    query = db.query(db_module.AuditLog).filter(
        db_module.AuditLog.timestamp >= cutoff_date
    )
    
    if username:
        query = query.filter(db_module.AuditLog.username == username)
    if action:
        query = query.filter(db_module.AuditLog.action.contains(action))
    if status:
        query = query.filter(db_module.AuditLog.status == status)
    
    total_count = query.count()
    logs = query.order_by(
        db_module.AuditLog.timestamp.desc()
    ).offset(skip).limit(limit).all()
    
    return {
        "total_count": total_count,
        "showing": len(logs),
        "logs": [
            {
                "id": log.id,
                "timestamp": log.timestamp.isoformat(),
                "username": log.username,
                "action": log.action,
                "resource": log.resource,
                "resource_id": log.resource_id,
                "ip_address": log.ip_address,
                "status": log.status,
                "details": log.details,
                "usb_detected": log.usb_detected
            }
            for log in logs
        ]
    }


# ============================================================
# AUDIT SUMMARY STATISTICS
# ============================================================

@router.get("/summary")
async def get_audit_summary(
    days_back: int = 7,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """Security summary for administrators."""
    
    cutoff = datetime.utcnow() - timedelta(days=days_back)
    
    total_actions = db.query(func.count(db_module.AuditLog.id)).filter(
        db_module.AuditLog.timestamp >= cutoff
    ).scalar()
    
    failed_logins = db.query(func.count(db_module.AuditLog.id)).filter(
        db_module.AuditLog.timestamp >= cutoff,
        db_module.AuditLog.action == "LOGIN_FAILED"
    ).scalar()
    
    no_usb_attempts = db.query(func.count(db_module.AuditLog.id)).filter(
        db_module.AuditLog.timestamp >= cutoff,
        db_module.AuditLog.action == "LOGIN_BLOCKED_NO_USB"
    ).scalar()
    
    action_breakdown = db.query(
        db_module.AuditLog.action,
        func.count(db_module.AuditLog.id).label("count")
    ).filter(
        db_module.AuditLog.timestamp >= cutoff
    ).group_by(db_module.AuditLog.action).order_by(
        func.count(db_module.AuditLog.id).desc()
    ).limit(10).all()
    
    # USB key logs
    usb_events = db.query(db_module.USBKeyLog).order_by(
        db_module.USBKeyLog.detected_at.desc()
    ).limit(20).all()
    
    return {
        "period_days": days_back,
        "total_actions": total_actions,
        "security_alerts": {
            "failed_logins": failed_logins,
            "no_usb_attempts": no_usb_attempts,
            "total_alerts": failed_logins + no_usb_attempts
        },
        "top_actions": {action: count for action, count in action_breakdown},
        "usb_events": [
            {
                "event_type": e.event_type,
                "drive_letter": e.drive_letter,
                "detected_at": e.detected_at.isoformat(),
                "details": e.details
            }
            for e in usb_events
        ]
    }


# ============================================================
# USB KEY STATUS AND MANAGEMENT
# ============================================================

@router.get("/usb/status")
async def get_usb_status(
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Check current USB key status."""
    result = security.check_usb_key()
    return {
        "usb_required": config.USB_KEY_ENABLED,
        "usb_authorized": result["authorized"],
        "kill_switch_active": result["kill_switch"],
        "drive_detected": result["drive_letter"],
        "message": result["message"]
    }


@router.post("/usb/setup")
async def setup_usb_key(
    drive_letter: str,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """
    Write the USB key file to a drive.
    Insert your USB drive first, then call this endpoint with the drive letter.
    Example: drive_letter = "E:\\"
    """
    
    success = security.create_usb_key_file(drive_letter)
    
    if success:
        security.log_usb_event("setup", drive_letter, f"USB key created by admin: {current_user.username}")
        return {
            "success": True,
            "message": f"USB key file created on {drive_letter}",
            "key_file": config.USB_KEY_FILE_NAME,
            "instructions": "Keep this USB drive safe. It is required to start the system."
        }
    else:
        raise HTTPException(
            status_code=500,
            detail=f"Failed to create USB key on {drive_letter}. Check if drive exists."
        )


@router.get("/usb/drives")
async def list_usb_drives(
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """List all connected USB/removable drives."""
    drives = security.get_all_drive_letters()
    return {
        "drives": drives,
        "count": len(drives),
        "message": "These are the removable drives currently connected"
    }