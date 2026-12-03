"""Painel do desafio Natter (Etapa 04): soja, milho e algodão no comércio exterior, por município.

    streamlit run app/streamlit_app.py

Lê só o PostgreSQL (``vw_comercio``), com as variáveis PG_* do .env. Todo o SQL está em
``src/comex/consultas.py`` (parâmetros vinculados) e os gráficos em ``src/comex/graficos.py``;
aqui ficam o cache e a tela.
"""

from dataclasses import replace

import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError
from streamlit import config as config_streamlit

from comex import config, consultas, graficos
from comex.consultas import EXPORTACAO, FLUXOS, IMPORTACAO, MESES_LONGOS, Filtros, Opcoes

TTL_SEGUNDOS = 600
CHAVE_TEMA = "tema_escuro"  # também é o nome do parâmetro na URL (?tema_escuro=true)
AMBOS = "Ambos"
LIMITE_TABELA = 10_000
NOTA_DOMICILIO = (
    "**Município = domicílio fiscal da empresa** exportadora ou importadora, e não onde a "
    "mercadoria foi produzida nem por onde embarcou. Cidades com sedes de tradings e portos "
    "aparecem, por isso, entre as maiores exportadoras de soja."
)
NIVEIS = {
    "anual": "Anual, por SH4",
    "municipio": "Anual, por SH4 e município",
    "detalhado": "Mensal, por SH4, município e país",
}
COLUNAS = {
    "ano": "Ano", "mes": "Mês", "fluxo": "Fluxo", "produto": "Produto", "categoria": "Categoria",
    "co_sh4": "SH4", "no_sh4_por": "Descrição do SH4", "sg_uf": "UF", "no_mun": "Município",
    "no_pais": "País", "vl_fob": "FOB (US$)", "kg_liquido": "Peso líquido (kg)",
    "fob": "FOB (US$)", "kg": "Peso líquido (kg)", "rotulo": "Nome", "municipios": "Municípios",
    "exportacao": "Exportação (US$)", "importacao": "Importação (US$)", "saldo": "Saldo (US$)",
}  # fmt: skip

st.set_page_config(page_title="Comex: soja, milho e algodão", layout="wide")


# --- Conexão e cache ---


@st.cache_resource
def engine():
    return consultas.criar_engine()


@st.cache_data(ttl=TTL_SEGUNDOS, show_spinner="Consultando o banco...")
def dados(consulta: str, *args):
    """Resultado de ``consultas.<consulta>`` com cache de 10 min (chave: nome + argumentos)."""
    return getattr(consultas, consulta)(engine(), *args)


# --- Tema ---


def seletor_de_tema() -> None:
    """Chave "Tema escuro" no topo da barra lateral, guardada na URL (``?tema_escuro=true``).

    O Streamlit não tem API pública para trocar o tema pelo código. O servidor manda o tema da
    configuração ao navegador no início de cada rerun, então a troca muda ``theme.base`` e pede um
    rerun, que já sai com o tema novo. A configuração vale para o processo inteiro: outra aba
    aberta reaplica o próprio tema na sua próxima interação. Com o painel só em localhost, para
    um usuário, é aceitável (ver docs/decisoes.md).
    """
    with st.sidebar:
        st.toggle("Tema escuro", key=CHAVE_TEMA, bind="query-params")
        # Com o ponteiro em cima, o Streamlit 1.68 clareia a trilha da chave desligada (um cinza
        # mais claro e mais transparente que o de repouso, o texto do tema a 20%). Aqui ela escurece
        # um pouco (30%), como se espera de um hover. Desligada, a página está sempre no claro.
        chave = f".st-key-{CHAVE_TEMA} label[data-hovered]:not([data-selected])"
        trilha = f"{chave} > div:first-of-type"
        st.html(f"<style>{trilha} {{ background-color: rgba(47, 45, 43, 0.3); }}</style>")
    desejado = "dark" if st.session_state[CHAVE_TEMA] else "light"
    if config_streamlit.get_option("theme.base") != desejado:
        config_streamlit.set_option("theme.base", desejado)
        st.rerun()


def tema_atual() -> graficos.Tema:
    return graficos.TEMAS["escuro" if st.session_state.get(CHAVE_TEMA) else "claro"]


