"""Esquema contra o PostgreSQL real, em schemas temporários próprios (o ``public`` não é tocado).

- ``esquema`` (um por módulo): tabelas criadas uma vez e dimensões mínimas gravadas.
- ``conn``: cada teste roda numa transação desfeita no fim; os casos que esperam erro usam
  SAVEPOINT (``begin_nested``), então uma recusa não contamina o resto do teste.
- ``vazio``: schema novo, para os testes do próprio ``criar_schema``.

Pulado se o banco do .env não responder: ``docker compose up -d postgres``.
"""

import uuid
from contextlib import contextmanager

import pytest
from sqlalchemy import create_engine, insert, inspect, select, text
from sqlalchemy.exc import IntegrityError

from comex import config
from comex.db.engine import SchemaDivergente, conferir_colunas, criar_schema, resumo
from comex.db.models import (
    VIEW_COMERCIO,
    Base,
    DimMunicipio,
    DimNcm,
    DimPais,
    EtlExecucao,
    FatoExportacao,
    FatoImportacao,
)

PREFIXO_SCHEMA = "teste_"


def _pg_disponivel() -> bool:
    try:
        engine = create_engine(config.PG_URL, connect_args={"connect_timeout": 3})
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        engine.dispose()
        return True
    except Exception:  # sem .env, container parado, senha errada...
        return False


pytestmark = pytest.mark.skipif(
    not _pg_disponivel(), reason="PostgreSQL indisponível: docker compose up -d postgres"
)


@pytest.fixture(scope="module")
def admin():
    eng = create_engine(config.PG_URL)
    yield eng
    eng.dispose()


@contextmanager
def _schema_temporario(admin):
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


@pytest.fixture
def vazio(admin):
    with _schema_temporario(admin) as eng:
        yield eng


@pytest.fixture(scope="module")
def esquema(admin):
    with _schema_temporario(admin) as eng:
        criar_schema(eng)
        with eng.begin() as c:
            # executemany exige as mesmas chaves em todas as linhas
            c.execute(
                insert(DimNcm),
                [
                    dict(co_sh4="1201", no_sh4_por="Soja, mesmo triturada", co_sh2="12",
                         produto="soja", categoria="grão", selecionado=True),
                    dict(co_sh4="0201", no_sh4_por="Carnes de bovino, frescas", co_sh2="02",
                         produto=None, categoria=None, selecionado=False),
                ],
            )  # fmt: skip
            c.execute(
                insert(DimMunicipio),
                [
                    dict(co_mun=5107925, no_mun="SORRISO", sg_uf="MT"),
                    dict(co_mun=9999999, no_mun="NAO DECLARADO", sg_uf="ND"),
                ],
            )
            c.execute(
                insert(DimPais),
                [
                    dict(co_pais=160, co_pais_isoa3="CHN", no_pais="China"),
                    dict(co_pais=249, co_pais_isoa3="USA", no_pais="Estados Unidos"),
                ],
            )
        yield eng


@pytest.fixture
def conn(esquema):
    with esquema.connect() as c:
        transacao = c.begin()
        try:
            yield c
        finally:
            transacao.rollback()


def _recusado(conn, modelo, linha) -> None:
    with pytest.raises(IntegrityError), conn.begin_nested():
        conn.execute(insert(modelo), [linha])


FATO_VALIDO = dict(
    ano=2024, mes=3, co_sh4="1201", co_pais=160, co_mun=5107925, sg_uf_mun="MT",
    kg_liquido=1_000_000, vl_fob=400_000,
)  # fmt: skip


# --- criar_schema ---


def test_criar_schema_cria_tudo_e_e_idempotente(vazio):
    primeira = criar_schema(vazio)
    assert set(primeira) == set(Base.metadata.tables) | {VIEW_COMERCIO}
    assert set(primeira.values()) == {"criada"}

    segunda = criar_schema(vazio)
    assert {v for k, v in segunda.items() if k != VIEW_COMERCIO} == {"já existia"}
    assert segunda[VIEW_COMERCIO] == "atualizada"

    with vazio.connect() as c:
        inspetor = inspect(c)
        assert set(Base.metadata.tables) <= set(inspetor.get_table_names())
        assert VIEW_COMERCIO in inspetor.get_view_names()
        assert conferir_colunas(c) == {}


def test_coluna_removida_e_detectada(vazio):
    criar_schema(vazio)
    with vazio.begin() as c:
        c.execute(text("ALTER TABLE dim_paises DROP COLUMN no_pais_ing"))
    with pytest.raises(SchemaDivergente, match="dim_paises: faltam no_pais_ing"):
        criar_schema(vazio)


