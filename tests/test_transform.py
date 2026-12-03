"""Transformação com DuckDB sobre um mini-lake em disco (mesmo layout do lake real).

Não precisa do lake nem do httpfs: ``conectar(lake=False)`` e ``base`` = diretório local.
"""

import duckdb
import pytest

from comex import config, fontes, transform
from comex.config import S3Settings
from comex.db.models import DimMunicipio, DimNcm, DimPais, FatoExportacao
from comex.produtos import PRODUTOS_SH4
from comex.transform import ErroTransformacao, Orfao

COLUNAS_NCM = fontes.COLUNAS_TABELAS["NCM_SH.csv"]
RAW_NCM = config.RAW_DIR / "dados_mestres" / "NCM_SH.csv"

# SH6, nome do SH6, SH4, nome do SH4, SH2, seção
NCM_BASE = [
    ("120110", "Soja para semeadura", "1201", "Soja, mesmo triturada", "12", "II"),
    ("120190", "Soja, exceto para semeadura", "1201", "Soja, mesmo triturada", "12", "II"),
    ("150710", "Óleo de soja em bruto", "1507", "Óleo de soja", "15", "III"),
    ("230400", "Tortas de soja", "2304", "Tortas de soja", "23", "IV"),
    ("100590", "Milho, exceto para semeadura", "1005", "Milho", "10", "II"),
    ("520100", "Algodão não cardado", "5201", "Algodão, não cardado nem penteado", "52", "XI"),
    ("520210", "Desperdícios de fios", "5202", "Desperdícios de algodão", "52", "XI"),
    ("520300", "Algodão cardado", "5203", "Algodão cardado ou penteado", "52", "XI"),
    ("020110", "Carcaças de bovino", "0201", "Carnes de bovino, frescas", "02", "I"),
]
# Linha real do NCM_SH.csv com aspas soltas na descrição do SH6 (quebra o modo estrito).
NCM_MALFORMADA = (
    '"441012";"Painéis denominados "oriented strand board" (OSB)";"Tableros OSB";"OSB";'
    '"4410";"Painéis de partículas";"Tableros";"Particle board";"44";"Madeira";"Madera";'
    '"Wood";"IX";"Madeira e obras de madeira";"Madera";"Wood"'
)
UF_MUN = [
    ("5107925", "SORRISO", "Sorriso", "MT"),
    ("3550308", "SAO PAULO", "São Paulo", "SP"),
    ("9999999", "NAO DECLARADO", "Município Não Declarado", "ND"),
    ("9300000", "EXTERIOR", "Exterior", "EX"),
]
PAIS = [
    ("000", "898", "ZZZ", "Não Definido", "Not defined", "No definido"),
    ("160", "156", "CHN", "China", "China", "China"),
    ("249", "840", "USA", "Estados Unidos", "United States", "Estados Unidos"),
]
# CO_ANO, CO_MES, SH4, CO_PAIS, SG_UF_MUN, CO_MUN, KG_LIQUIDO, VL_FOB
EXP_2023 = [
    ("2023", "01", "1201", "160", "MT", "5107925", "1000", "500"),
    ("2023", "01", "1201", "160", "MT", "5107925", "10", "5"),  # mesma chave: soma
    ("2023", "02", "0201", "160", "SP", "3550308", "99", "99"),  # SH4 não escolhido
    ("2023", "03", "1005", "249", "ND", "9999999", "300", "120"),
    ("2023", "04", "5201", "999", "MT", "5107925", "70", "40"),  # país órfão
    ("2023", "04", "2304", "160", "MT", "1234567", "20", "8"),  # município órfão
]
IMP_2023 = [("2023", "05", "1507", "249", "SP", "3550308", "50", "30")]


def _csv(caminho, cabecalho, linhas, *, encoding="utf-8", extra=()):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    texto = [";".join(f'"{v}"' for v in linha) for linha in [cabecalho, *linhas]]
    caminho.write_bytes(("\r\n".join([*texto, *extra]) + "\r\n").encode(encoding))


