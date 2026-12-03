"""PostgreSQL real em schemas temporários próprios (o ``public`` nunca é tocado).

Cada schema se chama ``teste_<hex>``, é usado via ``search_path`` e é apagado no fim; a trava
do prefixo impede apagar qualquer outro. Os testes são pulados se o banco do .env não responder
(``docker compose up -d postgres``).
"""

import uuid
from contextlib import contextmanager
from functools import cache

from sqlalchemy import create_engine, text

from comex import config

PREFIXO_SCHEMA = "teste_"
MOTIVO_PULO = "PostgreSQL indisponível: docker compose up -d postgres"


@cache
def pg_disponivel() -> bool:
    try:
        engine = create_engine(config.PG_URL, connect_args={"connect_timeout": 3})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:  # sem .env, container parado, senha errada...
        return False


@contextmanager
def schema_temporario(admin):
    """Engine com ``search_path`` num schema descartável, apagado na saída."""
    schema = f"{PREFIXO_SCHEMA}{uuid.uuid4().hex[:10]}"
    with admin.begin() as c:
        c.execute(text(f'CREATE SCHEMA "{schema}"'))
    eng = create_engine(config.PG_URL, connect_args={"options": f"-csearch_path={schema}"})
    try:
        yield eng
    finally:
        eng.dispose()
        assert schema.startswith(PREFIXO_SCHEMA)  # trava: só apaga o schema criado aqui
        with admin.begin() as c:
            c.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
