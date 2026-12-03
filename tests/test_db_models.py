"""Modelo relacional e engine sem banco: estrutura, DDL gerado e tratamento de erros."""

from types import SimpleNamespace

import pytest
from sqlalchemy import CheckConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.schema import CreateTable

from comex.db import engine as modulo_engine
from comex.db.__main__ import main
from comex.db.engine import BancoIndisponivel, SchemaDivergente, aguardar_banco
from comex.db.models import (
    SQL_VW_COMERCIO,
    Base,
    DimNcm,
    FatoExportacao,
    FatoImportacao,
)
from comex.produtos import PRODUTOS

DIALETO = postgresql.dialect()
TABELAS = {
    "dim_ncm",
    "dim_municipios",
    "dim_paises",
    "fato_exportacoes",
    "fato_importacoes",
    "etl_execucoes",
}
FATOS = (FatoExportacao.__table__, FatoImportacao.__table__)


def _ddl(tabela) -> str:
    return str(CreateTable(tabela).compile(dialect=DIALETO))


def _checks(tabela) -> dict[str, str]:
    return {c.name: str(c.sqltext) for c in tabela.constraints if isinstance(c, CheckConstraint)}


def test_tabelas_do_modelo():
    assert set(Base.metadata.tables) == TABELAS


@pytest.mark.parametrize(
    ("tabela", "pk"),
    [
        ("dim_ncm", ["co_sh4"]),
        ("dim_municipios", ["co_mun"]),
        ("dim_paises", ["co_pais"]),
        ("fato_exportacoes", ["ano", "mes", "co_sh4", "co_pais", "co_mun"]),
        ("fato_importacoes", ["ano", "mes", "co_sh4", "co_pais", "co_mun"]),
        ("etl_execucoes", ["id"]),
    ],
)
def test_chaves_primarias(tabela, pk):
    assert [c.name for c in Base.metadata.tables[tabela].primary_key.columns] == pk


@pytest.mark.parametrize("fato", FATOS, ids=lambda t: t.name)
def test_fato_aponta_para_as_tres_dimensoes(fato):
    destinos = {fk.parent.name: fk.column.table.name for fk in fato.foreign_keys}
    assert destinos == {
        "co_sh4": "dim_ncm",
        "co_pais": "dim_paises",
        "co_mun": "dim_municipios",
    }


def test_fatos_tem_a_mesma_estrutura():
    def assinatura(tabela):
        return [(c.name, c.type.compile(dialect=DIALETO), c.nullable) for c in tabela.columns]

    exp, imp = FATOS
    assert assinatura(exp) == assinatura(imp)
    sem_prefixo = [{n.removeprefix(f"ck_{t.name}_") for n in _checks(t)} for t in FATOS]
    assert (
        sem_prefixo[0]
        == sem_prefixo[1]
        == {
            "ano_minimo",
            "mes_valido",
            "kg_nao_negativo",
            "fob_nao_negativo",
        }
    )


@pytest.mark.parametrize("fato", FATOS, ids=lambda t: t.name)
def test_ddl_dos_fatos(fato):
    ddl = _ddl(fato)
    assert "co_sh4 CHAR(4) NOT NULL" in ddl
    assert "vl_fob BIGINT NOT NULL" in ddl
    assert "kg_liquido BIGINT NOT NULL" in ddl
    assert "carregado_em TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL" in ddl
    nome = fato.name
    assert f"CONSTRAINT pk_{nome} PRIMARY KEY (ano, mes, co_sh4, co_pais, co_mun)" in ddl
    for check in ("ano >= 1997", "mes BETWEEN 1 AND 12", "kg_liquido >= 0", "vl_fob >= 0"):
        assert check in ddl
    assert {i.name for i in fato.indexes} == {
        f"ix_{nome}_co_sh4_ano",
        f"ix_{nome}_co_mun",
        f"ix_{nome}_co_pais",
    }


def test_checks_tem_nome_previsivel():
    for tabela in Base.metadata.tables.values():
        for nome in _checks(tabela):
            assert nome.startswith(f"ck_{tabela.name}_")