def _linha_ncm(sh6, nome6, sh4, nome4, sh2, secao):
    capitulo = (sh2, f"Cap {sh2}", f"Cap {sh2}", f"Ch {sh2}")
    return (sh6, nome6, nome6, nome6, sh4, nome4, nome4, nome4, *capitulo,
            secao, f"Seção {secao}", "-", "-")  # fmt: skip


def montar_lake(raiz, *, exp=None, imp=None, ncm=None, anos_exp=(2023,), anos_imp=(2023,)):
    """Mini-lake com o layout real: <fluxo>/ano=AAAA/<SIGLA>_AAAA_MUN.csv e dados_mestres/."""
    mestres = raiz / "dados_mestres"
    linhas_ncm = [_linha_ncm(*n) for n in (ncm if ncm is not None else NCM_BASE)]
    _csv(mestres / "NCM_SH.csv", COLUNAS_NCM, linhas_ncm, encoding="latin-1",
         extra=[NCM_MALFORMADA])  # fmt: skip
    _csv(mestres / "UF_MUN.csv", fontes.COLUNAS_TABELAS["UF_MUN.csv"], UF_MUN, encoding="latin-1")
    _csv(mestres / "PAIS.csv", fontes.COLUNAS_TABELAS["PAIS.csv"], PAIS, encoding="latin-1")
    for fluxo, linhas, anos in (
        ("exportacoes", EXP_2023 if exp is None else exp, anos_exp),
        ("importacoes", IMP_2023 if imp is None else imp, anos_imp),
    ):
        for ano in anos:
            do_ano = (
                [linha for linha in linhas if linha[0] == str(ano)] if len(anos) > 1 else linhas
            )
            arquivo = fontes.arquivo_mun(fluxo, ano)
            _csv(raiz / arquivo.chave_lake, fontes.COLUNAS_MUN, do_ano)
    return raiz.as_posix()


def _rodar(base, anos=(2023,), fluxos=transform.FLUXOS):
    return transform.transformar(anos, fluxos, base=base, con=transform.conectar(lake=False))


@pytest.fixture
def resultado(tmp_path):
    return _rodar(montar_lake(tmp_path))


def _linhas(con, sql):
    return con.execute(sql).fetchall()


# --- Fatos ---


def test_filtra_soma_duplicatas_e_mantem_nd(resultado):
    con, resumo = resultado.con, resultado.resumo
    exp = _linhas(
        con, "SELECT mes, co_sh4, co_pais, co_mun, sg_uf_mun, kg_liquido, vl_fob "
        "FROM fato_exportacoes ORDER BY mes"
    )  # fmt: skip
    assert exp == [
        (1, "1201", 160, 5107925, "MT", 1010, 505),
        (3, "1005", 249, 9999999, "ND", 300, 120),
        (4, "2304", 160, 1234567, "MT", 20, 8),
        (4, "5201", 999, 5107925, "MT", 70, 40),
    ]
    assert resumo.linhas_lidas == {"exportacoes": 5, "importacoes": 1}  # 0201 ficou de fora
    assert resumo.chaves_duplicadas == {"exportacoes": 1, "importacoes": 0}
    assert resumo.total("exportacoes").vl_fob == 505 + 120 + 8 + 40
    assert resumo.anos == {"exportacoes": [2023], "importacoes": [2023]}


def test_colunas_iguais_as_do_postgres(resultado):
    def colunas(tabela):
        return [r[0] for r in _linhas(resultado.con, f"DESCRIBE {tabela}")]

    def do_modelo(modelo):
        return [c.name for c in modelo.__table__.columns if c.name != "carregado_em"]

    assert colunas("fato_exportacoes") == do_modelo(FatoExportacao)
    assert colunas("fato_importacoes") == do_modelo(FatoExportacao)
    assert colunas("dim_ncm") == do_modelo(DimNcm)
    assert colunas("dim_municipios") == do_modelo(DimMunicipio)
    assert colunas("dim_paises") == do_modelo(DimPais)


