"""Painel Streamlit (``AppTest``) contra o PostgreSQL real, num schema ``teste_*``.

O app roda de verdade (barra lateral, KPIs, abas e gráficos); só o engine é trocado pelo do
schema temporário e a validação do .env é desligada. Os dados são os do mini-lake do painel
(ver ``tests/test_consultas.py``): exportação 2022–2023 = US$ 1.576 e 3.410 kg, importação =
US$ 55 e 90 kg, último mês 06/2023.
"""

from pathlib import Path

import pytest
import streamlit as st
from mini_lake import EXP_PAINEL, IMP_PAINEL, montar_lake
from pg_temporario import MOTIVO_PULO, pg_disponivel, schema_temporario
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from streamlit import config as config_streamlit
from streamlit.testing.v1 import AppTest

from comex import config, consultas, graficos, load, transform
from comex.consultas import EXPORTACAO, IMPORTACAO
from comex.db.engine import criar_schema

pytestmark = pytest.mark.skipif(not pg_disponivel(), reason=MOTIVO_PULO)

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")
ABAS = ["Evolução", "Países", "Municípios", "Exportação × Importação", "Dados"]


@pytest.fixture(scope="module")
def carregado(pg_admin, tmp_path_factory):
    base = montar_lake(tmp_path_factory.mktemp("lake"), exp=EXP_PAINEL, imp=IMP_PAINEL,
                       anos_exp=(2022, 2023), anos_imp=(2022, 2023))  # fmt: skip
    with schema_temporario(pg_admin) as eng:
        load.executar_carga((2022, 2023), engine=eng, base=base, con=transform.conectar(lake=False))
        yield eng


@pytest.fixture(autouse=True)
def caches_limpos():
    """Cada teste começa sem engine nem consultas em cache (o cache não guarda o engine)."""
    st.cache_data.clear()
    st.cache_resource.clear()
    yield
    st.cache_data.clear()
    st.cache_resource.clear()


@pytest.fixture(autouse=True)
def tema_restaurado():
    """A chave de tema muda ``theme.base``, que é global do processo: volta ao valor original."""
    original = config_streamlit.get_option("theme.base")
    yield
    config_streamlit.set_option("theme.base", original)


@pytest.fixture
def abrir(monkeypatch):
    def _abrir(engine, at: AppTest | None = None) -> AppTest:
        """Roda o app com ``engine``; ``at`` permite preparar o estado da sessão antes."""
        monkeypatch.setattr(consultas, "criar_engine", lambda: engine)
        monkeypatch.setattr(config, "validar", lambda *grupos: None)
        return (at if at is not None else AppTest.from_file(APP, default_timeout=60)).run()

    return _abrir


def metricas(at: AppTest) -> dict[str, str]:
    """Rótulo → valor (só a primeira linha de KPIs, quando há uma por fluxo)."""
    vistas = {}
    for m in at.metric:
        vistas.setdefault(m.label, m.value)
    return vistas


def textos(at: AppTest) -> str:
    elementos = [*at.error, *at.info, *at.warning, *at.markdown, *at.caption, *at.code]
    return "\n".join(str(e.value) for e in elementos)


def sem_excecao(at: AppTest) -> None:
    assert not at.exception, [e.value for e in at.exception]


# --- Banco carregado ---


def test_abre_com_kpis_abas_e_rodape(abrir, carregado):
    at = abrir(carregado)
    sem_excecao(at)
    assert metricas(at) == {
        "Valor FOB (US$)": "1.576",
        "Peso líquido (t)": "3,4",
        "Preço médio (US$/t)": "462",
        "Países de destino": "4",
        "Municípios": "3",
    }
    assert [t.label for t in at.tabs] == ABAS
    assert len(at.get("plotly_chart")) >= 8  # linhas, heatmap, barras, mapa, exp × imp, saldo
    assert [w.value for w in at.sidebar.warning] == ["2023 é parcial: dados até junho."]
    rodape = next(c.value for c in at.caption if c.value.startswith("Fonte:"))
    assert "Última carga:" in rodape and "sem registro" not in rodape
    assert "1201 (soja, grão)" in rodape and "5203 (algodão, cardado/penteado)" in rodape
    periodo = next(c.value for c in at.caption if c.value.startswith("Período"))
    assert periodo.startswith("Período: 2022–2023 (2023 até junho); sem variação")


