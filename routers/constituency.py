# routers/constituency.py - Community and constituency data tracking

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session
from sqlalchemy import func
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

import database as db_module
import security
import ai_engine

router = APIRouter(prefix="/constituency", tags=["Constituency Data"])

# ============================================================
# PYDANTIC MODELS
# ============================================================

class CreateIssueRequest(BaseModel):
    category: str          # infrastructure, health, education, water, electricity, etc.
    sub_category: Optional[str] = ""
    location: str
    title: str
    description: Optional[str] = ""
    priority: str = "medium"
    reported_by: Optional[str] = ""
    assigned_to: Optional[str] = ""
    budget_allocated: Optional[float] = None

class IssueResponse(BaseModel):
    id: int
    category: str
    sub_category: Optional[str]
    location: str
    title: str
    description: Optional[str]
    status: str
    priority: str
    reported_by: Optional[str]
    assigned_to: Optional[str]
    budget_allocated: Optional[float]
    budget_spent: Optional[float]
    progress_percent: int
    created_at: datetime
    updated_at: datetime

class UpdateIssueRequest(BaseModel):
    status: Optional[str] = None      # pending, in_progress, resolved, escalated
    assigned_to: Optional[str] = None
    progress_percent: Optional[int] = None
    budget_spent: Optional[float] = None
    notes: Optional[str] = None

# ============================================================
# CREATE ISSUE / DATA ENTRY
# ============================================================

