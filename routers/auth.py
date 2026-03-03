# routers/auth.py - Login, logout, user management endpoints

from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
from pydantic import BaseModel, EmailStr
from typing import Optional, List

import database as db_module
import security
import config

router = APIRouter(prefix="/auth", tags=["Authentication"])

# ============================================================
# PYDANTIC MODELS (Request/Response shapes)
# ============================================================

class LoginRequest(BaseModel):
    username: str
    password: str

class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    username: str
    full_name: str
    role: str
    message: str

class CreateUserRequest(BaseModel):
    username: str
    full_name: str
    email: str
    password: str
    role: str = "staff"  # admin, leader, staff

class UserResponse(BaseModel):
    id: int
    username: str
    full_name: str
    email: str
    role: str
    is_active: bool
    created_at: datetime
    last_login: Optional[datetime]

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

# ============================================================
# LOGIN ENDPOINT
# ============================================================

@router.post("/login", response_model=LoginResponse)
async def login(
    request: Request,
    login_data: LoginRequest,
    db: Session = Depends(db_module.get_db)
):
    """
    Login endpoint. Checks USB key, then verifies credentials.
    Returns JWT token for subsequent requests.
    """
    client_ip = security.get_client_ip(request)
    
    # ---- CHECK USB KEY FIRST ----
    if config.USB_KEY_ENABLED:
        usb_result = security.check_usb_key()
        
        if usb_result["kill_switch"]:
            security.log_action(
                db, "LOGIN_BLOCKED_KILLSWITCH",
                username=login_data.username,
                ip_address=client_ip,
                status="blocked",
                details="Kill switch activated"
            )
            raise HTTPException(
                status_code=503,
                detail="System shutdown activated. Contact administrator."
            )
        
        if not usb_result["authorized"]:
            security.log_action(
                db, "LOGIN_BLOCKED_NO_USB",
                username=login_data.username,
                ip_address=client_ip,
                status="failed",
                details="Login attempted without valid USB key"
            )
            raise HTTPException(
                status_code=423,
                detail="Security key required. Please insert your USB security key."
            )
    
    # ---- FIND USER ----
    user = db.query(db_module.User).filter(
        db_module.User.username == login_data.username
    ).first()
    
    if not user:
        security.log_action(
            db, "LOGIN_FAILED",
            username=login_data.username,
            ip_address=client_ip,
            status="failed",
            details="Username not found"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password"
        )
    
    # ---- VERIFY PASSWORD ----
    if not security.verify_password(login_data.password, user.hashed_password):
        security.log_action(
            db, "LOGIN_FAILED",
            user_id=user.id,
            username=user.username,
            ip_address=client_ip,
            status="failed",
            details="Wrong password"
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password"
        )
    
    # ---- CHECK IF ACTIVE ----
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled. Contact administrator."
        )
    
    # ---- CREATE TOKEN ----
    access_token = security.create_access_token(
        data={"sub": user.username, "role": user.role, "user_id": user.id}
    )
    
    # ---- UPDATE LAST LOGIN ----
    user.last_login = datetime.utcnow()
    db.commit()
    
    # ---- LOG SUCCESS ----
    security.log_action(
        db, "LOGIN_SUCCESS",
        user_id=user.id,
        username=user.username,
        ip_address=client_ip,
        status="success",
        details=f"Logged in as {user.role}"
    )
    
    return LoginResponse(
        access_token=access_token,
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        message=f"Welcome, {user.full_name}!"
    )


# ============================================================
# USER MANAGEMENT ENDPOINTS
# ============================================================

@router.post("/users/create", response_model=UserResponse)
async def create_user(
    request: Request,
    user_data: CreateUserRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """Create a new user. Only admins can do this."""
    
    client_ip = security.get_client_ip(request)
    
    # Check for duplicate username
    if db.query(db_module.User).filter(db_module.User.username == user_data.username).first():
        raise HTTPException(status_code=400, detail="Username already exists")
    
    # Check for duplicate email
    if db.query(db_module.User).filter(db_module.User.email == user_data.email).first():
        raise HTTPException(status_code=400, detail="Email already registered")
    
    new_user = db_module.User(
        username=user_data.username,
        full_name=user_data.full_name,
        email=user_data.email,
        role=user_data.role,
        hashed_password=security.hash_password(user_data.password),
        is_active=True
    )
    
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    
    security.log_action(
        db, "USER_CREATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="users",
        resource_id=str(new_user.id),
        ip_address=client_ip,
        details=f"Created user: {user_data.username} with role: {user_data.role}"
    )
    
    return new_user


@router.get("/users", response_model=List[UserResponse])
async def list_users(
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """List all users. Admin only."""
    users = db.query(db_module.User).all()
    return users


@router.get("/users/me", response_model=UserResponse)
async def get_my_profile(
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Get current user's own profile."""
    return current_user


@router.post("/change-password")
async def change_password(
    request: Request,
    password_data: ChangePasswordRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user)
):
    """Change own password."""
    
    if not security.verify_password(password_data.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    
    current_user.hashed_password = security.hash_password(password_data.new_password)
    db.commit()
    
    security.log_action(
        db, "PASSWORD_CHANGED",
        user_id=current_user.id,
        username=current_user.username,
        ip_address=security.get_client_ip(request),
        status="success"
    )
    
    return {"message": "Password changed successfully"}


@router.put("/users/{user_id}/deactivate")
async def deactivate_user(
    user_id: int,
    request: Request,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin"]))
):
    """Deactivate a user account. Admin only."""
    
    user = db.query(db_module.User).filter(db_module.User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    if user.username == "admin":
        raise HTTPException(status_code=400, detail="Cannot deactivate the main admin account")
    
    user.is_active = False
    db.commit()
    
    security.log_action(
        db, "USER_DEACTIVATED",
        user_id=current_user.id,
        username=current_user.username,
        resource="users",
        resource_id=str(user_id),
        ip_address=security.get_client_ip(request),
        details=f"Deactivated user: {user.username}"
    )
    
    return {"message": f"User {user.username} has been deactivated"}