def test_filtros_mudam_os_kpis(abrir, carregado):
    at = abrir(carregado)
    at.multiselect(key="produtos").set_value(["milho"]).run()
    assert metricas(at)["Valor FOB (US$)"] == "120"

    at.multiselect(key="produtos").set_value(["soja"]).run()
    at.multiselect(key="categorias").set_value(["grão"]).run()
    assert metricas(at)["Valor FOB (US$)"] == "1.408"  # 900 + 505 + 3

    at.slider(key="anos").set_value((2023, 2023)).run()
    assert metricas(at)["Valor FOB (US$)"] == "508"
    periodo = next(c.value for c in at.caption if c.value.startswith("Período"))
    assert periodo == (
        "Período: 2023 (até junho); sem variação: não há dados em 2022 (até jun)."
    )  # julho de 2022 fica de fora da comparação: 2023 só vai até junho

    at.multiselect(key="meses").set_value([6]).run()
    assert metricas(at)["Valor FOB (US$)"] == "3"  # país "ZZZ": entra nos KPIs, fora do mapa
    sem_excecao(at)


def test_categoria_e_municipio_dependentes(abrir, carregado):
    at = abrir(carregado)
    at.multiselect(key="produtos").set_value(["soja"]).run()
    at.multiselect(key="categorias").set_value(["grão"]).run()
    at.multiselect(key="produtos").set_value(["algodão"]).run()
    assert at.multiselect(key="categorias").value == []  # "grão" não é categoria do algodão
    assert at.multiselect(key="categorias").options == ["cardado/penteado", "desperdícios", "pluma"]
    assert metricas(at)["Valor FOB (US$)"] == "40"

    at.multiselect(key="produtos").set_value([]).run()
    at.multiselect(key="ufs").set_value(["MT"]).run()
    assert len(at.multiselect(key="municipios").options) == 2  # Sorriso e o não identificado
    at.multiselect(key="municipios").set_value([5107925]).run()
    assert metricas(at)["Valor FOB (US$)"] == "1.448"  # Sorriso: 900 + 505 + 40 + 3
    at.multiselect(key="ufs").set_value(["ND"]).run()
    assert at.multiselect(key="municipios").value == []  # Sorriso saiu com a UF
    assert metricas(at)["Valor FOB (US$)"] == "120"
    sem_excecao(at)


def test_filtro_sem_dados_avisa_e_limpar_volta_ao_total(abrir, carregado):
    at = abrir(carregado)
    at.multiselect(key="ufs").set_value(["SP"]).run()  # SP só importa óleo de soja
    assert [w.value for w in at.warning if "Nenhum dado" in w.value]
    assert not at.metric and not at.tabs
    sem_excecao(at)

    at.radio(key="fluxo").set_value(IMPORTACAO).run()
    assert metricas(at)["Valor FOB (US$)"] == "55"
    assert "Países de origem" in metricas(at)

    at.button[0].click().run()
    assert at.radio(key="fluxo").value == EXPORTACAO
    assert at.multiselect(key="ufs").value == []
    assert metricas(at)["Valor FOB (US$)"] == "1.576"


def test_ambos_mostra_uma_linha_de_kpis_por_fluxo(abrir, carregado):
    at = abrir(carregado)
    at.radio(key="fluxo").set_value("Ambos").run()
    sem_excecao(at)
    assert [m.value for m in at.metric if m.label == "Valor FOB (US$)"] == ["1.576", "55"]
    rotulos = {m.label for m in at.metric}
    assert {"Países de destino", "Países de origem"} <= rotulos
    assert {f"**{EXPORTACAO}**", f"**{IMPORTACAO}**"} <= {m.value for m in at.markdown}


def test_aba_dados_em_cada_nivel(abrir, carregado):
    at = abrir(carregado)
    at.radio(key="fluxo").set_value("Ambos").run()
    for nivel, linhas in (("anual", 7), ("municipio", 7), ("detalhado", 8)):
        at.radio(key="nivel").set_value(nivel).run()
        sem_excecao(at)
        assert len(at.dataframe[-1].value) == linhas  # a aba Dados é a última
    assert len(at.download_button) == 1


# --- Tema claro/escuro ---


