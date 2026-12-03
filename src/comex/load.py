"""Etapa 03 (parte D): carga idempotente no PostgreSQL.

Estratégia de reexecução (README, seção "Carga"):

1. ``criar_schema()``: ``create_all`` só cria o que não existe.
2. Dimensões: ``INSERT ... ON CONFLICT (pk) DO UPDATE`` (upsert). Reexecutar atualiza nomes,
   não duplica; linha idêntica nem é regravada.
3. Fatos: para cada fluxo e cada ano processado, numa única transação, ``DELETE`` do ano e
   ``INSERT`` do ano inteiro em lotes de 10.000. Se algo falhar, rollback: o banco nunca fica
   com ano pela metade, e os anos fora do pedido não são tocados.
4. A execução é registrada em ``etl_execucoes`` (status, anos, origem e linhas).

Rodar 1 ou 10 vezes dá o mesmo estado; uma revisão do MDIC num ano entra na próxima carga
desse ano. Comando: ``python pipeline/03_transformar_carregar.py``.
"""

import contextlib
import logging
import time
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field

import duckdb
from sqlalchemy import Engine, Table, delete, func, insert, literal_column, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from comex import config, transform
from comex.db.engine import criar_schema, get_engine
from comex.db.models import (
    DimMunicipio,
    DimNcm,
    DimPais,
    EtlExecucao,
    FatoExportacao,
    FatoImportacao,
)
from comex.transform import FLUXOS, TotalAno

log = logging.getLogger(__name__)

LOTE = 10_000
TAMANHO_MENSAGEM = 2000
# Ordem de carga: dimensões antes dos fatos (FKs).
DIMENSOES: dict[str, Table] = {
    m.__tablename__: m.__table__ for m in (DimNcm, DimMunicipio, DimPais)
}
FATOS: dict[str, Table] = {
    "exportacoes": FatoExportacao.__table__,
    "importacoes": FatoImportacao.__table__,
}
COLUNA_LINHAS = {"exportacoes": "linhas_exp", "importacoes": "linhas_imp"}


@dataclass(frozen=True)
class Upsert:
    tabela: str
    inseridas: int
    atualizadas: int
    inalteradas: int


@dataclass(frozen=True)
class CargaAno:
    fluxo: str
    ano: int
    apagadas: int
    inseridas: int


@dataclass
class ResumoCarga:
    execucao_id: int
    transformacao: transform.Resumo
    dimensoes: list[Upsert] = field(default_factory=list)
    fatos: list[CargaAno] = field(default_factory=list)
    segundos: float = 0.0

    def inseridas(self, fluxo: str) -> int:
        return sum(c.inseridas for c in self.fatos if c.fluxo == fluxo)


# --- Utilitários ---


def faixas(anos: Iterable[int]) -> str:
    """``[2010, ..., 2026]`` -> ``"2010-2026"``; ``[2010, 2012, 2013]`` -> ``"2010, 2012-2013"``."""
    ordenados = sorted(set(anos))
    partes: list[str] = []
    inicio = anterior = None
    for ano in [*ordenados, None]:
        if anterior is not None and ano == anterior + 1:
            anterior = ano
            continue
        if inicio is not None:
            partes.append(str(inicio) if inicio == anterior else f"{inicio}-{anterior}")
        inicio = anterior = ano
    return ", ".join(partes)


def descrever_anos(anos: dict[str, list[int]]) -> str:
    """``"2010-2026 (exportacoes, importacoes)"`` ou um trecho por fluxo, se diferirem."""
    textos = {fluxo: faixas(lista) for fluxo, lista in anos.items()}
    if len(set(textos.values())) == 1:
        return f"{next(iter(textos.values()))} ({', '.join(textos)})"
    return "; ".join(f"{fluxo} {texto}" for fluxo, texto in textos.items())


def sem_segredos(texto: str) -> str:
    """Troca por ``***`` qualquer chave ou senha do ``.env`` que apareça no texto.

    Os erros já são tratados na origem (ex.: o secret do DuckDB); isto é a última barreira
    antes de gravar a mensagem no banco ou mostrá-la no terminal.
    """
    valores: list[str | None] = []
    try:
        s = config.s3_settings()
        valores += [s.access_key, s.secret_key, s.session_token]
    except config.ConfigError:
        pass
    with contextlib.suppress(config.ConfigError):
        valores.append(config.pg().url.password)
    for valor in sorted({v for v in valores if v and len(v) >= 4}, key=len, reverse=True):
        texto = texto.replace(valor, "***")
    return texto


def _colunas_carga(tabela: Table) -> list[str]:
    """Colunas vindas do DuckDB (``carregado_em`` fica com o default do banco)."""
    return [c.name for c in tabela.columns if c.name != "carregado_em"]


