from sqlalchemy import Column, DateTime, Integer, JSON, UniqueConstraint
from sqlalchemy.sql import func

from database import Base


class PreviredRate(Base):
    """Tasas de un mes ingresadas por el super administrador; reemplazan a las incluidas en la app."""
    __tablename__ = "previred_rates"
    __table_args__ = (UniqueConstraint("year", "month"),)

    id = Column(Integer, primary_key=True)
    year = Column(Integer, nullable=False)
    month = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)  # campos de services.previred_rates.Tasas
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