# --- Componentes ---


def _config_colunas(df: pd.DataFrame) -> dict:
    config_colunas = {}
    for coluna in df.columns:
        rotulo = COLUNAS.get(coluna, coluna)
        if coluna in ("ano", "mes"):
            config_colunas[coluna] = st.column_config.NumberColumn(rotulo, format="%d")
        elif pd.api.types.is_numeric_dtype(df[coluna]):
            config_colunas[coluna] = st.column_config.NumberColumn(rotulo, format="localized")
        else:
            config_colunas[coluna] = st.column_config.TextColumn(rotulo)
    return config_colunas


def tabela(df: pd.DataFrame, chave: str) -> None:
    st.dataframe(df, hide_index=True, column_config=_config_colunas(df), key=chave)


def grafico(fig, df: pd.DataFrame, chave: str) -> None:
    """Gráfico + a mesma informação em tabela (nenhum valor só no tooltip)."""
    st.plotly_chart(fig, theme=None, config=graficos.CONFIG, key=f"grafico_{chave}")
    with st.expander("Ver tabela"):
        tabela(df, f"tabela_{chave}")


def sem_dados() -> None:
    st.caption("Sem dados para os filtros escolhidos.")


# --- Filtros ---


def _padroes(op: Opcoes) -> dict:
    return {
        "fluxo": EXPORTACAO, "produtos": [], "categorias": [], "anos": (op.ano_min, op.ano_max),
        "meses": [], "ufs": [], "municipios": [],
    }  # fmt: skip


def _limpar(op: Opcoes) -> None:
    st.session_state.update(_padroes(op))


def _podar(chave: str, validos) -> None:
    """Tira da seleção o que deixou de ser opção (ex.: categoria de produto desmarcado)."""
    st.session_state[chave] = [v for v in st.session_state.get(chave, []) if v in validos]


def barra_lateral(op: Opcoes) -> tuple[Filtros, str]:
    for chave, valor in _padroes(op).items():
        st.session_state.setdefault(chave, valor)
    inicio, fim = st.session_state["anos"]
    if not (op.ano_min <= inicio <= fim <= op.ano_max):  # o banco mudou desde a última visita
        st.session_state["anos"] = (op.ano_min, op.ano_max)

    with st.sidebar:
        st.header("Filtros")
        fluxo = st.radio("Fluxo", [EXPORTACAO, IMPORTACAO, AMBOS], key="fluxo", horizontal=True)
        produtos = st.multiselect("Produto", op.produtos, key="produtos", placeholder="Todos")
        categorias_validas = op.categorias_de(produtos)
        _podar("categorias", categorias_validas)
        categorias = st.multiselect(
            "Categoria", categorias_validas, key="categorias", placeholder="Todas"
        )
        if op.ano_min < op.ano_max:
            anos = st.slider("Anos", op.ano_min, op.ano_max, key="anos")
        else:
            anos = (op.ano_min, op.ano_max)
            st.caption(f"Ano: {op.ano_min}")
        meses = st.multiselect(
            "Meses", list(range(1, 13)), key="meses", placeholder="Todos",
            format_func=lambda m: MESES_LONGOS[m - 1].capitalize(),
        )  # fmt: skip
        ufs = st.multiselect(
            "UF", op.ufs, key="ufs", placeholder="Todas", format_func=consultas.rotulo_uf
        )
        opcoes_mun = dados("municipios", tuple(ufs))
        rotulos = dict(zip(opcoes_mun["co_mun"], opcoes_mun["rotulo"], strict=True))
        _podar("municipios", rotulos)
        municipios = st.multiselect(
            "Município", list(rotulos), key="municipios", format_func=rotulos.get,
            placeholder="Todos" if not ufs else "Todos das UFs escolhidas",
        )  # fmt: skip
        st.button("Limpar filtros", on_click=_limpar, args=(op,), width="stretch")
        if op.ano_parcial:
            st.warning(f"{op.ano_max} é parcial: dados até {MESES_LONGOS[op.ultimo_mes - 1]}.")
        st.caption(NOTA_DOMICILIO)
        st.caption("UF **ND** = não declarada; **EX** = exterior.")

    filtros = Filtros(
        fluxos=() if fluxo == AMBOS else (fluxo,),
        produtos=tuple(produtos),
        categorias=tuple(categorias),
        ano_inicio=anos[0],
        ano_fim=anos[1],
        meses=tuple(sorted(meses)),
        ufs=tuple(ufs),
        municipios=tuple(municipios),
    )
    return filtros, fluxo


