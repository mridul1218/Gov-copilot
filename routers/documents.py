# routers/documents.py - Upload, summarize, and search documents

import os
import uuid
import shutil
from typing import List, Optional
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Request, Form
from sqlalchemy.orm import Session
from pydantic import BaseModel

import database as db_module
import security
import config
import document_processor as dp
import ai_engine

router = APIRouter(prefix="/documents", tags=["Documents"])

# ============================================================
# PYDANTIC MODELS
# ============================================================

class DocumentResponse(BaseModel):
    id: int
    filename: str
    original_filename: str
    file_type: str
    file_size_kb: float
    summary: Optional[str]
    is_vectorized: bool
    uploaded_at: datetime
    tags: Optional[str]
    language: str

class SearchRequest(BaseModel):
    query: str
    n_results: int = 5

# ============================================================
# UPLOAD DOCUMENT
# ============================================================

@router.post("/upload", response_model=DocumentResponse)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    tags: str = Form(default=""),
    language: str = Form(default="en"),
    auto_summarize: bool = Form(default=True),
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """
    Upload a document (PDF, DOCX, TXT).
    Automatically extracts text, generates summary, and adds to vector database.
    """
    
    # ---- VALIDATE FILE ----
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")
    
    file_extension = Path(file.filename).suffix.lower()
    if file_extension not in config.ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"File type not allowed. Allowed: {config.ALLOWED_EXTENSIONS}"
        )
    
    # ---- CHECK FILE SIZE ----
    file_content = await file.read()
    file_size_kb = len(file_content) / 1024
    
    if file_size_kb > config.MAX_FILE_SIZE_MB * 1024:
        raise HTTPException(
            status_code=400,
            detail=f"File too large. Maximum size: {config.MAX_FILE_SIZE_MB}MB"
        )
    
    # ---- SAVE FILE ----
    os.makedirs(config.UPLOAD_DIR, exist_ok=True)
    unique_filename = f"{uuid.uuid4()}{file_extension}"
    file_path = os.path.join(config.UPLOAD_DIR, unique_filename)
    
    with open(file_path, 'wb') as f:
        f.write(file_content)
    
    # ---- EXTRACT TEXT ----
    extracted_text = dp.extract_text_from_file(file_path)
    
    # ---- GENERATE AI SUMMARY ----
    summary = None
    if auto_summarize and extracted_text and not extracted_text.startswith("Error"):
        summary = dp.summarize_document(extracted_text, doc_type=file_extension.replace(".", ""))
    
    # ---- SAVE TO DATABASE ----
    document = db_module.Document(
        filename=unique_filename,
        original_filename=file.filename,
        file_type=file_extension,
        file_size_kb=round(file_size_kb, 2),
        file_path=file_path,
        summary=summary,
        full_text=extracted_text[:50000] if extracted_text else None,  # Limit stored text
        is_vectorized=False,
        uploaded_by=current_user.id,
        tags=tags,
        language=language
    )
    
    db.add(document)
    db.commit()
    db.refresh(document)
    
    # ---- ADD TO VECTOR DATABASE ----
    if extracted_text and not extracted_text.startswith("Error"):
        success = dp.add_document_to_vectorstore(
            document.id,
            file.filename,
            extracted_text
        )
        if success:
            document.is_vectorized = True
            db.commit()
    
    # ---- AUDIT LOG ----
    security.log_action(
        db, "DOCUMENT_UPLOADED",
        user_id=current_user.id,
        username=current_user.username,
        resource="documents",
        resource_id=str(document.id),
        ip_address=security.get_client_ip(request),
        details=f"Uploaded: {file.filename} ({round(file_size_kb, 1)} KB)"
    )
    
    return document


# ============================================================
# LIST DOCUMENTS
# ============================================================

