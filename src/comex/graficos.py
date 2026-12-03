"""Gráficos Plotly do painel: paleta validada por tema (claro e escuro) e estilo comum.

Cores por função, validadas com o script da skill de visualização sobre o fundo de cada tema:

- **Produto** (identidade): soja azul, milho laranja, algodão verde-água. Passam todos os pares
  em daltonismo (ΔE ≥ 12,6 no claro e 12,8 no escuro). No claro, laranja e verde-água têm
  contraste < 3:1, então as linhas levam rótulo direto e todo gráfico tem tabela ao lado.
- **Fluxo** (identidade): exportação violeta, importação vermelho (ΔE ≥ 20 em daltonismo).
  O saldo usa a cor do fluxo que domina: superávit violeta, déficit vermelho.
- **Intensidade** (heatmap e mapa): uma só matiz, azul. O valor baixo se funde com o fundo: no
  claro vai do claro ao escuro; no escuro, do escuro ao claro. O mapa usa escala logarítmica: a
  China compra ~10 vezes mais que o 2º destino e apagaria o resto do mundo.

O tema escuro não é o claro invertido: cada cor é o passo da mesma matiz escolhido para o fundo
escuro (``Tema``). A cor segue a entidade, nunca a posição: filtrar não repinta as séries.
"""

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from comex.consultas import EXPORTACAO, IMPORTACAO, MESES, formatar_dolar


@dataclass(frozen=True)
class Tema:
    nome: str
    fundo: str
    tinta: str
    tinta_secundaria: str
    grade: str
    eixo: str
    terra: str  # país sem comércio no filtro (mapa)
    fronteira: str
    cor_produto: dict[str, str]
    cor_fluxo: dict[str, str]
    sequencial: tuple[str, ...]  # do valor baixo ao alto

    @property
    def cores(self) -> dict[str, str]:
        return self.cor_produto | self.cor_fluxo

    @property
    def escala(self) -> list[list]:
        n = len(self.sequencial) - 1
        return [[i / n, c] for i, c in enumerate(self.sequencial)]


TEMAS = {
    "claro": Tema(
        nome="claro",
        fundo="#ffffff",
        tinta="#191919",
        tinta_secundaria="#666666",
        grade="#e7e7e7",
        eixo="#c2c2c2",
        terra="#efefef",
        fronteira="#ffffff",
        cor_produto={"soja": "#257de0", "milho": "#f47230", "algodão": "#00b894"},
        cor_fluxo={EXPORTACAO: "#6a4ce2", IMPORTACAO: "#ec4647"},
        sequencial=("#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"),
    ),
    # Fundo, texto e fundo secundário (terra) = os do tema escuro do Streamlit 1.68, para o gráfico
    # não virar uma caixa de outro tom. O passo mais baixo da rampa tem 2,1:1 contra o fundo.
    "escuro": Tema(
        nome="escuro",
        fundo="#171614",
        tinta="#edebe8",
        tinta_secundaria="#a9a5a0",
        grade="#303030",
        eixo="#474747",
        terra="#2d2b27",
        fronteira="#171614",
        cor_produto={"soja": "#338ced", "milho": "#e76624", "algodão": "#00a888"},
        cor_fluxo={EXPORTACAO: "#9887ef", IMPORTACAO: "#eb6263"},
        sequencial=("#0f4a96", "#1757ac", "#2370cd", "#338ced", "#6aabf1", "#9dc8f7", "#cce3fd"),
    ),
}
CLARO = TEMAS["claro"]

# Apelidos do tema claro (o padrão de todas as funções).
COR_PRODUTO, COR_FLUXO, CORES = CLARO.cor_produto, CLARO.cor_fluxo, CLARO.cores
SEQUENCIAL = list(CLARO.sequencial)
SUPERAVIT, DEFICIT = "Superávit (exp. > imp.)", "Déficit (imp. > exp.)"

FONTE = 'system-ui, -apple-system, "Segoe UI", sans-serif'
CONFIG = {"displaylogo": False, "modeBarButtonsToRemove": ["lasso2d", "select2d"]}