# --- KPIs ---


def kpis(filtros: Filtros, fluxos: tuple[str, ...], op: Opcoes) -> bool:
    """Linha de KPIs por fluxo. Devolve False se não há dados para os filtros."""
    atuais = dados("kpis", filtros)
    if not atuais:
        st.warning("Nenhum dado para os filtros escolhidos. Ajuste ou limpe os filtros.")
        return False
    anterior = consultas.periodo_anterior(filtros, op)
    anteriores = dados("kpis", anterior) if anterior else {}

    for fluxo in fluxos:
        k, a = atuais.get(fluxo), anteriores.get(fluxo)
        if len(fluxos) > 1:
            st.markdown(f"**{fluxo}**")
        if k is None:
            sem_dados()
            continue
        paises = "Países de destino" if fluxo == EXPORTACAO else "Países de origem"
        metricas = [
            ("Valor FOB (US$)", consultas.formatar_dolar(k.fob, unidade=False),
             consultas.variacao(k.fob, a and a.fob), None),
            ("Peso líquido (t)", consultas.formatar_toneladas(k.kg, unidade=False),
             consultas.variacao(k.kg, a and a.kg), None),
            ("Preço médio (US$/t)", consultas.formatar_preco(k.preco, unidade=False),
             consultas.variacao(k.preco, a and a.preco), "FOB ÷ peso líquido, em US$ por tonelada"),
            (paises, consultas.formatar_inteiro(k.paises),
             consultas.formatar_diferenca(k.paises, a and a.paises), None),
            ("Municípios", consultas.formatar_inteiro(k.municipios),
             consultas.formatar_diferenca(k.municipios, a and a.municipios), None),
        ]  # fmt: skip
        for coluna, (rotulo, valor, delta, ajuda) in zip(st.columns(5), metricas, strict=True):
            coluna.metric(rotulo, valor, delta, help=ajuda)

    periodo = consultas.descrever_periodo(filtros)
    if filtros.ano_fim == op.ano_max and op.ano_parcial:
        ate = f"até {MESES_LONGOS[op.ultimo_mes - 1]}"
        periodo += (
            f" ({ate})" if filtros.ano_inicio == filtros.ano_fim else f" ({op.ano_max} {ate})"
        )
    if anterior and not anteriores:
        comparacao = f"sem variação: não há dados em {consultas.descrever_periodo(anterior)}"
    elif anterior:
        comparacao = (
            f"variação contra {consultas.descrever_periodo(anterior)}, "
            "com os mesmos meses e filtros"
        )
    else:
        comparacao = f"sem variação: o período anterior equivalente começaria antes de {op.ano_min}"
    st.caption(f"Período: {periodo}; {comparacao}.")
    return True


# --- Abas ---


def aba_evolucao(filtros: Filtros, fluxos: tuple[str, ...], op: Opcoes) -> None:
    serie = dados("serie_anual", filtros)
    if serie.empty:
        return sem_dados()
    cor = "fluxo" if len(fluxos) > 1 else "produto"
    anual = serie.groupby(["ano", cor], as_index=False)[["fob", "kg"]].sum()
    esquerda, direita = st.columns(2)
    with esquerda:
        divisor, unidade = graficos.escala_dolar(anual["fob"].max())
        fig = graficos.linhas_anuais(
            anual, "fob", cor, divisor, unidade, "Valor FOB por ano", tema_atual()
        )
        grafico(fig, anual[["ano", cor, "fob"]], "evolucao_fob")
    with direita:
        divisor, unidade = graficos.escala_peso(anual["kg"].max())
        fig = graficos.linhas_anuais(
            anual, "kg", cor, divisor, unidade, "Peso líquido por ano", tema_atual()
        )
        grafico(fig, anual[["ano", cor, "kg"]], "evolucao_kg")
    if filtros.ano_fim == op.ano_max and op.ano_parcial:
        st.caption(
            f"{op.ano_max} vai só até {MESES_LONGOS[op.ultimo_mes - 1]}: "
            "a queda no último ponto é, em parte, o ano incompleto."
        )

    for coluna, fluxo in zip(st.columns(len(fluxos)), fluxos, strict=True):
        with coluna:
            saz = dados("sazonalidade", replace(filtros, fluxos=(fluxo,)))
            if saz.empty:
                sem_dados()
                continue
            divisor, unidade = graficos.escala_dolar(saz.groupby("ano")["fob"].sum().max())
            titulo = f"Sazonalidade do FOB ({fluxo.lower()}), ano × mês"
            fig = graficos.heatmap(
                saz, (op.ano_max, op.ultimo_mes), divisor, unidade, titulo, tema_atual()
            )
            grafico(fig, saz, f"sazonalidade_{fluxo}")