# --- Dimensões ---


def test_dim_ncm_marca_os_produtos_e_le_linha_malformada(resultado):
    con = resultado.con
    sql = "SELECT co_sh4, produto, categoria, selecionado, co_sh2, co_secao FROM dim_ncm"
    ncm = {r[0]: r[1:] for r in _linhas(con, sql)}
    assert len(ncm) == len(PRODUTOS_SH4) + 2
    assert ncm["1201"] == ("soja", "grão", True, "12", "II")
    assert ncm["0201"] == (None, None, False, "02", "I")
    assert ncm["4410"] == (None, None, False, "44", "IX")  # a linha com aspas soltas entrou
    assert resultado.resumo.selecionados == len(PRODUTOS_SH4)


def test_tabelas_auxiliares_em_latin1(resultado):
    con = resultado.con
    assert _linhas(con, "SELECT no_mun_min FROM dim_municipios WHERE co_mun = 3550308") == [
        ("São Paulo",)
    ]
    assert _linhas(con, "SELECT no_pais, co_pais_isoa3 FROM dim_paises WHERE co_pais = 0") == [
        ("Não Definido", "ZZZ")
    ]


def test_orfaos_viram_nao_identificado_sem_perder_fob(resultado):
    con, resumo = resultado.con, resultado.resumo
    assert resumo.orfaos == [
        Orfao("dim_municipios", "1234567", 1, 8),
        Orfao("dim_paises", "999", 1, 40),
    ]
    assert _linhas(con, "SELECT no_mun, sg_uf FROM dim_municipios WHERE co_mun = 1234567") == [
        ("NÃO IDENTIFICADO (cód. 1234567)", "MT")
    ]
    assert _linhas(con, "SELECT no_pais FROM dim_paises WHERE co_pais = 999") == [
        ("NÃO IDENTIFICADO (cód. 999)",)
    ]
    assert resumo.dimensoes == {"dim_ncm": 9, "dim_municipios": 5, "dim_paises": 4}
    # Integridade: nenhum fato fica sem dimensão.
    for coluna, dim in (("co_mun", "dim_municipios"), ("co_pais", "dim_paises")):
        assert not _linhas(
            con, f"SELECT 1 FROM fato_exportacoes f ANTI JOIN {dim} d USING ({coluna})"
        )


# --- Anos ---


def test_ano_pedido_ausente_e_erro(tmp_path):
    with pytest.raises(ErroTransformacao, match=r"\[2022\]"):
        _rodar(montar_lake(tmp_path), anos=(2022, 2023))


def test_sem_pedido_usa_os_anos_do_lake_dentro_da_config(tmp_path, monkeypatch):
    linhas = [("2022", "01", "1201", "160", "MT", "5107925", "1", "1"), *EXP_2023]
    base = montar_lake(tmp_path, exp=linhas, anos_exp=(2022, 2023))
    monkeypatch.setattr(config, "anos", lambda: config.ConfigAnos(inicial=2023, final=None))
    resultado = transform.transformar(None, base=base, con=transform.conectar(lake=False))
    assert resultado.resumo.anos["exportacoes"] == [2023]
    con = transform.conectar(lake=False)
    assert transform.anos_disponiveis(con, base, "exportacoes") == [2022, 2023]


def test_linha_de_outro_ano_no_arquivo_e_erro(tmp_path):
    linhas = [*EXP_2023, ("2022", "01", "1201", "160", "MT", "5107925", "1", "1")]
    with pytest.raises(ErroTransformacao, match="ano diferente"):
        _rodar(montar_lake(tmp_path, exp=linhas))


# --- Validações que espelham os CHECKs do banco ---


def test_fob_negativo_e_erro(tmp_path):
    linhas = [*EXP_2023, ("2023", "06", "1201", "160", "MT", "5107925", "0", "-1")]
    with pytest.raises(ErroTransformacao, match="negativo"):
        _rodar(montar_lake(tmp_path, exp=linhas))