# --- Escalas ---


def escala_dolar(maximo: float) -> tuple[float, str]:
    """(divisor, unidade) para o eixo: US$ bi, mi ou mil."""
    maximo = 0 if maximo is None or pd.isna(maximo) else maximo
    for divisor, unidade in ((1e9, "US$ bi"), (1e6, "US$ mi"), (1e3, "US$ mil")):
        if abs(maximo) >= divisor:
            return divisor, unidade
    return 1, "US$"


def escala_peso(maximo_kg: float) -> tuple[float, str]:
    """(divisor sobre kg, unidade): milhões, milhares ou unidades de toneladas."""
    maximo_kg = 0 if maximo_kg is None or pd.isna(maximo_kg) else maximo_kg
    for divisor, unidade in ((1e9, "mi t"), (1e6, "mil t")):
        if abs(maximo_kg) >= divisor:
            return divisor, unidade
    return 1e3, "t"


# --- Estilo comum ---


def _estilo(fig: go.Figure, titulo: str, tema: Tema = CLARO, altura: int = 380) -> go.Figure:
    fig.update_layout(
        title={
            "text": titulo,
            "font": {"size": 15, "color": tema.tinta},
            # Ancorado no canto do card (não da área do gráfico, que anda com os rótulos).
            "x": 0,
            "xanchor": "left",
            "xref": "container",
            "y": 1,
            "yanchor": "top",
            "yref": "container",
            "pad": {"t": 12, "l": 8},
        },
        font={"family": FONTE, "color": tema.tinta_secundaria, "size": 12},
        paper_bgcolor=tema.fundo,
        plot_bgcolor=tema.fundo,
        height=altura,
        # Margens mínimas para os rótulos dos eixos; o automargin amplia se precisar (o tema do
        # Streamlit não liga o automargin sozinho, e sem ele os números do eixo saem cortados).
        margin={"l": 56, "r": 16, "t": 76, "b": 40},
        separators=",.",  # vírgula decimal, ponto de milhar
        legend={"orientation": "h", "yanchor": "bottom", "y": 1.0, "x": 0, "title_text": ""},
        hoverlabel={"font_family": FONTE},
        modebar={
            "bgcolor": "rgba(0,0,0,0)",
            "color": tema.tinta_secundaria,
            "activecolor": tema.tinta,
        },  # fmt: skip
    )
    fig.update_xaxes(
        gridcolor=tema.grade, linecolor=tema.eixo, zeroline=False, title_text="", automargin=True
    )
    fig.update_yaxes(
        gridcolor=tema.grade, linecolor=tema.eixo, zerolinecolor=tema.eixo, automargin=True
    )
    return fig


def _barras(fig: go.Figure) -> go.Figure:
    """Pontas arredondadas e respiro entre as barras."""
    fig.update_traces(marker_cornerradius=4, marker_line_width=0)
    fig.update_layout(bargap=0.3, bargroupgap=0.06)
    return fig


def _afastar(posicoes: list[float], folga: float) -> list[float]:
    """Posições verticais dos rótulos diretos sem sobreposição: cada um fica pelo menos ``folga``
    acima do anterior (e meia folga acima do zero, longe dos rótulos do eixo x)."""
    saida = [max(y, folga / 2) for y in posicoes]
    ordem = sorted(range(len(saida)), key=saida.__getitem__)
    for anterior, atual in zip(ordem, ordem[1:], strict=False):
        saida[atual] = max(saida[atual], saida[anterior] + folga)
    return saida


# --- Gráficos ---