def aba_paises(filtros: Filtros, fluxos: tuple[str, ...]) -> None:
    tema = tema_atual()
    for coluna, fluxo in zip(st.columns(len(fluxos)), fluxos, strict=True):
        f = replace(filtros, fluxos=(fluxo,))
        destino = "destino" if fluxo == EXPORTACAO else "origem"
        with coluna:
            top = dados("top_paises", f, 10)
            if top.empty:
                sem_dados()
                continue
            divisor, unidade = graficos.escala_dolar(top["fob"].max())
            fig = graficos.barras_horizontais(
                top, "no_pais", "fob", tema.cor_fluxo[fluxo], divisor, unidade,
                f"{fluxo}: 10 maiores países de {destino}", tema,
            )  # fmt: skip
            grafico(fig, top[["no_pais", "fob", "kg"]], f"paises_{fluxo}")
            por_pais = dados("mapa_paises", f)
            fig = graficos.mapa(por_pais, f"{fluxo}: FOB por país de {destino}", tema)
            grafico(fig, por_pais[["no_pais", "co_pais_isoa3", "fob"]], f"mapa_{fluxo}")


def aba_municipios(filtros: Filtros, fluxos: tuple[str, ...]) -> None:
    tema = tema_atual()
    st.info(NOTA_DOMICILIO)
    for coluna, fluxo in zip(st.columns(len(fluxos)), fluxos, strict=True):
        f = replace(filtros, fluxos=(fluxo,))
        with coluna:
            top = dados("top_municipios", f, 15)
            if top.empty:
                sem_dados()
                continue
            divisor, unidade = graficos.escala_dolar(top["fob"].max())
            fig = graficos.barras_horizontais(
                top, "rotulo", "fob", tema.cor_fluxo[fluxo], divisor, unidade,
                f"{fluxo}: 15 maiores municípios", tema,
            )  # fmt: skip
            grafico(fig, top[["rotulo", "fob", "kg"]], f"municipios_{fluxo}")
            ufs = dados("por_uf", f)
            divisor, unidade = graficos.escala_dolar(ufs["fob"].max())
            fig = graficos.barras_horizontais(
                ufs, "rotulo", "fob", tema.cor_fluxo[fluxo], divisor, unidade,
                f"{fluxo}: ranking por UF", tema,
            )  # fmt: skip
            grafico(fig, ufs[["rotulo", "fob", "kg", "municipios"]], f"ufs_{fluxo}")


def aba_comparacao(filtros: Filtros) -> None:
    st.caption("Esta aba mostra sempre os dois fluxos; os demais filtros continuam valendo.")
    por_ano = dados("exp_imp_por_ano", filtros)
    if por_ano.empty:
        return sem_dados()
    divisor, unidade = graficos.escala_dolar(por_ano["fob"].max())
    fig = graficos.barras_exp_imp(
        por_ano, divisor, unidade, "Exportação × importação por ano", tema_atual()
    )
    total = por_ano.groupby("fluxo")["fob"].sum()
    if total.get(EXPORTACAO, 0) and total.get(IMPORTACAO, 0):
        proporcao = total[IMPORTACAO] / total[EXPORTACAO] * 100
        texto = f"No recorte, a importação equivale a {proporcao:.1f}% da exportação".replace(
            ".", ","
        )
        if proporcao < 10:
            texto += ", por isso as barras de importação quase não aparecem"
        st.caption(texto + ".")
    largura = por_ano.pivot_table(index="ano", columns="fluxo", values="fob", fill_value=0)
    grafico(fig, largura.reset_index().rename_axis(columns=None), "exp_imp")

    saldo = dados("saldo_por_produto", filtros)
    divisor, unidade = graficos.escala_dolar(saldo["saldo"].abs().max())
    fig = graficos.barras_saldo(
        saldo, divisor, unidade, "Saldo (exportação − importação) por produto", tema_atual()
    )
    grafico(fig, saldo, "saldo")