def test_mes_invalido_e_erro(tmp_path):
    linhas = [*EXP_2023, ("2023", "13", "1201", "160", "MT", "5107925", "1", "1")]
    with pytest.raises(ErroTransformacao, match="mês"):
        _rodar(montar_lake(tmp_path, exp=linhas))


def test_sh4_com_dois_nomes_e_erro(tmp_path):
    ncm = [*NCM_BASE, ("120199", "Outra soja", "1201", "Soja (outro nome)", "12", "II")]
    with pytest.raises(ErroTransformacao, match="1201"):
        _rodar(montar_lake(tmp_path, ncm=ncm))


def test_sh4_escolhido_ausente_do_ncm_e_erro(tmp_path):
    ncm = [n for n in NCM_BASE if n[2] != "5203"]
    with pytest.raises(ErroTransformacao, match="5203"):
        _rodar(montar_lake(tmp_path, ncm=ncm))


# --- Secret do lake ---

LOCAL = S3Settings("local", "http://127.0.0.1:9000", "chave", "seg'redo", None, "us-east-1")
NATTER = S3Settings("natter", None, "AKIAEXEMPLO", "segredo", "token-temp", "us-east-1")
ESCOPO = "s3://natter-estagio/maria_comex/"


def test_secret_local_tem_endpoint_path_e_escopo():
    sql = transform._sql_secret(LOCAL, ESCOPO)
    assert sql.startswith("CREATE OR REPLACE TEMPORARY SECRET lake (TYPE s3")
    for trecho in ("ENDPOINT '127.0.0.1:9000'", "URL_STYLE 'path'", "USE_SSL false",
                   f"SCOPE '{ESCOPO}'", "SECRET 'seg''redo'"):  # fmt: skip
        assert trecho in sql
    assert "SESSION_TOKEN" not in sql


def test_secret_natter_sem_endpoint_e_com_token():
    sql = transform._sql_secret(NATTER, ESCOPO)
    assert "ENDPOINT" not in sql and "URL_STYLE" not in sql
    assert "SESSION_TOKEN 'token-temp'" in sql
    https = S3Settings("local", "https://lake:9000", "c", "segredo12", None, "us-east-1")
    assert "USE_SSL true" in transform._sql_secret(https, ESCOPO)


def _httpfs_carrega() -> bool:
    try:
        duckdb.connect().execute("LOAD httpfs")
        return True
    except duckdb.Error:
        return False


@pytest.mark.skipif(not _httpfs_carrega(), reason="httpfs não instalado")
def test_secret_so_vale_dentro_do_prefixo():
    """O SCOPE restringe a credencial ao prefixo. Offline: só consulta qual secret o DuckDB
    escolheria (which_secret), sem nenhuma requisição ao lake."""
    con = duckdb.connect()
    con.execute("LOAD httpfs")
    con.execute(transform._sql_secret(LOCAL, "s3://bucket-teste/maria_comex/"))

    def secret(caminho):
        return con.execute("SELECT name FROM which_secret(?, 's3')", [caminho]).fetchall()

    assert secret("s3://bucket-teste/maria_comex/dados_mestres/PAIS.csv") == [("lake",)]
    assert secret("s3://bucket-teste/outro_prefixo/x.csv") == []
    assert secret("s3://bucket-teste/maria_comex_extra/x.csv") == []
    assert secret("s3://outro-bucket/maria_comex/x.csv") == []


class _ConexaoFalsa:
    def __init__(self):
        self.comandos = []

    def execute(self, sql, *_):
        self.comandos.append(sql)
        if "SECRET" in sql:
            raise duckdb.InvalidInputException(f"Parser Error near {sql}")
        return self