def test_resumo_le_as_constraints_do_banco(esquema):
    tabelas = {t.tabela: t for t in resumo(esquema)}
    fato = tabelas["fato_exportacoes"]
    assert (fato.linhas, fato.pk, fato.fks, fato.checks, fato.indices) == (0, 1, 3, 4, 3)
    assert tabelas["dim_ncm"].checks == 5
    assert tabelas["dim_ncm"].linhas == 2


# --- fatos ---


def test_fato_valido_entra_e_aparece_na_view(conn):
    conn.execute(insert(FatoExportacao), [FATO_VALIDO])
    conn.execute(
        insert(FatoImportacao),
        [FATO_VALIDO | dict(co_pais=249, co_mun=9999999, sg_uf_mun="ND", vl_fob=50)],
    )
    linhas = conn.execute(
        text(f"SELECT fluxo, produto, no_mun, no_pais, vl_fob FROM {VIEW_COMERCIO} ORDER BY 1")
    ).all()
    assert [tuple(r) for r in linhas] == [
        ("Exportação", "soja", "SORRISO", "China", 400_000),
        ("Importação", "soja", "NAO DECLARADO", "Estados Unidos", 50),
    ]
    assert conn.execute(select(FatoExportacao.carregado_em)).scalar_one() is not None


@pytest.mark.parametrize(
    "alteracao",
    [
        dict(mes=13),
        dict(mes=0),
        dict(ano=1996),
        dict(vl_fob=-1),
        dict(kg_liquido=-1),
        dict(co_sh4="9999"),  # FK: SH4 inexistente
        dict(co_pais=1),  # FK: país inexistente
        dict(co_mun=1234567),  # FK: município inexistente
    ],
    ids=lambda a: "-".join(f"{k}={v}" for k, v in a.items()),
)
@pytest.mark.parametrize("modelo", [FatoExportacao, FatoImportacao], ids=["exp", "imp"])
def test_fato_invalido_e_recusado(conn, modelo, alteracao):
    _recusado(conn, modelo, FATO_VALIDO | alteracao)


def test_chave_natural_nao_duplica(conn):
    conn.execute(insert(FatoExportacao), [FATO_VALIDO])
    _recusado(conn, FatoExportacao, FATO_VALIDO | dict(vl_fob=1))


# --- dimensões e log ---


@pytest.mark.parametrize(
    "linha",
    [
        dict(co_sh4="1005", no_sh4_por="Milho", co_sh2="10", selecionado=True),  # sem produto
        dict(co_sh4="1005", no_sh4_por="Milho", co_sh2="10", produto="milho", categoria="grão"),
        dict(co_sh4="1006", no_sh4_por="Arroz", co_sh2="10", produto="arroz", categoria="grão",
             selecionado=True),
        dict(co_sh4="1005", no_sh4_por="Milho", co_sh2="10", produto="milho", selecionado=True),
        dict(co_sh4="10a5", no_sh4_por="Milho", co_sh2="10"),
        dict(co_sh4="1005", no_sh4_por="Milho", co_sh2="12"),  # SH2 não é prefixo do SH4
    ],
    ids=["selecionado-sem-produto", "produto-nao-selecionado", "produto-fora-da-lista",
         "produto-sem-categoria", "sh4-com-letra", "sh2-incoerente"],
)  # fmt: skip
def test_dim_ncm_incoerente_e_recusada(conn, linha):
    _recusado(conn, DimNcm, linha)


@pytest.mark.parametrize(
    ("modelo", "linha"),
    [
        (DimMunicipio, dict(co_mun=123, no_mun="CURTO", sg_uf="SP")),
        (DimMunicipio, dict(co_mun=3550308, no_mun="SAO PAULO", sg_uf="sp")),
        (DimPais, dict(co_pais=1000, no_pais="Fora da faixa")),
    ],
    ids=["co_mun-curto", "uf-minuscula", "pais-4-digitos"],
)
def test_dimensoes_recusam_codigo_invalido(conn, modelo, linha):
    _recusado(conn, modelo, linha)


def test_etl_execucoes_defaults_e_status(conn):
    execucao = conn.execute(
        insert(EtlExecucao).returning(EtlExecucao.status, EtlExecucao.iniciado_em),
        [dict(anos="2024", origem="local s3://natter-estagio/teste_comex/")],
    ).one()
    assert execucao.status == "executando" and execucao.iniciado_em is not None
    _recusado(conn, EtlExecucao, dict(status="talvez"))
