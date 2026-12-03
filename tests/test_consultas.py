"""Consultas do painel contra o PostgreSQL real, com o mini-lake carregado num schema ``teste_*``.

Dados (já somados como na carga):

    EXP 2022-07 1201 China    MT Sorriso      2000 kg   900
    EXP 2023-01 1201 China    MT Sorriso      1010 kg   505   (2 linhas na fonte)
    EXP 2023-03 1005 EUA      ND Não declarado 300 kg   120
    EXP 2023-04 5201 país 999 MT Sorriso        70 kg    40   (país não identificado)
    EXP 2023-04 2304 China    MT mun. 1234567   20 kg     8   (município não identificado)
    EXP 2023-06 1201 país 000 MT Sorriso        10 kg     3   (ISO "ZZZ")
    IMP 2022-08 1507 EUA      SP São Paulo      40 kg    25
    IMP 2023-05 1507 EUA      SP São Paulo      50 kg    30
"""

import pytest
from mini_lake import EXP_PAINEL, IMP_PAINEL, montar_lake
from pg_temporario import MOTIVO_PULO, pg_disponivel, schema_temporario
from sqlalchemy import create_engine, text

from comex import config, consultas, load, transform
from comex.consultas import EXPORTACAO, IMPORTACAO, Filtros, Kpi
from comex.db.engine import criar_schema

pytestmark = pytest.mark.skipif(not pg_disponivel(), reason=MOTIVO_PULO)

EXP, IMP = EXP_PAINEL, IMP_PAINEL
TOTAL_EXP = Kpi(fob=1576, kg=3410, paises=4, municipios=3)
TOTAL_IMP = Kpi(fob=55, kg=90, paises=1, municipios=1)


@pytest.fixture(scope="module")
def engine(pg_admin, tmp_path_factory):
    base = montar_lake(tmp_path_factory.mktemp("lake"), exp=EXP, imp=IMP,
                       anos_exp=(2022, 2023), anos_imp=(2022, 2023))  # fmt: skip
    with schema_temporario(pg_admin) as eng:
        load.executar_carga((2022, 2023), engine=eng, base=base, con=transform.conectar(lake=False))
        yield eng


@pytest.fixture(scope="module")
def op(engine):
    return consultas.opcoes(engine)


def fob(engine, **filtros):
    return {fluxo: k.fob for fluxo, k in consultas.kpis(engine, Filtros(**filtros)).items()}


# --- Estado do banco ---


def test_estado_do_banco_nos_quatro_casos(engine, pg_admin):
    assert consultas.estado_do_banco(engine).ok
    with schema_temporario(pg_admin) as sem_tabelas:
        estado = consultas.estado_do_banco(sem_tabelas)
        assert estado.codigo == "sem_schema" and estado.comando == "python pipeline/run_all.py"
        criar_schema(sem_tabelas)
        assert consultas.estado_do_banco(sem_tabelas).codigo == "vazio"
    fora = create_engine(config.PG_URL.set(port=1), connect_args={"connect_timeout": 2})
    estado = consultas.estado_do_banco(fora)
    assert estado.codigo == "sem_conexao" and estado.comando == "docker compose up -d postgres"
    vazou = config.PG_URL.password in estado.mensagem
    assert not vazou, "a senha do banco apareceu na mensagem"  # URL sempre mascarada


# --- Opções dos filtros ---


def test_opcoes(op):
    assert (op.ano_min, op.ano_max, op.ultimo_mes, op.ano_parcial) == (2022, 2023, 6, True)
    assert op.ufs == ("MT", "SP", "ND")  # ND e EX no fim
    assert op.produtos == ("soja", "milho", "algodão")
    assert op.categorias_de(["soja"]) == ["farelo", "grão", "óleo"]
    assert "pluma" in op.categorias_de() and op.categorias_de().count("grão") == 1


def test_municipios_dependentes_da_uf(engine):
    assert consultas.municipios(engine, ("SP",)).to_dict("records") == [
        {"co_mun": 3550308, "rotulo": "São Paulo (SP)"}
    ]
    todos = consultas.municipios(engine)
    assert len(todos) == 4  # só os que aparecem nos fatos (ND e o não identificado incluídos)


# --- KPIs e filtros ---


