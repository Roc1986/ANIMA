"""
Shared dependency helpers for multi-tenant routing.
"""
from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from auth.jwt_handler import get_current_user, require_super_admin  # noqa: re-export
from models.employee import Employee
from models.user import User


def require_company_access(company_id: int, current_user: User = Depends(get_current_user)) -> bool:
    """
    Returns True if the current user may access the given company.
    super_admin always passes. Others must belong to that company.
    """
    if current_user.role == "super_admin":
        return True
    if current_user.company_id != company_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tiene acceso a esta empresa",
        )
    return True


def filter_by_company(query, model, current_user: User):
    """
    Adds company filter to a SQLAlchemy query unless the user is super_admin.
    model must have a company_id column.
    """
    if current_user.role == "super_admin":
        return query
    return query.filter(model.company_id == current_user.company_id)


def filter_by_employee_company(query, model, current_user: User):
    """Like filter_by_company, for models that reach the company through employee_id."""
    if current_user.role == "super_admin":
        return query
    return query.filter(model.employee_id.in_(
        select(Employee.id).where(Employee.company_id == current_user.company_id)
    ))


def get_employee_or_404(db: Session, employee_id: int, current_user: User) -> Employee:
    """Same 404 for missing employees and those of another company, so ids cannot be probed."""
    q = db.query(Employee).filter(Employee.id == employee_id)
    emp = filter_by_company(q, Employee, current_user).first()
    if not emp:
        raise HTTPException(status_code=404, detail="Empleado no encontrado")
    return emp
