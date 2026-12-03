"""Gráficos do painel nos dois temas: cada figura usa o fundo, a tinta e as cores do tema pedido,
e o tema claro continua o padrão."""

import pandas as pd
import pytest

from comex import graficos
from comex.consultas import EXPORTACAO, IMPORTACAO
from comex.graficos import CLARO, TEMAS

ESCURO = TEMAS["escuro"]

SERIE = pd.DataFrame({
    "ano": [2022, 2023, 2022, 2023],
    "produto": ["soja", "soja", "milho", "milho"],
    "fob": [60e9, 67e9, 12e9, 13e9],
    "kg": [100e9, 110e9, 40e9, 55e9],
})  # fmt: skip
SAZ = pd.DataFrame({"ano": [2022, 2023, 2023], "mes": [1, 1, 2], "fob": [5e9, 6e9, 7e9]})
TOP = pd.DataFrame({"no_pais": ["China", "Espanha"], "fob": [400e9, 30e9]})
MAPA = pd.DataFrame({
    "co_pais_isoa3": ["CHN", "ESP", "ZZZ"], "no_pais": ["China", "Espanha", "Provisão"],
    "fob": [400e9, 30e9, 0],
})  # fmt: skip
EXP_IMP = pd.DataFrame({
    "ano": [2023, 2023], "fluxo": [EXPORTACAO, IMPORTACAO], "fob": [80e9, 1e9],
})  # fmt: skip
SALDO = pd.DataFrame({"produto": ["soja", "milho"], "saldo": [60e9, -1e9]})


def figuras(tema):
    return {
        "linhas": graficos.linhas_anuais(SERIE, "fob", "produto", 1e9, "US$ bi", "FOB", tema),
        "heatmap": graficos.heatmap(SAZ, (2023, 2), 1e9, "US$ bi", "Sazonalidade", tema),
        "barras": graficos.barras_horizontais(
            TOP, "no_pais", "fob", tema.cor_fluxo[EXPORTACAO], 1e9, "US$ bi", "Países", tema
        ),
        "mapa": graficos.mapa(MAPA, "Mapa", tema),
        "exp_imp": graficos.barras_exp_imp(EXP_IMP, 1e9, "US$ bi", "Exp × imp", tema),
        "saldo": graficos.barras_saldo(SALDO, 1e9, "US$ bi", "Saldo", tema),
    }


def luminancia(cor: str) -> float:
    def linear(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (linear(int(cor[i : i + 2], 16) / 255) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("tema", [CLARO, ESCURO], ids=["claro", "escuro"])
def test_cada_figura_usa_fundo_e_tinta_do_tema(tema):
    for nome, fig in figuras(tema).items():
        layout = fig.layout
        assert (layout.paper_bgcolor, layout.plot_bgcolor) == (tema.fundo, tema.fundo), nome
        assert layout.title.font.color == tema.tinta, nome
        assert layout.font.color == tema.tinta_secundaria, nome


@pytest.mark.parametrize("tema", [CLARO, ESCURO], ids=["claro", "escuro"])
def test_cores_das_series_seguem_a_entidade_no_tema(tema):
    figs = figuras(tema)
    linhas = {t.name: t.line.color for t in figs["linhas"].data}
    assert linhas == {p: tema.cor_produto[p] for p in ("soja", "milho")}
    assert {a.font.color for a in figs["linhas"].layout.annotations} == {tema.tinta}
    assert {t.name: t.marker.color for t in figs["exp_imp"].data} == tema.cor_fluxo
    assert {t.name: t.marker.color for t in figs["saldo"].data} == {
        graficos.SUPERAVIT: tema.cor_fluxo[EXPORTACAO],
        graficos.DEFICIT: tema.cor_fluxo[IMPORTACAO],
    }
    assert figs["barras"].data[0].marker.color == tema.cor_fluxo[EXPORTACAO]
    for nome in ("heatmap", "mapa"):
        assert [c for _, c in figs[nome].data[0].colorscale] == list(tema.sequencial)
    geo = figs["mapa"].layout.geo
    assert (geo.landcolor, geo.countrycolor, geo.bgcolor) == (
        tema.terra,
        tema.fronteira,
        tema.fundo,
    )


def test_valor_baixo_se_funde_com_o_fundo():
    """A rampa sequencial vai do tom mais próximo do fundo ao mais distante, nos dois temas."""
    claro = [luminancia(c) for c in CLARO.sequencial]
    escuro = [luminancia(c) for c in ESCURO.sequencial]
    assert claro == sorted(claro, reverse=True)  # fundo branco: do claro ao escuro
    assert escuro == sorted(escuro)  # fundo escuro: do escuro ao claro


def test_escuro_e_selecionado_nao_invertido():
    """Mesmas entidades nos dois temas, mas cada cor é um passo próprio para o fundo escuro."""
    assert CLARO.cor_produto.keys() == ESCURO.cor_produto.keys()
    assert CLARO.cor_fluxo.keys() == ESCURO.cor_fluxo.keys()
    assert not set(CLARO.cores.values()) & set(ESCURO.cores.values())


def test_claro_e_o_padrao():
    padrao = graficos.linhas_anuais(SERIE, "fob", "produto", 1e9, "US$ bi", "FOB")
    assert padrao.to_dict() == figuras(CLARO)["linhas"].to_dict()
    assert graficos.COR_PRODUTO is CLARO.cor_produto and graficos.COR_FLUXO is CLARO.cor_fluxo


def test_mapa_ignora_pais_sem_fob_e_marca_potencias_de_dez():
    fig = graficos.mapa(MAPA, "Mapa")
    assert list(fig.data[0].locations) == ["CHN", "ESP"]  # "ZZZ" com FOB 0 fica de fora
    assert list(fig.data[0].colorbar.ticktext) == ["US$ 100 bi"]
    assert graficos._potencia_de_dez(3) == "US$ 1 mil" and graficos._potencia_de_dez(10) == (
        "US$ 10 bi"
    )


def test_rotulos_diretos_nao_se_sobrepoem():
    assert graficos._afastar([5.0, 4.5, 60.0], folga=4) == [8.5, 4.5, 60.0]
    assert graficos._afastar([0.0], folga=4) == [2.0]  # meia folga acima do zero
