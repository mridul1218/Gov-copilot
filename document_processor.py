# document_processor.py - PDF/DOCX reading, summarization, and vector storage

import os
import uuid
import shutil
from typing import Optional, List, Tuple
from pathlib import Path
from datetime import datetime

import chromadb
from chromadb.config import Settings

import config

# ============================================================
# TEXT EXTRACTION FROM FILES
# ============================================================

def extract_text_from_pdf(file_path: str) -> str:
    """Extract all text from a PDF file"""
    try:
        import PyPDF2
        text = ""
        with open(file_path, 'rb') as file:
            reader = PyPDF2.PdfReader(file)
            for page_num, page in enumerate(reader.pages):
                page_text = page.extract_text()
                if page_text:
                    text += f"\n--- Page {page_num + 1} ---\n"
                    text += page_text
        print(f"[DOCPROC] Extracted {len(text)} characters from PDF")
        return text.strip()
    except Exception as e:
        print(f"[DOCPROC] PDF extraction error: {e}")
        return f"Error extracting PDF: {str(e)}"


def extract_text_from_docx(file_path: str) -> str:
    """Extract all text from a Word document"""
    try:
        from docx import Document
        doc = Document(file_path)
        text = ""
        for para in doc.paragraphs:
            if para.text.strip():
                text += para.text + "\n"
        
        # Also extract text from tables
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        text += cell.text + " | "
                text += "\n"
        
        print(f"[DOCPROC] Extracted {len(text)} characters from DOCX")
        return text.strip()
    except Exception as e:
        print(f"[DOCPROC] DOCX extraction error: {e}")
        return f"Error extracting DOCX: {str(e)}"


def extract_text_from_txt(file_path: str) -> str:
    """Read plain text file"""
    try:
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            return f.read().strip()
    except Exception as e:
        return f"Error reading text file: {str(e)}"


def extract_text_from_file(file_path: str) -> str:
    """Automatically detect file type and extract text"""
    extension = Path(file_path).suffix.lower()
    
    if extension == ".pdf":
        return extract_text_from_pdf(file_path)
    elif extension in [".docx", ".doc"]:
        return extract_text_from_docx(file_path)
    elif extension == ".txt":
        return extract_text_from_txt(file_path)
    else:
        return f"Unsupported file type: {extension}"


# ============================================================
# VECTOR DATABASE (ChromaDB) OPERATIONS
# ============================================================

def get_chroma_client():
    """Initialize and return ChromaDB client"""
    os.makedirs(config.VECTORSTORE_DIR, exist_ok=True)
    client = chromadb.PersistentClient(
        path=config.VECTORSTORE_DIR,
        settings=Settings(anonymized_telemetry=False)
    )
    return client


def get_or_create_collection(client=None):
    """Get or create the main document collection in ChromaDB"""
    if client is None:
        client = get_chroma_client()
    
    collection = client.get_or_create_collection(
        name=config.COLLECTION_NAME,
        metadata={"description": "GovAI document store"}
    )
    return collection


def add_document_to_vectorstore(
    document_id: int,
    filename: str,
    text: str,
    chunk_size: int = 1000,
    overlap: int = 200
) -> bool:
    """
    Split document into chunks and add to vector database.
    This enables semantic search across all documents.
    """
    try:
        # ---- SPLIT TEXT INTO CHUNKS ----
        # We split because LLMs have token limits
        chunks = []
        chunk_ids = []
        metadatas = []
        
        start = 0
        chunk_num = 0
        
        while start < len(text):
            end = min(start + chunk_size, len(text))
            
            # Try to end at a sentence boundary
            if end < len(text):
                last_period = text.rfind('.', start, end)
                last_newline = text.rfind('\n', start, end)
                boundary = max(last_period, last_newline)
                if boundary > start + chunk_size // 2:
                    end = boundary + 1
            
            chunk = text[start:end].strip()
            if chunk:
                chunk_id = f"doc_{document_id}_chunk_{chunk_num}"
                chunks.append(chunk)
                chunk_ids.append(chunk_id)
                metadatas.append({
                    "document_id": str(document_id),
                    "filename": filename,
                    "chunk_num": chunk_num,
                    "total_chars": len(chunk)
                })
                chunk_num += 1
            
            start = end - overlap if end < len(text) else end
        
        if not chunks:
            print(f"[VECTORDB] No chunks created for document {document_id}")
            return False
        
        # ---- GENERATE EMBEDDINGS USING OLLAMA ----
        embeddings = []
        for chunk in chunks:
            embedding = get_ollama_embedding(chunk)
            embeddings.append(embedding)
        
        # ---- ADD TO CHROMADB ----
        collection = get_or_create_collection()
        
        # Remove existing chunks for this document first
        try:
            existing = collection.get(where={"document_id": str(document_id)})
            if existing['ids']:
                collection.delete(ids=existing['ids'])
        except:
            pass
        
        collection.add(
            documents=chunks,
            embeddings=embeddings,
            ids=chunk_ids,
            metadatas=metadatas
        )
        
        print(f"[VECTORDB] Added {len(chunks)} chunks for document {document_id}")
        return True
        
    except Exception as e:
        print(f"[VECTORDB] Error adding document: {e}")
        return False


