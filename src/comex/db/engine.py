"""Conexão com o PostgreSQL e criação idempotente do esquema.

``criar_schema()`` roda numa única transação (o DDL do PostgreSQL é transacional):
``create_all`` cria só as tabelas que faltam e a view é recriada com ``CREATE OR REPLACE``.
Como ``create_all`` não altera tabelas existentes, as colunas das que já existiam são
conferidas contra o modelo antes; divergência vira erro em vez de esquema velho silencioso.
"""

import time
from dataclasses import dataclass
from functools import cache

from sqlalchemy import Connection, Engine, create_engine, func, inspect, select, text
from sqlalchemy.exc import OperationalError

from comex import config
from comex.db.models import SQL_VW_COMERCIO, VIEW_COMERCIO, Base

DICA_CONTAINER = "suba o container: docker compose up -d postgres"
# Erros de conexão que não melhoram esperando (credencial, banco inexistente, pg_hba).
ERROS_DEFINITIVOS = ("authentication failed", "does not exist", "no pg_hba.conf entry")


class BancoIndisponivel(RuntimeError):
    """O PostgreSQL não respondeu (ou recusou a conexão de forma definitiva)."""


class SchemaDivergente(RuntimeError):
    """Uma tabela existente não tem as colunas do modelo (``create_all`` não a alteraria)."""

    def __init__(self, divergencias: dict[str, str]) -> None:
        self.divergencias = divergencias
        itens = "\n".join(f"  - {tabela}: {problema}" for tabela, problema in divergencias.items())
        super().__init__(
            "O esquema do banco diverge do modelo (create_all não altera tabelas existentes):\n"
            f"{itens}\nAjuste o banco ou o modelo; nada foi criado."
        )


@dataclass(frozen=True)
class ResumoTabela:
    tabela: str
    linhas: int
    pk: int
    fks: int
    checks: int
    indices: int


@cache
def get_engine() -> Engine:
    """Engine do banco do ``.env`` (``future=True`` já é o comportamento do SQLAlchemy 2.x)."""
    return create_engine(config.PG_URL, pool_pre_ping=True)


def descrever(engine: Engine) -> str:
    """URL com a senha mascarada."""
    return engine.url.render_as_string(hide_password=True)


def _primeira_linha(erro: OperationalError) -> str:
    return str(erro.orig).strip().splitlines()[0] if erro.orig else str(erro)


def aguardar_banco(
    engine: Engine | None = None, *, timeout: float = 30, intervalo: float = 1
) -> None:
    """Espera o ``SELECT 1`` responder: o container pode estar subindo."""
    engine = engine or get_engine()
    limite = time.monotonic() + timeout
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as erro:
            motivo = _primeira_linha(erro)
            definitivo = any(trecho in motivo for trecho in ERROS_DEFINITIVOS)
            if definitivo or time.monotonic() >= limite:
                espera = "" if definitivo else f" em {timeout:g} s"
                dica = "confira PG_* no .env" if definitivo else DICA_CONTAINER
                raise BancoIndisponivel(
                    f"PostgreSQL não respondeu{espera} ({descrever(engine)}): {motivo}. {dica}"
                ) from erro
            time.sleep(intervalo)


def conferir_colunas(conn: Connection) -> dict[str, str]:
    """Tabelas do modelo que já existem no banco com colunas diferentes."""
    inspetor = inspect(conn)
    divergencias = {}
    for nome, tabela in Base.metadata.tables.items():
        if not inspetor.has_table(nome):
            continue
        no_banco = {coluna["name"] for coluna in inspetor.get_columns(nome)}
        no_modelo = set(tabela.columns.keys())
        problemas = []
        if faltando := sorted(no_modelo - no_banco):
            problemas.append(f"faltam {', '.join(faltando)}")
        if sobrando := sorted(no_banco - no_modelo):
            problemas.append(f"sobram {', '.join(sobrando)}")
        if problemas:
            divergencias[nome] = "; ".join(problemas)
    return divergencias


def criar_schema(engine: Engine | None = None) -> dict[str, str]:
    """Cria o que falta (tabelas, constraints, índices e a view). Idempotente.

    Devolve ``{objeto: "criada" | "já existia"}`` (a view: "criada" | "atualizada"),
    na ordem de dependência.
    """
    engine = engine or get_engine()
    with engine.begin() as conn:
        inspetor = inspect(conn)
        existentes = {nome for nome in Base.metadata.tables if inspetor.has_table(nome)}
        view_existia = VIEW_COMERCIO in inspetor.get_view_names()
        if divergencias := conferir_colunas(conn):
            raise SchemaDivergente(divergencias)
        Base.metadata.create_all(conn)
        conn.execute(text(SQL_VW_COMERCIO))

    status = {
        tabela.name: "já existia" if tabela.name in existentes else "criada"
        for tabela in Base.metadata.sorted_tables
    }
    status[VIEW_COMERCIO] = "atualizada" if view_existia else "criada"
    return status


def resumo(engine: Engine | None = None) -> list[ResumoTabela]:
    """Linhas e constraints de cada tabela do modelo, lidas do próprio banco."""
    engine = engine or get_engine()
    with engine.connect() as conn:
        inspetor = inspect(conn)
        return [
            ResumoTabela(
                tabela=tabela.name,
                linhas=conn.execute(select(func.count()).select_from(tabela)).scalar_one(),
                pk=1 if inspetor.get_pk_constraint(tabela.name).get("name") else 0,
                fks=len(inspetor.get_foreign_keys(tabela.name)),
                checks=len(inspetor.get_check_constraints(tabela.name)),
                indices=len(inspetor.get_indexes(tabela.name)),
            )
            for tabela in Base.metadata.sorted_tables
        ]