def test_kpis_sem_filtro_batem_com_a_carga(engine):
    assert consultas.kpis(engine, Filtros()) == {EXPORTACAO: TOTAL_EXP, IMPORTACAO: TOTAL_IMP}
    assert TOTAL_EXP.preco == pytest.approx(1576 / 3410 * 1000)


@pytest.mark.parametrize(
    ("filtros", "esperado"),
    [
        ({"fluxos": (IMPORTACAO,)}, {IMPORTACAO: 55}),
        ({"produtos": ("soja",)}, {EXPORTACAO: 900 + 505 + 8 + 3, IMPORTACAO: 55}),
        ({"produtos": ("soja",), "categorias": ("grão",)}, {EXPORTACAO: 900 + 505 + 3}),
        ({"categorias": ("grão",)}, {EXPORTACAO: 900 + 505 + 120 + 3}),  # soja e milho
        ({"ano_inicio": 2023, "ano_fim": 2023}, {EXPORTACAO: 676, IMPORTACAO: 30}),
        ({"meses": (1, 3)}, {EXPORTACAO: 505 + 120}),
        ({"ufs": ("ND",)}, {EXPORTACAO: 120}),
        ({"ufs": ("MT",)}, {EXPORTACAO: 900 + 505 + 40 + 8 + 3}),
        ({"municipios": (5107925,)}, {EXPORTACAO: 900 + 505 + 40 + 3}),
        ({"ate": (2023, 3)}, {EXPORTACAO: 900 + 505 + 120, IMPORTACAO: 25}),
        (
            {
                "fluxos": (EXPORTACAO,),
                "produtos": ("soja",),
                "categorias": ("grão",),
                "ano_inicio": 2023,
                "ano_fim": 2023,
                "meses": (1, 6),
                "ufs": ("MT",),
                "municipios": (5107925,),
            },
            {EXPORTACAO: 505 + 3},
        ),  # fmt: skip
    ],
)
def test_filtros_isolados_e_combinados(engine, filtros, esperado):
    assert fob(engine, **filtros) == esperado


def test_valor_malicioso_no_filtro_so_devolve_vazio(engine):
    assert fob(engine, produtos=("soja'; DROP TABLE dim_ncm;--",)) == {}
    assert fob(engine, ufs=("MT' OR '1'='1",)) == {}
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM dim_ncm")).scalar() > 0


# --- Período anterior equivalente ---


def test_periodo_anterior_corta_os_meses_do_ano_parcial(engine, op):
    anterior = consultas.periodo_anterior(Filtros(ano_inicio=2023, ano_fim=2023), op)
    assert anterior == Filtros(ano_inicio=2022, ano_fim=2022, ate=(2022, 6))
    assert consultas.descrever_periodo(anterior) == "2022 (até jun)"
    # 2022 só tem julho (exp) e agosto (imp): nada até junho, então não há variação.
    assert consultas.kpis(engine, anterior) == {}


def test_periodo_anterior_sem_ano_parcial_e_fora_da_base(op):
    completo = consultas.Opcoes(2010, 2023, 12, (), (), ())
    anterior = consultas.periodo_anterior(Filtros(ano_inicio=2020, ano_fim=2023), completo)
    assert anterior == Filtros(ano_inicio=2016, ano_fim=2019)
    assert consultas.descrever_periodo(anterior) == "2016–2019"
    assert consultas.periodo_anterior(Filtros(ano_inicio=2022, ano_fim=2023), op) is None


# --- Abas ---


def test_serie_e_sazonalidade(engine):
    serie = consultas.serie_anual(engine, Filtros(fluxos=(EXPORTACAO,), produtos=("soja",)))
    assert serie[["ano", "fob"]].values.tolist() == [[2022, 900], [2023, 516]]
    saz = consultas.sazonalidade(engine, Filtros(fluxos=(EXPORTACAO,), ano_inicio=2023))
    assert saz.set_index("mes")["fob"].to_dict() == {1: 505, 3: 120, 4: 48, 6: 3}