def test_dim_ncm_produto_vem_de_produtos_py():
    checks = _checks(DimNcm.__table__)
    for produto in PRODUTOS:
        assert f"'{produto}'" in checks["ck_dim_ncm_produto_valido"]
    assert "selecionado = (produto IS NOT NULL)" in checks.values()
    assert "co_sh4 CHAR(4) NOT NULL" in _ddl(DimNcm.__table__)


def test_view_liga_fatos_e_dimensoes_sem_asterisco():
    assert SQL_VW_COMERCIO.startswith("CREATE OR REPLACE VIEW vw_comercio AS")
    assert SQL_VW_COMERCIO.count("UNION ALL") == 1
    for tabela in TABELAS - {"etl_execucoes"}:
        assert tabela in SQL_VW_COMERCIO
    assert "f.*" not in SQL_VW_COMERCIO
    assert "'Exportação'" in SQL_VW_COMERCIO and "'Importação'" in SQL_VW_COMERCIO


# --- engine sem banco ---


class _ConexaoFalsa:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, *_):
        return None


class _EngineFalso:
    """Engine cujo connect() falha ``falhas`` vezes com a mensagem dada."""

    def __init__(self, falhas: int, mensagem: str = "connection refused") -> None:
        self.falhas = falhas
        self.mensagem = mensagem
        self.tentativas = 0
        self.url = SimpleNamespace(render_as_string=lambda hide_password: "postgresql://u:***@h/db")

    def connect(self):
        self.tentativas += 1
        if self.tentativas <= self.falhas:
            raise OperationalError("SELECT 1", {}, Exception(self.mensagem))
        return _ConexaoFalsa()


def test_aguardar_banco_tenta_ate_responder(monkeypatch):
    monkeypatch.setattr(modulo_engine.time, "sleep", lambda _: None)
    engine = _EngineFalso(falhas=2)
    aguardar_banco(engine, timeout=60, intervalo=0)
    assert engine.tentativas == 3


def test_aguardar_banco_desiste_no_timeout(monkeypatch):
    monkeypatch.setattr(modulo_engine.time, "sleep", lambda _: None)
    with pytest.raises(BancoIndisponivel, match="docker compose up -d postgres") as erro:
        aguardar_banco(_EngineFalso(falhas=10**6), timeout=0, intervalo=0)
    assert "***" in str(erro.value)


def test_aguardar_banco_nao_insiste_em_senha_errada(monkeypatch):
    monkeypatch.setattr(modulo_engine.time, "sleep", lambda _: pytest.fail("não devia esperar"))
    engine = _EngineFalso(falhas=10**6, mensagem='password authentication failed for "comex"')
    with pytest.raises(BancoIndisponivel, match="PG_"):
        aguardar_banco(engine, timeout=60, intervalo=0)
    assert engine.tentativas == 1


def test_schema_divergente_lista_os_problemas():
    erro = SchemaDivergente({"dim_paises": "faltam no_pais_ing"})
    assert "dim_paises: faltam no_pais_ing" in str(erro)


# --- python -m comex.db sem banco ---


def test_main_falha_sem_configuracao(monkeypatch, capsys):
    from comex import config

    def invalida(*_):
        raise config.ConfigError(["PG_HOST não está definida"])

    monkeypatch.setattr(config, "validar", invalida)
    assert main([]) == 1
    assert "PG_HOST" in capsys.readouterr().err


def test_main_falha_com_banco_fora(monkeypatch, capsys):
    import comex.db.__main__ as cli

    monkeypatch.setattr(cli.config, "validar", lambda *_: None)
    monkeypatch.setattr(cli, "get_engine", lambda: _EngineFalso(falhas=0))
    monkeypatch.setattr(cli, "descrever", lambda _: "postgresql://u:***@h/db")

    def fora(*_, **__):
        raise BancoIndisponivel("PostgreSQL não respondeu")

    monkeypatch.setattr(cli, "aguardar_banco", fora)
    assert main(["--timeout", "0"]) == 1
    saida = capsys.readouterr()
    assert "ERRO: PostgreSQL não respondeu" in saida.err
    assert "***" in saida.out
