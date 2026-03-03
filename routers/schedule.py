# routers/schedule.py - Calendar, meetings, and task management

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime, timedelta

import database as db_module
import security
import config

router = APIRouter(prefix="/schedule", tags=["Schedule & Calendar"])

# ============================================================
# PYDANTIC MODELS
# ============================================================

class CreateEventRequest(BaseModel):
    title: str
    description: Optional[str] = ""
    event_type: str = "meeting"  # meeting, task, reminder, deadline
    start_time: datetime
    end_time: Optional[datetime] = None
    location: Optional[str] = ""
    attendees: Optional[str] = ""  # Comma separated names
    priority: str = "medium"  # low, medium, high, urgent

class EventResponse(BaseModel):
    id: int
    title: str
    description: Optional[str]
    event_type: str
    start_time: datetime
    end_time: Optional[datetime]
    location: Optional[str]
    attendees: Optional[str]
    is_completed: bool
    priority: str
    created_at: datetime

class UpdateEventRequest(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    location: Optional[str] = None
    is_completed: Optional[bool] = None
    priority: Optional[str] = None

# ============================================================
# CREATE EVENT/MEETING/TASK
# ============================================================

@router.post("/events", response_model=EventResponse)
async def create_event(
    request: Request,
    event_data: CreateEventRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Create a new calendar event, meeting, task, or reminder."""
    
    new_event = db_module.Schedule(
        title=event_data.title,
        description=event_data.description,
        event_type=event_data.event_type,
        start_time=event_data.start_time,
        end_time=event_data.end_time,
        location=event_data.location,
        attendees=event_data.attendees,
        priority=event_data.priority,
        created_by=current_user.id
    )
    
    db.add(new_event)
    db.commit()
    db.refresh(new_event)
    
    security.log_action(
        db, "EVENT_CREATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="schedule",
        resource_id=str(new_event.id),
        ip_address=security.get_client_ip(request),
        details=f"Created {event_data.event_type}: {event_data.title}"
    )
    
    return new_event


# ============================================================
# LIST EVENTS
# ============================================================

@router.get("/events", response_model=List[EventResponse])
async def list_events(
    days_ahead: int = 30,
    event_type: Optional[str] = None,
    include_completed: bool = False,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """List upcoming events. Filter by type or date range."""
    
    cutoff_date = datetime.utcnow() + timedelta(days=days_ahead)
    
    query = db.query(db_module.Schedule).filter(
        db_module.Schedule.start_time <= cutoff_date
    )
    
    if not include_completed:
        query = query.filter(db_module.Schedule.is_completed == False)
    
    if event_type:
        query = query.filter(db_module.Schedule.event_type == event_type)
    
    events = query.order_by(db_module.Schedule.start_time.asc()).all()
    return events


# ============================================================
# TODAY'S SCHEDULE
# ============================================================

@router.get("/today")
async def get_today_schedule(
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Get today's events and tasks."""
    
    today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    today_end = today_start + timedelta(days=1)
    
    events = db.query(db_module.Schedule).filter(
        db_module.Schedule.start_time >= today_start,
        db_module.Schedule.start_time < today_end
    ).order_by(db_module.Schedule.start_time.asc()).all()
    
    upcoming_urgent = db.query(db_module.Schedule).filter(
        db_module.Schedule.priority == "urgent",
        db_module.Schedule.is_completed == False
    ).limit(5).all()
    
    return {
        "date": today_start.date().isoformat(),
        "total_events_today": len(events),
        "events": [
            {
                "id": e.id,
                "title": e.title,
                "type": e.event_type,
                "start_time": e.start_time.isoformat(),
                "end_time": e.end_time.isoformat() if e.end_time else None,
                "location": e.location,
                "priority": e.priority
            }
            for e in events
        ],
        "urgent_pending": [
            {
                "id": e.id,
                "title": e.title,
                "start_time": e.start_time.isoformat(),
                "type": e.event_type
            }
            for e in upcoming_urgent
        ]
    }


# ============================================================
# UPDATE EVENT
# ============================================================

@router.put("/events/{event_id}", response_model=EventResponse)
async def update_event(
    event_id: int,
    request: Request,
    update_data: UpdateEventRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Update an event."""
    
    event = db.query(db_module.Schedule).filter(
        db_module.Schedule.id == event_id
    ).first()
    
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    
    # Update only provided fields
    if update_data.title is not None:
        event.title = update_data.title
    if update_data.description is not None:
        event.description = update_data.description
    if update_data.start_time is not None:
        event.start_time = update_data.start_time
    if update_data.end_time is not None:
        event.end_time = update_data.end_time
    if update_data.location is not None:
        event.location = update_data.location
    if update_data.is_completed is not None:
        event.is_completed = update_data.is_completed
    if update_data.priority is not None:
        event.priority = update_data.priority
    
    db.commit()
    db.refresh(event)
    
    security.log_action(
        db, "EVENT_UPDATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="schedule",
        resource_id=str(event_id),
        ip_address=security.get_client_ip(request)
    )
    
    return event


# ============================================================
# DELETE EVENT
# ============================================================

@router.delete("/events/{event_id}")
async def delete_event(
    event_id: int,
    request: Request,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Delete a calendar event."""
    
    event = db.query(db_module.Schedule).filter(
        db_module.Schedule.id == event_id
    ).first()
    
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    
    db.delete(event)
    db.commit()
    
    security.log_action(
        db, "EVENT_DELETED",
        user_id=current_user.id,
        username=current_user.username,
        resource="schedule",
        resource_id=str(event_id),
        ip_address=security.get_client_ip(request)
    )
    
    return {"message": "Event deleted successfully"}