def search_documents(query: str, n_results: int = 5) -> List[dict]:
    """
    Search for relevant document chunks using semantic similarity.
    Returns list of matching chunks with metadata.
    """
    try:
        collection = get_or_create_collection()
        
        # Generate embedding for the search query
        query_embedding = get_ollama_embedding(query)
        
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
            include=["documents", "metadatas", "distances"]
        )
        
        formatted_results = []
        if results and results['documents']:
            for i, (doc, meta, dist) in enumerate(zip(
                results['documents'][0],
                results['metadatas'][0],
                results['distances'][0]
            )):
                formatted_results.append({
                    "text": doc,
                    "filename": meta.get("filename", "unknown"),
                    "document_id": meta.get("document_id", ""),
                    "chunk_num": meta.get("chunk_num", 0),
                    "similarity_score": round(1 - dist, 4)
                })
        
        print(f"[VECTORDB] Found {len(formatted_results)} results for query: {query[:50]}...")
        return formatted_results
        
    except Exception as e:
        print(f"[VECTORDB] Search error: {e}")
        return []


def get_ollama_embedding(text: str) -> List[float]:
    """
    Generate text embedding using Ollama's nomic-embed-text model.
    Embeddings are vectors that represent text meaning.
    """
    import requests
    
    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/embeddings",
            json={
                "model": config.EMBEDDING_MODEL,
                "prompt": text[:2000]  # Limit to 2000 chars
            },
            timeout=30
        )
        response.raise_for_status()
        data = response.json()
        return data.get("embedding", [])
    except Exception as e:
        print(f"[EMBEDDING] Error generating embedding: {e}")
        # Return zero vector as fallback
        return [0.0] * 768


# ============================================================
# AI SUMMARIZATION USING OLLAMA
# ============================================================

def summarize_document(text: str, doc_type: str = "document") -> str:
    """
    Use Ollama LLM to generate a concise summary of a document.
    """
    import requests
    
    # Limit text to avoid token overflow
    text_excerpt = text[:8000] if len(text) > 8000 else text
    
    prompt = f"""You are an assistant for a government official. 
Summarize the following {doc_type} in a clear, structured format.

Include:
1. Main topic/purpose
2. Key points (bullet points)
3. Important decisions or actions mentioned
4. Any deadlines or dates mentioned
5. Overall conclusion or recommendation

Document text:
{text_excerpt}

Provide a concise, professional summary:"""

    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": config.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.3,
                    "num_predict": 1000
                }
            },
            timeout=120
        )
        response.raise_for_status()
        data = response.json()
        summary = data.get("response", "Summary generation failed")
        print(f"[SUMMARIZE] Generated summary ({len(summary)} chars)")
        return summary
    except Exception as e:
        print(f"[SUMMARIZE] Error: {e}")
        return f"Summary generation failed. Error: {str(e)}"


def summarize_meeting_transcript(transcript: str) -> str:
    """
    Specialized summary for meeting transcripts with action items.
    """
    import requests
    
    text_excerpt = transcript[:8000] if len(transcript) > 8000 else transcript
    
    prompt = f"""You are an assistant for a government official.
Analyze this meeting transcript and provide a structured summary.

Format your response as:
## Meeting Summary
[Brief overview]

## Attendees/Participants
[List if mentioned]

## Key Discussions
[Main topics discussed]

## Decisions Made
[Concrete decisions]

## Action Items
[Who needs to do what by when]

## Next Steps
[Follow-up actions]

Meeting Transcript:
{text_excerpt}"""

    try:
        response = requests.post(
            f"{config.OLLAMA_BASE_URL}/api/generate",
            json={
                "model": config.OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "options": {"temperature": 0.2, "num_predict": 1500}
            },
            timeout=120
        )
        data = response.json()
        return data.get("response", "Meeting summary failed")
    except Exception as e:
        return f"Meeting summary failed: {str(e)}"