def _lotes(
    con: duckdb.DuckDBPyConnection, sql: str, parametros: list, colunas: list[str]
) -> Iterator[list[dict]]:
    cursor = con.execute(sql, parametros)
    while linhas := cursor.fetchmany(LOTE):
        yield [dict(zip(colunas, linha, strict=True)) for linha in linhas]


# --- Dimensões (upsert) ---


def _upsert(conn, tabela: Table, linhas: list[dict]) -> tuple[int, int]:
    """Devolve (inseridas, atualizadas). Linha igual à do banco não é regravada."""
    pk = [c.name for c in tabela.primary_key.columns]
    stmt = pg_insert(tabela)
    stmt = stmt.on_conflict_do_update(
        index_elements=pk,
        set_={c: stmt.excluded[c] for c in linhas[0] if c not in pk},
        # nome da tabela constante (do modelo); compara a linha inteira
        where=text(f"({tabela.name}.*) IS DISTINCT FROM (excluded.*)"),
    ).returning(literal_column("(xmax = 0)").label("inserida"))
    # RETURNING só devolve as linhas inseridas ou atualizadas; xmax = 0 marca as inseridas.
    marcas = conn.execute(stmt, linhas).scalars().all()
    inseridas = sum(1 for m in marcas if m)
    return inseridas, len(marcas) - inseridas


def carregar_dimensoes(con: duckdb.DuckDBPyConnection, engine: Engine) -> list[Upsert]:
    """Upsert das 3 dimensões numa transação. Nunca apaga: fatos antigos dependem dos códigos."""
    resultado = []
    with engine.begin() as conn:
        for nome, tabela in DIMENSOES.items():
            colunas = _colunas_carga(tabela)
            pk = ", ".join(c.name for c in tabela.primary_key.columns)
            inseridas = atualizadas = total = 0
            for lote in _lotes(
                con, f"SELECT {', '.join(colunas)} FROM {nome} ORDER BY {pk}", [], colunas
            ):  # nomes do modelo
                i, a = _upsert(conn, tabela, lote)
                inseridas, atualizadas, total = inseridas + i, atualizadas + a, total + len(lote)
            resultado.append(Upsert(nome, inseridas, atualizadas, total - inseridas - atualizadas))
            log.info(
                "%s: %d inserida(s), %d atualizada(s), %d inalterada(s)",
                nome, inseridas, atualizadas, total - inseridas - atualizadas,
            )  # fmt: skip
    return resultado


# --- Fatos (substituição por ano) ---


def carregar_fatos(
    con: duckdb.DuckDBPyConnection, engine: Engine, fluxo: str, anos: Sequence[int]
) -> list[CargaAno]:
    """Para cada ano: DELETE do ano + INSERT em lotes, numa única transação."""
    tabela = FATOS[fluxo]
    colunas = _colunas_carga(tabela)
    sql = (
        f"SELECT {', '.join(colunas)} FROM {tabela.name} WHERE ano = ? "
        "ORDER BY mes, co_sh4, co_pais, co_mun"
    )  # nomes do modelo
    resultado = []
    for ano in anos:
        t = time.monotonic()
        with engine.begin() as conn:  # commit no fim do bloco; qualquer erro desfaz o ano
            apagadas = conn.execute(delete(tabela).where(tabela.c.ano == ano)).rowcount
            inseridas = 0
            for lote in _lotes(con, sql, [ano], colunas):
                conn.execute(insert(tabela), lote)
                inseridas += len(lote)
        resultado.append(CargaAno(fluxo, ano, apagadas, inseridas))
        log.info(
            "%s %d: %d apagada(s), %d inserida(s) em %.1f s",
            tabela.name, ano, apagadas, inseridas, time.monotonic() - t,
        )  # fmt: skip
    return resultado


# --- Registro em etl_execucoes ---


def iniciar_execucao(engine: Engine, anos: str, origem: str) -> int:
    """Linha ``executando``, já commitada: fica visível mesmo se o processo morrer."""
    with engine.begin() as conn:
        return conn.execute(
            insert(EtlExecucao).values(anos=anos, origem=origem).returning(EtlExecucao.id)
        ).scalar_one()


def finalizar_execucao(engine: Engine, execucao_id: int, status: str, **valores) -> None:
    with engine.begin() as conn:
        conn.execute(
            update(EtlExecucao)
            .where(EtlExecucao.id == execucao_id)
            .values(status=status, finalizado_em=func.now(), **valores)
        )


def _origem(base: str | None) -> str:
    if base is not None:
        return base
    return f"{config.s3_settings().alvo}: {transform.base_do_lake()}/"


# --- Orquestração ---