def test_falha_no_secret_nao_vaza_a_credencial(monkeypatch):
    falsa = _ConexaoFalsa()
    monkeypatch.setattr(transform.duckdb, "connect", lambda: falsa)
    monkeypatch.setattr(transform, "base_do_lake", lambda: "s3://natter-estagio/maria_comex")
    secreto = S3Settings("local", "http://127.0.0.1:9000", "chave", "NAO-VAZAR-123", None, "x")
    with pytest.raises(ErroTransformacao) as erro:
        transform.conectar(secreto)
    assert "NAO-VAZAR-123" not in str(erro.value)
    assert erro.value.__cause__ is None and erro.value.__suppress_context__
    assert f"SET threads = {transform.THREADS_LAKE_LOCAL}" in falsa.comandos


# --- CLI ---


def test_main_imprime_resumo(monkeypatch, capsys, resultado):
    monkeypatch.setattr(config, "validar", lambda *_: None)
    monkeypatch.setattr(transform.s3, "descrever_alvo", lambda: "alvo=local")
    monkeypatch.setattr(transform, "base_do_lake", lambda: "s3://natter-estagio/maria_comex")
    monkeypatch.setattr(transform.s3, "aguardar_lake", lambda **_: None)
    monkeypatch.setattr(transform, "transformar", lambda *a, **k: resultado)
    assert transform.main([]) == 0
    saida = capsys.readouterr().out
    assert "TOTAL exportacoes" in saida and "Nada foi gravado" in saida
    assert "dim_municipios 1234567" in saida


def test_main_erro_de_transformacao(monkeypatch, capsys):
    monkeypatch.setattr(config, "validar", lambda *_: None)
    monkeypatch.setattr(transform.s3, "descrever_alvo", lambda: "alvo=local")
    monkeypatch.setattr(transform, "base_do_lake", lambda: "s3://natter-estagio/maria_comex")
    monkeypatch.setattr(transform.s3, "aguardar_lake", lambda **_: None)

    def falha(*_, **__):
        raise ErroTransformacao("exportacoes: ano(s) [2030] não estão no lake")

    monkeypatch.setattr(transform, "transformar", falha)
    assert transform.main([]) == 1
    assert "ERRO: exportacoes: ano(s) [2030]" in capsys.readouterr().err


# --- NCM_SH.csv real (pulado se data/raw não existir) ---


@pytest.mark.skipif(not RAW_NCM.is_file(), reason="NCM_SH.csv ausente em data/raw")
def test_dim_ncm_real_igual_ao_pandas_no_grao_sh4():
    """O DuckDB sem modo estrito dá a mesma dim_ncm que a leitura validada do pandas."""
    import pandas as pd

    con = transform.conectar(lake=False)
    transform.carregar_produtos(con)
    transform._dim_ncm(con, config.RAW_DIR.as_posix())
    duck = con.execute(
        "SELECT co_sh4, no_sh4_por, co_sh2, co_secao FROM dim_ncm ORDER BY 1"
    ).fetchall()

    df = pd.read_csv(RAW_NCM, sep=";", encoding="latin-1", dtype=str, keep_default_na=False)
    esperado = (
        df.groupby("CO_SH4")
        .agg(no=("NO_SH4_POR", "first"), sh2=("CO_SH2", "first"), sec=("CO_NCM_SECROM", "first"))
        .reset_index()
    )
    esperado = [(r.CO_SH4, r.no.strip(), r.sh2, r.sec) for r in esperado.itertuples(index=False)]
    assert duck == sorted(esperado)
    assert len(duck) == 1274


def test_resumo_total_sem_linhas():
    vazio = transform.Resumo(base="x")
    assert vazio.total("exportacoes") == transform.TotalAno("exportacoes", 0, 0, 0, 0)


def test_imprimir_resumo_sem_orfaos(capsys):
    resumo = transform.Resumo(base="x", dimensoes={"dim_ncm": 1}, selecionados=0)
    transform.imprimir_resumo(resumo)
    assert "Órfãos: nenhum" in capsys.readouterr().out