def specs(at: AppTest) -> list[str]:
    return [g.proto.spec for g in at.get("plotly_chart")]


def test_chave_de_tema_troca_pagina_e_graficos(abrir, carregado):
    claro, escuro = graficos.TEMAS["claro"], graficos.TEMAS["escuro"]
    at = abrir(carregado)
    assert at.toggle(key="tema_escuro").value is False
    assert config_streamlit.get_option("theme.base") == "light"
    assert all(claro.fundo in s and escuro.fundo not in s for s in specs(at))
    # o hover da chave desligada escurece em vez de clarear (CSS só para ela, pela chave)
    assert any(".st-key-tema_escuro label[data-hovered]" in h.proto.body for h in at.get("html"))

    at.toggle(key="tema_escuro").set_value(True).run()
    sem_excecao(at)
    assert config_streamlit.get_option("theme.base") == "dark"
    graficos_escuros = specs(at)
    assert len(graficos_escuros) >= 8
    assert all(escuro.fundo in s and escuro.tinta in s for s in graficos_escuros)
    soja = escuro.cor_produto["soja"]
    assert any(soja in s for s in graficos_escuros) and not any(
        claro.cor_produto["soja"] in s for s in graficos_escuros
    )
    assert metricas(at)["Valor FOB (US$)"] == "1.576"  # os números não dependem do tema

    at.multiselect(key="produtos").set_value(["milho"]).run()
    at.button[0].click().run()  # "Limpar filtros" limpa os filtros, não o tema
    assert at.multiselect(key="produtos").value == []
    assert at.toggle(key="tema_escuro").value is True
    assert config_streamlit.get_option("theme.base") == "dark"

    at.toggle(key="tema_escuro").set_value(False).run()
    assert config_streamlit.get_option("theme.base") == "light"
    assert all(claro.fundo in s for s in specs(at))


def test_tema_escolhido_vale_desde_a_abertura(abrir, carregado):
    """Quem abre a URL com ``?tema_escuro=true`` (escolha guardada ou link compartilhado) já
    começa no escuro, mesmo com a configuração do processo no claro."""
    at = AppTest.from_file(APP, default_timeout=60)
    at.query_params["tema_escuro"] = "true"
    at = abrir(carregado, at)
    assert at.toggle(key="tema_escuro").value is True
    sem_excecao(at)
    assert config_streamlit.get_option("theme.base") == "dark"
    assert all(graficos.TEMAS["escuro"].fundo in s for s in specs(at))


# --- Banco fora do ar, sem tabelas ou vazio ---


def test_banco_sem_tabelas_e_vazio(abrir, pg_admin):
    with schema_temporario(pg_admin) as eng:
        at = abrir(eng)
        sem_excecao(at)
        assert not at.metric
        assert [c.value for c in at.code] == ["python pipeline/run_all.py"]
        assert at.info

        criar_schema(eng)
        at = abrir(eng)
        sem_excecao(at)
        assert not at.metric and at.info and at.code


def test_banco_fora_do_ar(abrir):
    fora = create_engine(config.PG_URL.set(port=1), connect_args={"connect_timeout": 2})
    at = abrir(fora)
    sem_excecao(at)
    assert at.error and not at.metric
    assert [c.value for c in at.code] == ["docker compose up -d postgres"]
    assert at.toggle(key="tema_escuro").value is False  # a chave de tema aparece mesmo assim
    vazou = config.PG_URL.password in textos(at)
    assert not vazou, "a senha do banco apareceu na tela"  # sem mostrar a senha no relatório


def test_configuracao_incompleta(monkeypatch):
    def falhar(*grupos):
        raise config.ConfigError(["PG_PASSWORD não está definida"])

    monkeypatch.setattr(config, "validar", falhar)
    at = AppTest.from_file(APP, default_timeout=60).run()
    sem_excecao(at)
    assert "PG_PASSWORD não está definida" in at.error[0].value
    assert not at.metric


def test_queda_do_banco_durante_a_consulta(abrir, carregado, monkeypatch):
    def cair(*args):
        raise OperationalError("SELECT ...", {}, Exception("conexão perdida"))

    monkeypatch.setattr(consultas, "kpis", cair)
    at = abrir(carregado)
    sem_excecao(at)
    assert "parou de responder" in at.error[0].value