def aba_dados(filtros: Filtros) -> None:
    nivel = st.radio("Detalhe", list(NIVEIS), format_func=NIVEIS.get, horizontal=True, key="nivel")
    df = dados("tabela", filtros, nivel)
    if df.empty:
        return sem_dados()
    tabela(df.head(LIMITE_TABELA), "tabela_dados")
    if len(df) > LIMITE_TABELA:
        st.caption(
            f"Mostrando {consultas.formatar_inteiro(LIMITE_TABELA)} de "
            f"{consultas.formatar_inteiro(len(df))} linhas; o CSV tem todas."
        )
    csv = df.rename(columns=COLUNAS).to_csv(index=False, sep=";", decimal=",")
    st.download_button(
        "Baixar CSV", csv.encode("utf-8-sig"), mime="text/csv",
        file_name=f"comex_{nivel}_{filtros.ano_inicio}-{filtros.ano_fim}.csv",
    )  # fmt: skip


def rodape() -> None:
    st.divider()
    carga = dados("ultima_carga")
    quando = "sem registro"
    if carga:
        quando = f"{carga.finalizado_em.astimezone():%d/%m/%Y %H:%M}, anos {carga.anos}"
    sh4 = dados("sh4_usados")
    codigos = ", ".join(f"{r.co_sh4} ({r.produto}, {r.categoria})" for r in sh4.itertuples())
    st.caption(
        "Fonte: [Comex Stat (MDIC)](https://comexstat.mdic.gov.br), bases de exportação e "
        f"importação por município. Última carga: {quando}. SH4 usados: {codigos}."
    )


# --- Página ---


def painel() -> None:
    op = dados("opcoes")
    filtros, fluxo = barra_lateral(op)
    fluxos = FLUXOS if fluxo == AMBOS else (fluxo,)
    if kpis(filtros, fluxos, op):
        abas = st.tabs(["Evolução", "Países", "Municípios", "Exportação × Importação", "Dados"])
        with abas[0]:
            aba_evolucao(filtros, fluxos, op)
        with abas[1]:
            aba_paises(filtros, fluxos)
        with abas[2]:
            aba_municipios(filtros, fluxos)
        with abas[3]:
            aba_comparacao(filtros)
        with abas[4]:
            aba_dados(filtros)
    rodape()


def main() -> None:
    seletor_de_tema()  # antes de qualquer st.stop(): a chave aparece até com o banco fora do ar
    st.title("Soja, milho e algodão no comércio exterior")
    st.caption("Exportação e importação por município de domicílio fiscal · Comex Stat (MDIC)")
    try:
        config.validar("pg")
    except config.ConfigError as erro:
        problemas = "; ".join(erro.erros)  # nomes de variáveis, nunca valores de senha
        st.error(f"Configuração do PostgreSQL incompleta: {problemas}.")
        st.markdown("Copie `.env.example` para `.env`, preencha as variáveis `PG_*` e recarregue.")
        st.stop()
    estado = consultas.estado_do_banco(engine())
    if not estado.ok:
        (st.error if estado.codigo == "sem_conexao" else st.info)(estado.mensagem)
        st.markdown("Rode no terminal, na pasta do projeto:")
        st.code(estado.comando, language="bash")
        st.stop()
    try:
        painel()
    except SQLAlchemyError:
        st.error(
            "O banco parou de responder durante a consulta. Confira o container "
            "(`docker compose ps`) e recarregue a página."
        )


main()