def test_paises_e_mapa_sem_codigos_especiais(engine):
    top = consultas.top_paises(engine, Filtros(fluxos=(EXPORTACAO,)), n=2)
    assert top[["no_pais", "fob"]].values.tolist() == [["China", 1413], ["Estados Unidos", 120]]
    mapa = consultas.mapa_paises(engine, Filtros(fluxos=(EXPORTACAO,)))
    assert set(mapa["co_pais_isoa3"]) == {"CHN", "USA"}  # sem ZZZ (000) nem o 999 sem ISO


def test_municipios_e_ufs_com_rotulos(engine):
    top = consultas.top_municipios(engine, Filtros(fluxos=(EXPORTACAO,)), n=2)
    assert top[["rotulo", "fob"]].values.tolist() == [
        ["Sorriso (MT)", 1448],
        ["Município Não Declarado (ND)", 120],  # nome com acentos (no_mun_min)
    ]
    ufs = consultas.por_uf(engine, Filtros(fluxos=(EXPORTACAO,)))
    assert ufs[["rotulo", "fob", "municipios"]].values.tolist() == [
        ["MT", 1456, 2],
        ["ND – não declarada", 120, 1],
    ]


def test_exp_imp_e_saldo_ignoram_o_filtro_de_fluxo(engine):
    f = Filtros(fluxos=(IMPORTACAO,))
    por_ano = consultas.exp_imp_por_ano(engine, f)
    assert set(por_ano["fluxo"]) == {EXPORTACAO, IMPORTACAO}
    saldo = consultas.saldo_por_produto(engine, f)
    assert saldo.values.tolist() == [
        ["soja", 1416, 55, 1361],
        ["milho", 120, 0, 120],
        ["algodão", 40, 0, 40],
    ]


@pytest.mark.parametrize(("nivel", "linhas"), [("anual", 7), ("municipio", 7), ("detalhado", 8)])
def test_tabela_por_nivel_soma_o_total(engine, nivel, linhas):
    df = consultas.tabela(engine, Filtros(), nivel)
    assert len(df) == linhas and df["vl_fob"].sum() == 1576 + 55
    assert list(df.columns) == [*consultas.NIVEIS_TABELA[nivel], "vl_fob", "kg_liquido"]
    with pytest.raises(KeyError):
        consultas.tabela(engine, Filtros(), "co_sh4; DROP TABLE dim_ncm")


def test_rodape(engine):
    carga = consultas.ultima_carga(engine)
    assert carga.anos == "2022-2023 (exportacoes, importacoes)"
    sh4 = consultas.sh4_usados(engine)
    assert sh4["co_sh4"].tolist() == ["1201", "1507", "2304", "1005", "5201", "5202", "5203"]


# --- Formatação (sem banco) ---


def test_formatacao():
    assert consultas.formatar_dolar(809_176_361_276) == "US$ 809,2 bi"
    assert consultas.formatar_dolar(12_345_678) == "US$ 12,3 mi"
    assert consultas.formatar_dolar(55) == "US$ 55"
    assert consultas.formatar_dolar(809_176_361_276, unidade=False) == "809,2 bi"
    assert consultas.formatar_toneladas(2_014_161_981_648, unidade=False) == "2.014 mi"
    assert consultas.formatar_dolar(1_234_567_890_123) == "US$ 1.235 bi"
    assert consultas.formatar_toneladas(3410, unidade=False) == "3,4"
    assert consultas.formatar_preco(462.17, unidade=False) == "462"
    assert consultas.formatar_toneladas(2_014_161_981_648) == "2.014 mi t"  # sem casa acima de mil
    assert consultas.formatar_toneladas(158_291_100_000) == "158,3 mi t"
    assert consultas.formatar_toneladas(27_287_600_000) == "27,3 mi t"
    assert consultas.formatar_toneladas(181_000_000) == "181,0 mil t"
    assert consultas.formatar_inteiro(1049) == "1.049"
    assert consultas.formatar_diferenca(1049, 985) == "+64"
    assert consultas.formatar_diferenca(5, 1240) == "-1.235"
    assert consultas.formatar_diferenca(7, 7) == "+0"
    assert consultas.formatar_diferenca(7, None) is None
    assert consultas.formatar_toneladas(3410) == "3,4 t"
    assert consultas.formatar_preco(434.6) == "US$ 435/t" and consultas.formatar_preco(None) == "—"
    assert consultas.variacao(110, 100) == "+10,0%" and consultas.variacao(1, 0) is None
