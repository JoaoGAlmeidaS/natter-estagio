"""docs/dicionario_dados.md acompanha o modelo: toda tabela e coluna aparece, e nada além delas."""

import re
from pathlib import Path

import pytest

from comex.db.models import SQL_VW_COMERCIO, VIEW_COMERCIO, Base

DICIONARIO = Path(__file__).resolve().parents[1] / "docs" / "dicionario_dados.md"


def _secoes() -> dict[str, set[str]]:
    """Tabela -> colunas listadas na seção dela (primeira célula de cada linha da tabela)."""
    secoes: dict[str, set[str]] = {}
    for bloco in re.split(r"^## ", DICIONARIO.read_text(encoding="utf-8"), flags=re.M)[1:]:
        titulo = bloco.splitlines()[0]
        colunas = set(re.findall(r"^\| `([a-z0-9_]+)` \|", bloco, flags=re.M))
        for tabela in re.findall(r"`([a-z_]+)`", titulo):
            secoes[tabela] = colunas
    return secoes


def _colunas_da_view() -> set[str]:
    primeiro_select = SQL_VW_COMERCIO.split("SELECT", 1)[1].split("FROM", 1)[0]
    return {item.strip().split()[-1].split(".")[-1] for item in primeiro_select.split(",")}


ESPERADO = {nome: {c.name for c in t.columns} for nome, t in Base.metadata.tables.items()}
ESPERADO[VIEW_COMERCIO] = _colunas_da_view()


def test_toda_tabela_tem_secao_e_nada_sobra():
    assert set(_secoes()) == set(ESPERADO)


@pytest.mark.parametrize("tabela", sorted(ESPERADO))
def test_colunas_da_secao_sao_as_do_modelo(tabela):
    assert _secoes()[tabela] == ESPERADO[tabela]


def test_leitura_da_view_pega_as_colunas_certas():
    assert {"fluxo", "vl_fob", "produto", "co_pais_isoa3"} <= ESPERADO[VIEW_COMERCIO]
    assert len(ESPERADO[VIEW_COMERCIO]) == 16
