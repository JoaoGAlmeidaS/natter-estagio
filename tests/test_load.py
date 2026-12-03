"""Carga no PostgreSQL real (schema temporário ``teste_*``) a partir do mini-lake em disco."""

import importlib.util
import itertools
from pathlib import Path

import pytest
from mini_lake import EXP_2023, IMP_2023, PAIS, montar_lake
from pg_temporario import MOTIVO_PULO, pg_disponivel, schema_temporario
from sqlalchemy import select, text

from comex import config, load, transform
from comex.config import S3Settings
from comex.db.models import EtlExecucao

_SCRIPT = Path(__file__).resolve().parents[1] / "pipeline" / "03_transformar_carregar.py"
_spec = importlib.util.spec_from_file_location("transformar_carregar", _SCRIPT)
script03 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script03)

COLUNAS_FATO = "ano, mes, co_sh4, co_pais, co_mun, sg_uf_mun, kg_liquido, vl_fob"
EXP_2022 = [("2022", "07", "1201", "160", "MT", "5107925", "2000", "900")]
IMP_2022 = [("2022", "08", "1507", "249", "SP", "3550308", "40", "25")]


def carregar(engine, base, anos=(2023,), fluxos=transform.FLUXOS):
    return load.executar_carga(
        anos, fluxos, engine=engine, base=base, con=transform.conectar(lake=False)
    )


def linhas(engine, sql):
    with engine.connect() as c:
        return c.execute(text(sql)).all()


def estado(engine):
    """Tudo o que a carga grava, menos os carimbos de horário."""
    return {
        t: linhas(engine, f"SELECT {COLUNAS_FATO} FROM {t} ORDER BY {COLUNAS_FATO}")
        for t in ("fato_exportacoes", "fato_importacoes")
    } | {
        d: linhas(engine, f"SELECT * FROM {d} ORDER BY 1")
        for d in ("dim_ncm", "dim_municipios", "dim_paises")
    }


def ultima_execucao(engine):
    with engine.connect() as c:
        tabela = EtlExecucao.__table__
        return c.execute(select(tabela).order_by(tabela.c.id.desc()).limit(1)).one()


@pytest.fixture
def banco(pg_admin):
    with schema_temporario(pg_admin) as eng:
        yield eng


# --- Funções puras (sem banco) ---


@pytest.mark.parametrize(
    ("anos", "esperado"),
    [([2010, 2011, 2012], "2010-2012"), ([2015], "2015"), ([2013, 2010, 2011], "2010-2011, 2013"),
     ([], "")],
)  # fmt: skip
def test_faixas(anos, esperado):
    assert load.faixas(anos) == esperado


def test_descrever_anos():
    iguais = {"exportacoes": [2010, 2011], "importacoes": [2010, 2011]}
    assert load.descrever_anos(iguais) == "2010-2011 (exportacoes, importacoes)"
    diferentes = {"exportacoes": [2010], "importacoes": [2011]}
    assert load.descrever_anos(diferentes) == "exportacoes 2010; importacoes 2011"


def test_sem_segredos_mascara_chaves_do_env(monkeypatch):
    falso = S3Settings("local", "http://x", "CHAVE-ID-123", "NAO-VAZAR-123", "tok-999", "x")
    monkeypatch.setattr(config, "s3_settings", lambda: falso)
    texto = load.sem_segredos("falhou com NAO-VAZAR-123 e CHAVE-ID-123 (tok-999)")
    assert texto == "falhou com *** e *** (***)"


# --- Carga (PostgreSQL) ---

pg = pytest.mark.skipif(not pg_disponivel(), reason=MOTIVO_PULO)


@pg
def test_carga_confere_com_o_duckdb_e_registra_a_execucao(banco, tmp_path):
    base = montar_lake(tmp_path)
    resumo = carregar(banco, base)

    assert load.totais_no_banco(banco) == resumo.transformacao.totais
    assert resumo.inseridas("exportacoes") == 4 and resumo.inseridas("importacoes") == 1
    for dim, n in resumo.transformacao.dimensoes.items():
        assert linhas(banco, f"SELECT count(*) FROM {dim}") == [(n,)]
    # Os órfãos chegam ao banco como membros NÃO IDENTIFICADO: as FKs aceitam os fatos.
    assert linhas(banco, "SELECT no_pais FROM dim_paises WHERE co_pais = 999") == [
        ("NÃO IDENTIFICADO (cód. 999)",)
    ]
    assert linhas(banco, "SELECT count(*) FROM vw_comercio") == [(5,)]

    execucao = ultima_execucao(banco)
    assert execucao.id == resumo.execucao_id
    assert (execucao.status, execucao.linhas_exp, execucao.linhas_imp) == ("sucesso", 4, 1)
    assert execucao.anos == "2023 (exportacoes, importacoes)"
    assert execucao.origem == base and execucao.finalizado_em is not None


@pg
def test_reexecutar_da_o_mesmo_estado(banco, tmp_path):
    base = montar_lake(tmp_path)
    carregar(banco, base)
    antes = estado(banco)

    segunda = carregar(banco, base)

    assert estado(banco) == antes
    assert all(d.inseridas == 0 and d.atualizadas == 0 for d in segunda.dimensoes)
    assert [(c.apagadas, c.inseridas) for c in segunda.fatos] == [(4, 4), (1, 1)]
    assert linhas(banco, "SELECT status, count(*) FROM etl_execucoes GROUP BY 1") == [
        ("sucesso", 2)
    ]


