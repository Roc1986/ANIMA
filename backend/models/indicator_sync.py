from sqlalchemy import Column, DateTime, String, Text
from database import Base


class IndicatorSync(Base):
    """Resultado de la última consulta automática de cada indicador (UF, UTM)."""
    __tablename__ = "indicator_syncs"
    code = Column(String(10), primary_key=True)
    source = Column(String(100))
    last_attempt_at = Column(DateTime(timezone=True))
    last_success_at = Column(DateTime(timezone=True))
    error = Column(Text)
