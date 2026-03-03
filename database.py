# database.py - Database models and connection setup

from sqlalchemy import create_engine, Column, Integer, String, Text, DateTime, Boolean, Float, ForeignKey
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker, relationship
from datetime import datetime
import config

# ============================================================
# DATABASE CONNECTION
# ============================================================

engine = create_engine(
    config.DATABASE_URL,
    connect_args={"check_same_thread": False}  # Needed for SQLite
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ============================================================
# DATABASE MODELS (Tables)
# ============================================================

class User(Base):
    """Table to store all admin/user accounts"""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(50), unique=True, index=True, nullable=False)
    full_name = Column(String(100), nullable=False)
    email = Column(String(100), unique=True, nullable=False)
    role = Column(String(20), default="staff")  # admin, leader, staff
    hashed_password = Column(String(200), nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login = Column(DateTime, nullable=True)

    # Relationships
    audit_logs = relationship("AuditLog", back_populates="user")
    documents = relationship("Document", back_populates="uploaded_by_user")
    schedules = relationship("Schedule", back_populates="created_by_user")


class Document(Base):
    """Table to store uploaded documents"""
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(200), nullable=False)
    original_filename = Column(String(200), nullable=False)
    file_type = Column(String(20), nullable=False)
    file_size_kb = Column(Float, nullable=False)
    file_path = Column(String(500), nullable=False)
    summary = Column(Text, nullable=True)          # AI generated summary
    full_text = Column(Text, nullable=True)         # Extracted text content
    is_vectorized = Column(Boolean, default=False)  # Added to vector DB?
    uploaded_by = Column(Integer, ForeignKey("users.id"))
    uploaded_at = Column(DateTime, default=datetime.utcnow)
    tags = Column(String(500), nullable=True)       # Comma separated tags
    language = Column(String(10), default="en")

    uploaded_by_user = relationship("User", back_populates="documents")


class Schedule(Base):
    """Table to store meetings, events, tasks"""
    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    event_type = Column(String(50), default="meeting")  # meeting, task, reminder, deadline
    start_time = Column(DateTime, nullable=False)
    end_time = Column(DateTime, nullable=True)
    location = Column(String(200), nullable=True)
    attendees = Column(Text, nullable=True)        # JSON string of attendees
    is_completed = Column(Boolean, default=False)
    priority = Column(String(20), default="medium")  # low, medium, high, urgent
    created_by = Column(Integer, ForeignKey("users.id"))
    created_at = Column(DateTime, default=datetime.utcnow)
    reminder_sent = Column(Boolean, default=False)

    created_by_user = relationship("User", back_populates="schedules")


class ConstituencyData(Base):
    """Table to track constituency and community data"""
    __tablename__ = "constituency_data"

    id = Column(Integer, primary_key=True, index=True)
    category = Column(String(100), nullable=False)   # infrastructure, health, education etc
    sub_category = Column(String(100), nullable=True)
    location = Column(String(200), nullable=False)
    title = Column(String(300), nullable=False)
    description = Column(Text, nullable=True)
    status = Column(String(50), default="pending")   # pending, in_progress, resolved, escalated
    priority = Column(String(20), default="medium")
    reported_by = Column(String(200), nullable=True)
    assigned_to = Column(String(200), nullable=True)
    budget_allocated = Column(Float, nullable=True)
    budget_spent = Column(Float, nullable=True)
    progress_percent = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)


class ChatHistory(Base):
    """Table to store all AI chat conversations"""
    __tablename__ = "chat_history"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    session_id = Column(String(100), nullable=False)
    role = Column(String(20), nullable=False)       # user or assistant
    message = Column(Text, nullable=False)
    language = Column(String(10), default="en")
    timestamp = Column(DateTime, default=datetime.utcnow)
    context_used = Column(Text, nullable=True)      # What documents were referenced


class AuditLog(Base):
    """Table to store all user actions for security audit"""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    username = Column(String(50), nullable=True)
    action = Column(String(200), nullable=False)    # What was done
    resource = Column(String(200), nullable=True)   # What was acted on
    resource_id = Column(String(100), nullable=True)
    ip_address = Column(String(50), nullable=True)
    user_agent = Column(String(500), nullable=True)
    status = Column(String(20), default="success")  # success, failed, warning
    details = Column(Text, nullable=True)           # Extra details
    timestamp = Column(DateTime, default=datetime.utcnow)
    usb_detected = Column(Boolean, default=False)   # Was USB key present?

    user = relationship("User", back_populates="audit_logs")


class USBKeyLog(Base):
    """Table to log USB key insertions and removals"""
    __tablename__ = "usb_key_logs"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(String(50), nullable=False)  # inserted, removed, invalid, killswitch
    drive_letter = Column(String(10), nullable=True)
    detected_at = Column(DateTime, default=datetime.utcnow)
    ip_address = Column(String(50), nullable=True)
    details = Column(Text, nullable=True)


# ============================================================
# CREATE ALL TABLES
# ============================================================

def create_all_tables():
    """Create all database tables"""
    Base.metadata.create_all(bind=engine)
    print("[DATABASE] All tables created successfully")


# ============================================================
# DATABASE SESSION HELPER
# ============================================================

def get_db():
    """Get database session - used in FastAPI endpoints"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================
# INITIALIZE DEFAULT ADMIN USER
# ============================================================

def create_default_admin():
    """Create the first admin user if no users exist"""
    from passlib.context import CryptContext
    
    pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
    db = SessionLocal()
    
    try:
        existing = db.query(User).filter(User.username == "admin").first()
        if not existing:
            admin_user = User(
                username="admin",
                full_name="System Administrator",
                email="admin@govai.local",
                role="admin",
                hashed_password=pwd_context.hash("Admin@123"),  # Change this!
                is_active=True
            )
            db.add(admin_user)
            db.commit()
            print("[DATABASE] Default admin user created")
            print("[DATABASE] Username: admin | Password: Admin@123")
            print("[DATABASE] IMPORTANT: Change this password immediately!")
        else:
            print("[DATABASE] Admin user already exists")
    finally:
        db.close()


if __name__ == "__main__":
    create_all_tables()
    create_default_admin()