@pg
def test_revisao_de_um_ano_substitui_so_aquele_ano(banco, tmp_path):
    exp, imp = [*EXP_2022, *EXP_2023], [*IMP_2022, *IMP_2023]
    anos = {"anos_exp": (2022, 2023), "anos_imp": (2022, 2023)}
    carregar(banco, montar_lake(tmp_path / "v1", exp=exp, imp=imp, **anos), anos=(2022, 2023))
    sql_2022 = "SELECT *, carregado_em FROM fato_exportacoes WHERE ano = 2022"
    ano_2022 = linhas(banco, sql_2022)

    # O MDIC revisa 2023: a soja de janeiro passa de 500 para 777.
    revisado = [
        (*linha[:7], "777") if linha[:3] == ("2023", "01", "1201") and linha[6] == "1000" else linha
        for linha in exp
    ]
    base_v2 = montar_lake(tmp_path / "v2", exp=revisado, imp=imp, **anos)
    carregar(banco, base_v2, anos=(2023,))

    sql = "SELECT vl_fob FROM fato_exportacoes WHERE ano = 2023 AND co_sh4 = '1201'"
    assert linhas(banco, sql) == [(777 + 5,)]  # a chave duplicada continua somada
    assert linhas(banco, sql_2022) == ano_2022  # nem regravado (mesmo carregado_em)
    assert ultima_execucao(banco).anos == "2023 (exportacoes, importacoes)"


@pg
def test_falha_no_meio_do_ano_desfaz_so_aquele_ano(banco, tmp_path, monkeypatch):
    base = montar_lake(tmp_path)
    carregar(banco, base)
    antes = estado(banco)
    original = load._lotes

    def falha_depois_do_primeiro_lote(*args, **kwargs):
        lotes = original(*args, **kwargs)
        yield from itertools.islice(lotes, 1)  # DELETE e o 1º INSERT já rodaram
        if "fato_" in args[1]:
            raise RuntimeError("falha simulada no meio do ano")
        yield from lotes

    monkeypatch.setattr(load, "_lotes", falha_depois_do_primeiro_lote)
    with pytest.raises(RuntimeError, match="falha simulada"):
        carregar(banco, base)

    assert estado(banco) == antes  # rollback: o ano antigo continua inteiro
    execucao = ultima_execucao(banco)
    assert execucao.status == "erro" and execucao.finalizado_em is not None
    assert execucao.mensagem == "RuntimeError: falha simulada no meio do ano"


@pg
def test_upsert_atualiza_nome_e_nao_apaga_codigo(banco, tmp_path):
    carregar(banco, montar_lake(tmp_path / "v1"))
    # Nova tabela mestre: China renomeada e o código 000 (não usado nos fatos) removido.
    novo = [(c, n3, a3, "China (novo nome)" if c == "160" else nome, *resto)
            for c, n3, a3, nome, *resto in PAIS if c != "000"]  # fmt: skip
    resumo = carregar(banco, montar_lake(tmp_path / "v2", pais=novo))

    paises = {d.tabela: d for d in resumo.dimensoes}["dim_paises"]
    assert (paises.inseridas, paises.atualizadas) == (0, 1)
    assert linhas(banco, "SELECT no_pais FROM dim_paises WHERE co_pais = 160") == [
        ("China (novo nome)",)
    ]
    assert linhas(banco, "SELECT count(*) FROM dim_paises WHERE co_pais = 0") == [(1,)]


# --- pipeline/03_transformar_carregar.py ---


def _preparar_script(monkeypatch, engine, base):
    conectar = transform.conectar
    monkeypatch.setattr(config, "validar", lambda *_: None)
    monkeypatch.setattr(script03, "get_engine", lambda: engine)
    monkeypatch.setattr(script03.s3, "descrever_alvo", lambda: "alvo=local")
    monkeypatch.setattr(script03.s3, "aguardar_lake", lambda **_: None)
    monkeypatch.setattr(transform, "base_do_lake", lambda: base)
    monkeypatch.setattr(transform, "conectar", lambda *a, **k: conectar(lake=False))
    monkeypatch.setattr(load, "_origem", lambda _: "alvo=local (teste)")


@pg
def test_script_03_carrega_e_confere(banco, tmp_path, monkeypatch, capsys):
    _preparar_script(monkeypatch, banco, montar_lake(tmp_path))
    assert script03.main(["--anos", "2023"]) == 0
    saida = capsys.readouterr().out
    assert "Banco x DuckDB (linhas, KG e FOB por fluxo e ano): conferem" in saida
    assert "TOTAL exportacoes" in saida and "inalterada(s)" in saida


@pg
def test_script_03_erro_nao_mostra_segredo(banco, tmp_path, monkeypatch, capsys):
    _preparar_script(monkeypatch, banco, montar_lake(tmp_path))
    falso = S3Settings("local", "http://x", "chave", "NAO-VAZAR-123", None, "x")
    monkeypatch.setattr(config, "s3_settings", lambda: falso)

    def falha(*_, **__):
        raise transform.ErroTransformacao("lake recusou NAO-VAZAR-123")

    monkeypatch.setattr(transform, "transformar", falha)
    assert script03.main(["--anos", "2023"]) == 1
    erro = capsys.readouterr().err
    assert "ERRO: lake recusou ***" in erro and "NAO-VAZAR-123" not in erro
    assert ultima_execucao(banco).mensagem == "ErroTransformacao: lake recusou ***"