def linhas_anuais(
    df: pd.DataFrame, valor: str, cor: str, divisor: float, unidade: str, titulo: str,
    tema: Tema = CLARO,
) -> go.Figure:  # fmt: skip
    """Uma linha por série (fluxo ou produto), com o nome da série no último ponto."""
    dados = df.assign(_y=df[valor] / divisor).sort_values("ano")
    fig = px.line(
        dados, x="ano", y="_y", color=cor, markers=True, color_discrete_map=tema.cores,
        category_orders={cor: [c for c in tema.cores if c in set(dados[cor])]},
    )  # fmt: skip
    fig.update_traces(
        line_width=2,
        marker_size=8,
        hovertemplate=f"%{{x}}: %{{y:,.2f}} {unidade}<extra>%{{fullData.name}}</extra>",
    )
    ultimos = dados.groupby(cor, sort=False).tail(1)
    folga = 0.07 * max(dados["_y"].max(), 0) or 1  # ~16 px numa área de ~260 px
    alturas = _afastar(list(ultimos["_y"]), folga)
    for nome, ano, y in zip(ultimos[cor], ultimos["ano"], alturas, strict=True):
        fig.add_annotation(
            x=ano, y=y, text=str(nome), showarrow=False,
            xanchor="left", xshift=10, font={"color": tema.tinta, "size": 12},
        )  # fmt: skip
    primeiro, ultimo = dados["ano"].min(), dados["ano"].max()
    fig.update_xaxes(dtick=1 if ultimo - primeiro < 10 else 2, range=[primeiro - 0.4, ultimo + 0.4])
    fig.update_yaxes(title_text=unidade, rangemode="tozero")
    _estilo(fig, titulo, tema)
    # Com uma série só, o rótulo direto basta (sem caixa de legenda); margem para os rótulos.
    fig.update_layout(margin={"r": 90}, showlegend=dados[cor].nunique() > 1)
    return fig


def heatmap(
    df: pd.DataFrame, ultimo: tuple[int, int], divisor: float, unidade: str, titulo: str,
    tema: Tema = CLARO,
) -> go.Figure:  # fmt: skip
    """Ano × mês do FOB. Mês sem dado vale 0; meses ainda não publicados ficam vazios."""
    tabela = (
        df.pivot_table(index="ano", columns="mes", values="fob", aggfunc="sum")
        .reindex(columns=range(1, 13))
        .fillna(0)
        / divisor
    )
    ano_ultimo, mes_ultimo = ultimo
    if ano_ultimo in tabela.index:
        tabela.loc[ano_ultimo, [m for m in range(1, 13) if m > mes_ultimo]] = float("nan")
    tabela = tabela.sort_index(ascending=False)  # o ano mais recente em cima
    fig = go.Figure(
        go.Heatmap(
            z=tabela.values,
            x=list(MESES),
            y=[str(a) for a in tabela.index],
            colorscale=tema.escala,
            zmin=0,
            xgap=2,
            ygap=2,
            colorbar={"title": {"text": unidade}, "thickness": 12},
            hovertemplate=f"%{{x}}/%{{y}}: %{{z:,.2f}} {unidade}<extra></extra>",
        )
    )
    _estilo(fig, titulo, tema, altura=max(260, 22 * len(tabela) + 120))
    fig.update_xaxes(showgrid=False, side="top")
    fig.update_yaxes(showgrid=False, type="category")
    fig.update_layout(margin={"t": 84})  # título + meses no eixo de cima
    return fig


def barras_horizontais(
    df: pd.DataFrame, rotulo: str, valor: str, cor: str, divisor: float, unidade: str, titulo: str,
    tema: Tema = CLARO,
) -> go.Figure:  # fmt: skip
    """Ranking: maior em cima, uma cor só (a do fluxo)."""
    dados = df.assign(_x=df[valor] / divisor).sort_values("_x")
    fig = go.Figure(
        go.Bar(
            x=dados["_x"],
            y=dados[rotulo],
            orientation="h",
            marker_color=cor,
            hovertemplate=f"%{{y}}: %{{x:,.2f}} {unidade}<extra></extra>",
        )
    )
    _estilo(fig, titulo, tema, altura=max(240, 28 * len(dados) + 84))
    fig.update_layout(margin={"t": 52})  # sem legenda: barras logo abaixo do título
    fig.update_xaxes(title_text=unidade)
    fig.update_yaxes(showgrid=False)
    return _barras(fig)


def _potencia_de_dez(expoente: int) -> str:
    """Rótulo curto da escala log: 3 → "US$ 1 mil", 10 → "US$ 10 bi"."""
    unidades = ["", " mil", " mi", " bi", " tri"]
    return f"US$ {10 ** (expoente % 3)}{unidades[expoente // 3]}"


