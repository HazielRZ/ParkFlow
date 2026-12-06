from __future__ import annotations

import os
from typing import Dict, Optional

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import sessionmaker


def normalize_pg_sqlalchemy_url(raw_url: str) -> str:
    """Normaliza URLs postgres:// o postgresql:// al driver psycopg v3 instalado."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def resolve_optional_dba_url() -> Optional[str]:
    """Devuelve DATABASE_URL normalizada si el perfil ABD está activo, o None."""
    raw = os.getenv("DATABASE_URL", "").strip()
    if not raw:
        return None
    return normalize_pg_sqlalchemy_url(raw)


DATABASE_URL = normalize_pg_sqlalchemy_url(
    os.getenv("DATABASE_URL", "").strip()
    or os.getenv(
        "PARKFLOW_DATABASE_URL",
        "postgresql+psycopg://parkflow:parkflow_password@localhost:5433/parkflow",
    )
)

engine = create_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

_DBA_ENGINES: Dict[str, Engine] = {}


def get_dba_engine() -> Optional[Engine]:
    """Obtiene (o crea) el Engine hacia el clúster ABD (HAProxy) cuando DATABASE_URL existe."""
    dba_url = resolve_optional_dba_url()
    if not dba_url:
        return None
    cached = _DBA_ENGINES.get(dba_url)
    if cached is None:
        cached = create_engine(
            dba_url,
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
            pool_recycle=60,
            connect_args={"connect_timeout": 3},
        )
        _DBA_ENGINES[dba_url] = cached
    return cached


def get_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