def executar_carga(
    anos: Iterable[int] | None = None,
    fluxos: Sequence[str] = FLUXOS,
    *,
    engine: Engine | None = None,
    base: str | None = None,
    con: duckdb.DuckDBPyConnection | None = None,
) -> ResumoCarga:
    """Schema → transformação (Fase 6) → dimensões → fatos por ano → registro da execução."""
    inicio = time.monotonic()
    engine = engine or get_engine()
    pedidos = None if anos is None else sorted(set(anos))
    criar_schema(engine)
    execucao_id = iniciar_execucao(
        engine, f"pedido: {faixas(pedidos) if pedidos else 'todos do lake'}", _origem(base)
    )
    fatos: list[CargaAno] = []
    try:
        resultado = transform.transformar(pedidos, fluxos, base=base, con=con)
        dimensoes = carregar_dimensoes(resultado.con, engine)
        for fluxo in fluxos:
            fatos += carregar_fatos(resultado.con, engine, fluxo, resultado.resumo.anos[fluxo])
    except BaseException as erro:  # Ctrl+C também fica registrado
        mensagem = f"{type(erro).__name__}: {sem_segredos(str(erro))}"
        if fatos:
            gravados = {f: [c.ano for c in fatos if c.fluxo == f] for f in fluxos}
            mensagem += (
                f" | anos já gravados: {descrever_anos({k: v for k, v in gravados.items() if v})}"
            )
        try:
            finalizar_execucao(engine, execucao_id, "erro", mensagem=mensagem[:TAMANHO_MENSAGEM])
        except Exception:  # o erro original é o que importa
            log.exception("não foi possível registrar o erro em etl_execucoes")
        raise

    resumo = ResumoCarga(execucao_id, resultado.resumo, dimensoes, fatos)
    finalizar_execucao(
        engine,
        execucao_id,
        "sucesso",
        anos=descrever_anos(resultado.resumo.anos),
        **{COLUNA_LINHAS[f]: resumo.inseridas(f) for f in fluxos},
    )
    resumo.segundos = time.monotonic() - inicio
    return resumo


def totais_no_banco(
    engine: Engine, fluxos: Sequence[str] = FLUXOS, anos: Iterable[int] | None = None
) -> list[TotalAno]:
    """Linhas, KG e FOB por fluxo e ano, lidos do PostgreSQL."""
    filtro = None if anos is None else sorted(set(anos))
    totais = []
    with engine.connect() as conn:
        for fluxo in fluxos:
            t = FATOS[fluxo]
            consulta = select(t.c.ano, func.count(), func.sum(t.c.kg_liquido), func.sum(t.c.vl_fob))
            if filtro is not None:
                consulta = consulta.where(t.c.ano.in_(filtro))
            for ano, n, kg, fob in conn.execute(consulta.group_by(t.c.ano).order_by(t.c.ano)):
                totais.append(TotalAno(fluxo, int(ano), int(n), int(kg), int(fob)))
    return totais


def imprimir_resumo(resumo: ResumoCarga, no_banco: list[TotalAno]) -> bool:
    """Imprime o que foi gravado e devolve se o banco confere com o DuckDB."""
    print("\nDimensões (upsert):")
    for d in resumo.dimensoes:
        print(
            f"  {d.tabela:<15} {d.inseridas:>6,} inserida(s) {d.atualizadas:>6,} atualizada(s) "
            f"{d.inalteradas:>6,} inalterada(s)"
        )
    print(f"\nNo PostgreSQL (anos desta carga):\n{'fluxo':<12} {'ano':>4} {'linhas':>9} "
          f"{'KG líquido':>18} {'FOB (US$)':>18}")  # fmt: skip
    for t in no_banco:
        print(f"{t.fluxo:<12} {t.ano:>4} {t.linhas:>9,} {t.kg_liquido:>18,} {t.vl_fob:>18,}")
    for fluxo in resumo.transformacao.anos:
        linhas = [t for t in no_banco if t.fluxo == fluxo]
        fob = sum(t.vl_fob for t in linhas)
        print(
            f"{'TOTAL ' + fluxo:<17} {sum(t.linhas for t in linhas):>9,} "
            f"{sum(t.kg_liquido for t in linhas):>18,} {fob:>18,}   (US$ {fob / 1e9:,.2f} bi)"
        )
    confere = sorted(no_banco, key=lambda t: (t.fluxo, t.ano)) == sorted(
        resumo.transformacao.totais, key=lambda t: (t.fluxo, t.ano)
    )
    print(
        f"\nBanco x DuckDB (linhas, KG e FOB por fluxo e ano): "
        f"{'conferem' if confere else 'DIVERGEM'}"
    )
    print(
        f"Execução #{resumo.execucao_id} registrada em etl_execucoes. "
        f"Tempo: {resumo.segundos:.1f} s."
    )
    return confere
