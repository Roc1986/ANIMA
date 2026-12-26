from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from typing import List, Optional
import os
import shutil
import uuid

from database import get_db
from models.document import Document, DocumentType
from models.employee import Employee
from auth.jwt_handler import get_current_user, require_admin
from models.user import User
from dependencies import get_employee_or_404

router = APIRouter()


def _visible_documents(db: Session, current_user: User):
    """Documents of the user's company; those without employee belong to the uploader's company."""
    q = db.query(Document)
    if current_user.role == "super_admin":
        return q
    company_id = current_user.company_id
    return q.filter(
        Document.employee_id.in_(select(Employee.id).where(Employee.company_id == company_id))
        | (Document.employee_id.is_(None)
           & Document.generated_by.in_(select(User.id).where(User.company_id == company_id)))
    )

UPLOAD_DIR = "/app/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)


@router.get("/")
def list_documents(
    employee_id: Optional[int] = None,
    document_type: Optional[DocumentType] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    q = _visible_documents(db, current_user)
    if employee_id:
        q = q.filter(Document.employee_id == employee_id)
    if document_type:
        q = q.filter(Document.document_type == document_type)
    return q.order_by(Document.created_at.desc()).all()


@router.post("/upload", status_code=201)
def upload_document(
    employee_id: Optional[int] = None,
    document_type: DocumentType = DocumentType.otro,
    title: str = "Documento",
    period_year: Optional[int] = None,
    period_month: Optional[int] = None,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    if employee_id is not None:
        get_employee_or_404(db, employee_id, current_user)
    ext = os.path.splitext(file.filename)[1]
    filename = f"{uuid.uuid4()}{ext}"
    file_path = os.path.join(UPLOAD_DIR, filename)
    with open(file_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    doc = Document(
        employee_id=employee_id,
        document_type=document_type,
        title=title,
        file_path=file_path,
        period_year=period_year,
        period_month=period_month,
        generated_by=current_user.id,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/{doc_id}/download")
def download_document(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    doc = _visible_documents(db, current_user).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado")
    if not doc.file_path or not os.path.exists(doc.file_path):
        raise HTTPException(status_code=404, detail="Archivo no encontrado en disco")
    return FileResponse(doc.file_path, filename=os.path.basename(doc.file_path))


@router.delete("/{doc_id}")
def delete_document(
    doc_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin),
):
    doc = _visible_documents(db, current_user).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Documento no encontrado")
    if doc.file_path and os.path.exists(doc.file_path):
        os.remove(doc.file_path)
    db.delete(doc)
    db.commit()
    return {"message": "Documento eliminado"}