def mapa(df: pd.DataFrame, titulo: str, tema: Tema = CLARO) -> go.Figure:
    """Coroplético por país (ISO-3), cor em escala log do FOB; o valor exato vai no tooltip e na
    tabela. País sem comércio no filtro fica na cor da terra."""
    dados = df[df["fob"] > 0]
    z = np.log10(dados["fob"].astype(float))
    inicio, fim = (float(z.min()), float(z.max())) if len(z) else (0.0, 1.0)
    fim = max(fim, inicio + 1)  # um país só: ainda assim uma escala
    passo = max(1, math.ceil((fim - inicio) / 5))
    marcas = list(range(math.ceil(inicio), math.floor(fim) + 1, passo))  # só potências de 10 reais
    fig = go.Figure(
        go.Choropleth(
            locations=dados["co_pais_isoa3"],
            z=z,
            text=dados["no_pais"],
            customdata=[formatar_dolar(v) for v in dados["fob"]],
            locationmode="ISO-3",
            colorscale=tema.escala,
            zmin=inicio,
            zmax=fim,
            marker_line_color=tema.fronteira,
            marker_line_width=0.5,
            colorbar={
                "title": {"text": "FOB (escala log)"},
                "thickness": 12,
                "tickvals": marcas,
                "ticktext": [_potencia_de_dez(m) for m in marcas],
            },
            hovertemplate="%{text}: %{customdata}<extra></extra>",
        )
    )
    fig.update_geos(
        projection_type="natural earth", showframe=False, showcoastlines=False,
        showland=True, landcolor=tema.terra, showcountries=True, countrycolor=tema.fronteira,
        showocean=False, showlakes=False, bgcolor=tema.fundo,
    )  # fmt: skip
    _estilo(fig, titulo, tema, altura=400)
    fig.update_layout(margin={"l": 0, "r": 0, "b": 0, "t": 52})
    return fig


def barras_exp_imp(
    df: pd.DataFrame, divisor: float, unidade: str, titulo: str, tema: Tema = CLARO
) -> go.Figure:
    """Exportação e importação lado a lado, por ano."""
    dados = df.assign(_y=df["fob"] / divisor)
    fig = px.bar(
        dados, x="ano", y="_y", color="fluxo", barmode="group", color_discrete_map=tema.cor_fluxo,
        category_orders={"fluxo": [EXPORTACAO, IMPORTACAO]},
    )  # fmt: skip
    fig.update_traces(
        hovertemplate=f"%{{x}}: %{{y:,.2f}} {unidade}<extra>%{{fullData.name}}</extra>"
    )
    _estilo(fig, titulo, tema)
    fig.update_xaxes(dtick=1 if dados["ano"].nunique() <= 10 else 2)
    fig.update_yaxes(title_text=unidade, rangemode="tozero")
    return _barras(fig)


def barras_saldo(
    df: pd.DataFrame, divisor: float, unidade: str, titulo: str, tema: Tema = CLARO
) -> go.Figure:
    """Saldo (exp − imp) por produto, na cor do fluxo que domina."""
    dados = df.assign(
        _y=df["saldo"] / divisor,
        resultado=[SUPERAVIT if s >= 0 else DEFICIT for s in df["saldo"]],
    )
    cores = {SUPERAVIT: tema.cor_fluxo[EXPORTACAO], DEFICIT: tema.cor_fluxo[IMPORTACAO]}
    fig = px.bar(
        dados, x="produto", y="_y", color="resultado", color_discrete_map=cores,
        category_orders={"resultado": [SUPERAVIT, DEFICIT]},
    )  # fmt: skip
    fig.update_traces(hovertemplate=f"%{{x}}: %{{y:,.2f}} {unidade}<extra></extra>")
    _estilo(fig, titulo, tema)
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(title_text=unidade, zeroline=True, zerolinewidth=1)
    _barras(fig)
    fig.update_layout(bargap=0.5)  # poucas categorias: barras mais finas
    return fig
