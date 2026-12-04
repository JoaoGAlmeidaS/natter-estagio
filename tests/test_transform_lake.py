"""Leitura do lake via httpfs (só leitura). Pulado se o lake ou o httpfs não estiverem
disponíveis: ``docker compose up -d lake`` e ``LAKE_TARGET=local python pipeline/02_enviar_s3.py``.

Usa sempre o lake **local** (MinIO), seja qual for o ``LAKE_TARGET`` do .env: os testes não
devem ler do bucket da Natter (custo de transferência e dependência de credencial).
"""

import pytest

from comex import config, s3, transform

ANO = 2024
RAW = config.RAW_DIR


def _settings_local():
    return config.s3_settings("local")


def _lake_disponivel() -> bool:
    try:
        s3.aguardar_lake(_settings_local(), timeout=2, intervalo=0.5)
        con = transform.conectar(_settings_local())
        con.execute(f"SELECT 1 FROM glob('{transform.base_do_lake()}/dados_mestres/*')").fetchone()
        return True
    except Exception:  # sem .env, lake parado, httpfs indisponível...
        return False


pytestmark = pytest.mark.skipif(
    not _lake_disponivel(), reason="lake ou httpfs indisponível: docker compose up -d lake"
)


@pytest.fixture(scope="module")
def con():
    return transform.conectar(_settings_local())


def test_le_tabela_auxiliar_do_lake(con):
    uri = f"{transform.base_do_lake()}/dados_mestres/PAIS.csv"
    n = con.execute(f"SELECT count(*) FROM read_csv('{uri}', {transform.OPCOES_TABELAS})")
    assert n.fetchone()[0] > 200


def test_anos_disponiveis_no_lake(con):
    anos = transform.anos_disponiveis(con, transform.base_do_lake(), "exportacoes")
    assert ANO in anos and anos == sorted(anos)


@pytest.mark.skipif(
    not (RAW / "exportacoes" / f"EXP_{ANO}_MUN.csv").is_file(), reason="data/raw ausente"
)
def test_um_ano_do_lake_igual_ao_arquivo_local():
    """A transformação lendo do lake dá as mesmas linhas e somas que o CSV bruto local."""
    resultado = transform.transformar([ANO], con=transform.conectar(_settings_local()))
    for fluxo, sigla in (("exportacoes", "EXP"), ("importacoes", "IMP")):
        lake = resultado.con.execute(
            f"SELECT count(*), sum(kg_liquido), sum(vl_fob) FROM {transform.TABELA_FATO[fluxo]}"
        ).fetchone()
        local = (RAW / fluxo / f"{sigla}_{ANO}_MUN.csv").as_posix()
        esperado = resultado.con.execute(f"""
            SELECT count(*), sum(CAST(KG_LIQUIDO AS BIGINT)), sum(CAST(VL_FOB AS BIGINT))
            FROM read_csv('{local}', {transform.OPCOES_CSV})
            WHERE SH4 IN (SELECT co_sh4 FROM produtos)
        """).fetchone()
        assert lake == esperado, fluxo
        assert lake[0] > 0