@router.post("/issues", response_model=IssueResponse)
async def create_issue(
    request: Request,
    issue_data: CreateIssueRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Record a new constituency issue, complaint, or project."""
    
    new_issue = db_module.ConstituencyData(
        category=issue_data.category,
        sub_category=issue_data.sub_category,
        location=issue_data.location,
        title=issue_data.title,
        description=issue_data.description,
        priority=issue_data.priority,
        reported_by=issue_data.reported_by,
        assigned_to=issue_data.assigned_to,
        budget_allocated=issue_data.budget_allocated,
        status="pending"
    )
    
    db.add(new_issue)
    db.commit()
    db.refresh(new_issue)
    
    security.log_action(
        db, "ISSUE_CREATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="constituency",
        resource_id=str(new_issue.id),
        ip_address=security.get_client_ip(request),
        details=f"Issue: {issue_data.title} in {issue_data.location}"
    )
    
    return new_issue


# ============================================================
# LIST ALL ISSUES
# ============================================================

@router.get("/issues", response_model=List[IssueResponse])
async def list_issues(
    status: Optional[str] = None,
    category: Optional[str] = None,
    priority: Optional[str] = None,
    location: Optional[str] = None,
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """List all constituency issues with optional filters."""
    
    query = db.query(db_module.ConstituencyData)
    
    if status:
        query = query.filter(db_module.ConstituencyData.status == status)
    if category:
        query = query.filter(db_module.ConstituencyData.category == category)
    if priority:
        query = query.filter(db_module.ConstituencyData.priority == priority)
    if location:
        query = query.filter(db_module.ConstituencyData.location.contains(location))
    
    issues = query.order_by(
        db_module.ConstituencyData.updated_at.desc()
    ).offset(skip).limit(limit).all()
    
    return issues


# ============================================================
# DASHBOARD STATISTICS
# ============================================================

@router.get("/dashboard")
async def get_constituency_dashboard(
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """
    Get summary statistics for the constituency dashboard.
    Shows counts by status, category, and priority.
    """
    
    total = db.query(func.count(db_module.ConstituencyData.id)).scalar()
    pending = db.query(func.count(db_module.ConstituencyData.id)).filter(
        db_module.ConstituencyData.status == "pending"
    ).scalar()
    in_progress = db.query(func.count(db_module.ConstituencyData.id)).filter(
        db_module.ConstituencyData.status == "in_progress"
    ).scalar()
    resolved = db.query(func.count(db_module.ConstituencyData.id)).filter(
        db_module.ConstituencyData.status == "resolved"
    ).scalar()
    urgent = db.query(func.count(db_module.ConstituencyData.id)).filter(
        db_module.ConstituencyData.priority == "urgent",
        db_module.ConstituencyData.status != "resolved"
    ).scalar()
    
    # Category breakdown
    category_counts = db.query(
        db_module.ConstituencyData.category,
        func.count(db_module.ConstituencyData.id).label("count")
    ).group_by(db_module.ConstituencyData.category).all()
    
    # Budget overview
    total_allocated = db.query(
        func.sum(db_module.ConstituencyData.budget_allocated)
    ).scalar() or 0
    
    total_spent = db.query(
        func.sum(db_module.ConstituencyData.budget_spent)
    ).scalar() or 0
    
    # Recent urgent issues
    urgent_issues = db.query(db_module.ConstituencyData).filter(
        db_module.ConstituencyData.priority == "urgent",
        db_module.ConstituencyData.status != "resolved"
    ).order_by(db_module.ConstituencyData.created_at.desc()).limit(5).all()
    
    return {
        "summary": {
            "total_issues": total,
            "pending": pending,
            "in_progress": in_progress,
            "resolved": resolved,
            "urgent_unresolved": urgent,
            "resolution_rate": round((resolved / total * 100) if total > 0 else 0, 1)
        },
        "by_category": {cat: count for cat, count in category_counts},
        "budget": {
            "total_allocated": round(total_allocated, 2),
            "total_spent": round(total_spent, 2),
            "utilization_percent": round(
                (total_spent / total_allocated * 100) if total_allocated > 0 else 0, 1
            )
        },
        "urgent_issues": [
            {
                "id": i.id,
                "title": i.title,
                "location": i.location,
                "category": i.category,
                "created_at": i.created_at.isoformat()
            }
            for i in urgent_issues
        ]
    }


# ============================================================
# UPDATE ISSUE STATUS
# ============================================================

@router.put("/issues/{issue_id}", response_model=IssueResponse)
async def update_issue(
    issue_id: int,
    request: Request,
    update_data: UpdateIssueRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Update issue status, progress, or budget."""
    
    issue = db.query(db_module.ConstituencyData).filter(
        db_module.ConstituencyData.id == issue_id
    ).first()
    
    if not issue:
        raise HTTPException(status_code=404, detail="Issue not found")
    
    if update_data.status:
        issue.status = update_data.status
        if update_data.status == "resolved":
            issue.resolved_at = datetime.utcnow()
            issue.progress_percent = 100
    
    if update_data.assigned_to:
        issue.assigned_to = update_data.assigned_to
    
    if update_data.progress_percent is not None:
        issue.progress_percent = update_data.progress_percent
    
    if update_data.budget_spent is not None:
        issue.budget_spent = update_data.budget_spent
    
    issue.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(issue)
    
    security.log_action(
        db, "ISSUE_UPDATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="constituency",
        resource_id=str(issue_id),
        ip_address=security.get_client_ip(request),
        details=f"Status: {update_data.status}, Progress: {update_data.progress_percent}%"
    )
    
    return issue


# ============================================================
# AI INSIGHTS FOR CONSTITUENCY DATA
# ============================================================

@router.get("/insights")
async def get_constituency_insights(
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Generate AI insights from all constituency data."""
    
    # Gather statistics
    total = db.query(func.count(db_module.ConstituencyData.id)).scalar()
    if total == 0:
        return {"insights": "No constituency data available yet. Please add some issues first."}
    
    pending = db.query(func.count(db_module.ConstituencyData.id)).filter(
        db_module.ConstituencyData.status == "pending"
    ).scalar()
    
    category_counts = db.query(
        db_module.ConstituencyData.category,
        func.count(db_module.ConstituencyData.id).label("count")
    ).group_by(db_module.ConstituencyData.category).all()
    
    top_issues = db.query(db_module.ConstituencyData).filter(
        db_module.ConstituencyData.priority.in_(["urgent", "high"]),
        db_module.ConstituencyData.status != "resolved"
    ).limit(10).all()
    
    data_summary = f"""
Constituency Data Summary:
- Total Issues: {total}
- Pending: {pending}
- Categories: {dict(category_counts)}
- Top Urgent Issues: {[f"{i.title} ({i.location})" for i in top_issues]}
    """
    
    insights = ai_engine.generate_insights(
        data_summary,
        context="Government constituency management"
    )
    
    return {"insights": insights, "data_points": total}