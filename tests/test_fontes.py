import pytest

from comex.fontes import (
    BASE_MUN,
    BASE_TAB,
    COLUNAS_CONFERENCIA,
    COLUNAS_MUN,
    arquivos_mestres,
    arquivos_mun,
    chave_lake,
    url_mun,
)


def test_url_mun():
    assert url_mun("exportacoes", 2010) == f"{BASE_MUN}/EXP_2010_MUN.csv"
    assert url_mun("importacoes", 2026) == f"{BASE_MUN}/IMP_2026_MUN.csv"
    assert BASE_MUN.startswith("https://balanca.mdic.gov.br/")  # não o domínio antigo


def test_fluxo_invalido():
    with pytest.raises(ValueError, match="fluxo desconhecido"):
        url_mun("exportacao", 2010)


def test_arquivos_mun_destinos_e_layout():
    arquivos = arquivos_mun(["exportacoes", "importacoes"], range(2010, 2012))
    assert [a.destino_relativo for a in arquivos] == [
        "exportacoes/EXP_2010_MUN.csv",
        "exportacoes/EXP_2011_MUN.csv",
        "importacoes/IMP_2010_MUN.csv",
        "importacoes/IMP_2011_MUN.csv",
    ]
    assert all(a.colunas == COLUNAS_MUN for a in arquivos)
    assert [(a.fluxo, a.ano) for a in arquivos][-1] == ("importacoes", 2011)


def test_arquivos_mestres():
    arquivos = {a.destino_relativo: a for a in arquivos_mestres()}
    assert set(arquivos) == {
        "dados_mestres/NCM_SH.csv",
        "dados_mestres/UF_MUN.csv",
        "dados_mestres/PAIS.csv",
        "dados_mestres/UF.csv",
        "conferencia/EXP_TOTAIS_CONFERENCIA_MUN.csv",
        "conferencia/IMP_TOTAIS_CONFERENCIA_MUN.csv",
    }
    assert arquivos["dados_mestres/PAIS.csv"].url == f"{BASE_TAB}/PAIS.csv"
    conferencia = arquivos["conferencia/IMP_TOTAIS_CONFERENCIA_MUN.csv"]
    assert conferencia.url == f"{BASE_MUN}/IMP_TOTAIS_CONFERENCIA_MUN.csv"
    assert conferencia.fluxo == "importacoes"
    assert conferencia.colunas == COLUNAS_CONFERENCIA


def test_chave_lake_particiona_so_os_fluxos():
    assert arquivos_mun(["exportacoes"], [2010])[0].chave_lake == (
        "exportacoes/ano=2010/EXP_2010_MUN.csv"
    )
    assert chave_lake("importacoes", "IMP_2026_MUN.csv", 2026) == (
        "importacoes/ano=2026/IMP_2026_MUN.csv"
    )
    chaves = {a.chave_lake for a in arquivos_mestres()}
    assert "dados_mestres/NCM_SH.csv" in chaves
    assert "conferencia/EXP_TOTAIS_CONFERENCIA_MUN.csv" in chaves


@pytest.mark.parametrize(
    ("categoria", "ano"), [("exportacoes", None), ("outra", 2010), ("_manifest", None)]
)
def test_chave_lake_invalida(categoria, ano):
    with pytest.raises(ValueError):
        chave_lake(categoria, "X.csv", ano)