@router.get("/", response_model=List[DocumentResponse])
async def list_documents(
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """List all uploaded documents."""
    documents = db.query(db_module.Document).offset(skip).limit(limit).all()
    return documents


# ============================================================
# GET SINGLE DOCUMENT
# ============================================================

@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: int,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Get details of a specific document."""
    document = db.query(db_module.Document).filter(
        db_module.Document.id == document_id
    ).first()
    
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    
    return document


# ============================================================
# SUMMARIZE DOCUMENT
# ============================================================

@router.post("/{document_id}/summarize")
async def summarize_document(
    document_id: int,
    request: Request,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """Re-generate AI summary for a document."""
    
    document = db.query(db_module.Document).filter(
        db_module.Document.id == document_id
    ).first()
    
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    
    if not document.full_text:
        raise HTTPException(status_code=400, detail="Document has no extracted text")
    
    summary = dp.summarize_document(document.full_text, doc_type=document.file_type)
    document.summary = summary
    db.commit()
    
    security.log_action(
        db, "DOCUMENT_SUMMARIZED",
        user_id=current_user.id,
        username=current_user.username,
        resource="documents",
        resource_id=str(document_id),
        ip_address=security.get_client_ip(request)
    )
    
    return {"document_id": document_id, "summary": summary}


# ============================================================
# SUMMARIZE MEETING TRANSCRIPT
# ============================================================

@router.post("/meeting/summarize")
async def summarize_meeting(
    request: Request,
    transcript: str = Form(...),
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """
    Summarize a meeting transcript pasted directly.
    Extracts decisions, action items, and next steps.
    """
    
    summary = dp.summarize_meeting_transcript(transcript)
    
    security.log_action(
        db, "MEETING_SUMMARIZED",
        user_id=current_user.id,
        username=current_user.username,
        resource="meeting_transcript",
        ip_address=security.get_client_ip(request)
    )
    
    return {"summary": summary, "transcript_length": len(transcript)}


# ============================================================
# SEMANTIC SEARCH ACROSS DOCUMENTS
# ============================================================

@router.post("/search/semantic")
async def search_documents(
    request: Request,
    search_request: SearchRequest,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.get_current_user),
    usb_ok: bool = Depends(security.usb_security_check)
):
    """
    Search all documents using AI semantic search.
    Finds relevant passages even if exact words don't match.
    """
    
    results = dp.search_documents(search_request.query, n_results=search_request.n_results)
    
    security.log_action(
        db, "DOCUMENT_SEARCH",
        user_id=current_user.id,
        username=current_user.username,
        resource="document_search",
        ip_address=security.get_client_ip(request),
        details=f"Query: {search_request.query[:100]}"
    )
    
    return {
        "query": search_request.query,
        "results": results,
        "total_results": len(results)
    }


# ============================================================
# DELETE DOCUMENT
# ============================================================

@router.delete("/{document_id}")
async def delete_document(
    document_id: int,
    request: Request,
    db: Session = Depends(db_module.get_db),
    current_user: db_module.User = Depends(security.require_role(["admin", "leader"]))
):
    """Delete a document. Leader or Admin only."""
    
    document = db.query(db_module.Document).filter(
        db_module.Document.id == document_id
    ).first()
    
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")
    
    # Delete physical file
    if os.path.exists(document.file_path):
        os.remove(document.file_path)
    
    # Remove from vector store
    try:
        client = dp.get_chroma_client()
        collection = dp.get_or_create_collection(client)
        existing = collection.get(where={"document_id": str(document_id)})
        if existing['ids']:
            collection.delete(ids=existing['ids'])
    except:
        pass
    
    db.delete(document)
    db.commit()
    
    security.log_action(
        db, "DOCUMENT_DELETED",
        user_id=current_user.id,
        username=current_user.username,
        resource="documents",
        resource_id=str(document_id),
        ip_address=security.get_client_ip(request),
        details=f"Deleted: {document.original_filename}"
    )
    
    return {"message": f"Document '{document.original_filename}' deleted successfully"}