"""Etapa 03 (parte C): transformação com DuckDB lendo direto do data lake.

O DuckDB lê os CSV brutos do lake via httpfs (``s3://<bucket>/<prefixo>/...``), igual para o
lake local e para a AWS: o endpoint e as credenciais vêm de ``config.s3_settings()``. O
resultado fica numa conexão DuckDB em memória, com as tabelas de mesmo nome e colunas do
PostgreSQL, prontas para a carga da Fase 7::

    dim_ncm, dim_municipios, dim_paises, fato_exportacoes, fato_importacoes

Conferir sem gravar nada::

    python -m comex.transform                 # todos os anos do lake (a partir de ANO_INICIAL)
    python -m comex.transform --anos 2024-2025 --fluxos exportacoes

Decisões e evidências: docs/decisoes.md, seção "Transformação no DuckDB".
"""

import argparse
import logging
import re
import sys
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import duckdb
from botocore.exceptions import BotoCoreError, ClientError

from comex import config, fontes, s3
from comex.cli import configurar_log, parse_anos
from comex.config import S3Settings
from comex.produtos import PRODUTOS_SH4

log = logging.getLogger(__name__)

FLUXOS = tuple(fontes.FLUXOS)  # ("exportacoes", "importacoes")
TABELA_FATO = {"exportacoes": "fato_exportacoes", "importacoes": "fato_importacoes"}
DIMENSOES = ("dim_ncm", "dim_municipios", "dim_paises")
NOME_NAO_IDENTIFICADO = "NÃO IDENTIFICADO (cód. {codigo})"

OPCOES_CSV = "delim=';', header=true, all_varchar=true"
OPCOES_TABELAS = f"{OPCOES_CSV}, encoding='{fontes.ENCODING_TABELAS}'"
# NCM_SH.csv tem 3 linhas (SH6 441012, 870895, 950300) com aspas soltas na descrição do SH6,
# que derrubam o modo estrito. Sem ele, só 4 células de descrição de SH6 diferem do pandas;
# as colunas de SH4/SH2/seção, que são as usadas, saem idênticas (docs/decisoes.md).
OPCOES_NCM = f"{OPCOES_TABELAS}, strict_mode=false, quote='\"', escape='\"'"
# Lake local (MinIO atrás do proxy de portas do Docker Desktop): com as 24 threads padrão, as
# conexões simultâneas derrubam a vazão (5 arquivos: 18,7 s com 24 threads, 2,3 s com 4).
THREADS_LAKE_LOCAL = 4
_ANO_NO_CAMINHO = re.compile(r"/ano=(\d{4})/")


class ErroTransformacao(RuntimeError):
    """Dado fora do esperado ou lake inacessível: nada deve ser carregado."""


@dataclass(frozen=True)
class TotalAno:
    fluxo: str
    ano: int
    linhas: int
    kg_liquido: int
    vl_fob: int


@dataclass(frozen=True)
class Orfao:
    dimensao: str
    codigo: str
    linhas: int
    vl_fob: int


@dataclass
class Resumo:
    base: str
    anos: dict[str, list[int]] = field(default_factory=dict)
    totais: list[TotalAno] = field(default_factory=list)
    linhas_lidas: dict[str, int] = field(default_factory=dict)  # linhas dos SH4 escolhidos
    chaves_duplicadas: dict[str, int] = field(default_factory=dict)
    dimensoes: dict[str, int] = field(default_factory=dict)
    selecionados: int = 0
    orfaos: list[Orfao] = field(default_factory=list)
    segundos: float = 0.0

    def total(self, fluxo: str) -> TotalAno:
        linhas = [t for t in self.totais if t.fluxo == fluxo]
        return TotalAno(
            fluxo,
            0,
            sum(t.linhas for t in linhas),
            sum(t.kg_liquido for t in linhas),
            sum(t.vl_fob for t in linhas),
        )


@dataclass
class Transformacao:
    con: duckdb.DuckDBPyConnection
    resumo: Resumo


# --- Conexão ---


def _sql(valor: str) -> str:
    """Literal SQL com aspas escapadas."""
    return "'" + str(valor).replace("'", "''") + "'"


def _sql_secret(settings: S3Settings, escopo: str) -> str:
    """CREATE SECRET temporário (só em memória). Contém credenciais: nunca logar."""
    partes = [
        "TYPE s3",
        f"KEY_ID {_sql(settings.access_key)}",
        f"SECRET {_sql(settings.secret_key)}",
        f"REGION {_sql(settings.region)}",
        f"SCOPE {_sql(escopo)}",  # a credencial só vale dentro do prefixo do projeto
    ]
    if settings.session_token:
        partes.append(f"SESSION_TOKEN {_sql(settings.session_token)}")
    if settings.endpoint_url:
        url = urlsplit(settings.endpoint_url)
        partes += [
            f"ENDPOINT {_sql(url.netloc)}",
            "URL_STYLE 'path'",
            f"USE_SSL {'true' if url.scheme == 'https' else 'false'}",
        ]
    return f"CREATE OR REPLACE TEMPORARY SECRET lake ({', '.join(partes)})"


def base_do_lake() -> str:
    """``s3://<bucket>/<prefixo>`` (sem barra final)."""
    return s3.Destino.do_config().uri().rstrip("/")


def conectar(settings: S3Settings | None = None, *, lake: bool = True) -> duckdb.DuckDBPyConnection:
    """DuckDB em memória. Com ``lake=True``, carrega o httpfs e cria o secret do lake."""
    con = duckdb.connect()
    if not lake:
        return con
    try:
        con.execute("INSTALL httpfs")  # baixa só na primeira vez (~17 MB, ~/.duckdb)
        con.execute("LOAD httpfs")
    except duckdb.Error as erro:
        raise ErroTransformacao(f"não foi possível carregar o httpfs do DuckDB: {erro}") from erro
    settings = settings or config.s3_settings()
    if settings.is_local:
        con.execute(f"SET threads = {THREADS_LAKE_LOCAL}")
    try:
        con.execute(_sql_secret(settings, base_do_lake() + "/"))
    except duckdb.Error:
        # A mensagem do DuckDB pode repetir o comando, que contém a chave: não propagar.
        raise ErroTransformacao(
            "o DuckDB recusou o secret do lake (detalhes omitidos: o comando contém credenciais)"
        ) from None
    return con


# --- Anos e arquivos ---


def _uri(base: str, relativa: str) -> str:
    return f"{base.rstrip('/')}/{relativa}"


def anos_disponiveis(con: duckdb.DuckDBPyConnection, base: str, fluxo: str) -> list[int]:
    """Anos com o arquivo do fluxo no lake (``<fluxo>/ano=AAAA/<SIGLA>_AAAA_MUN.csv``)."""
    padrao = _uri(base, f"{fluxo}/ano=*/*.csv")
    anos = set()
    for (arquivo,) in con.execute("SELECT file FROM glob(?)", [padrao]).fetchall():
        caminho = arquivo.replace("\\", "/")
        achado = _ANO_NO_CAMINHO.search(caminho)
        if achado:
            ano = int(achado.group(1))
            if caminho.endswith(fontes.arquivo_mun(fluxo, ano).chave_lake):
                anos.add(ano)
    return sorted(anos)


def escolher_anos(
    con: duckdb.DuckDBPyConnection, base: str, fluxo: str, pedidos: Iterable[int] | None
) -> list[int]:
    """Anos pedidos (todos precisam existir) ou, sem pedido, os do lake dentro de config.anos()."""
    disponiveis = anos_disponiveis(con, base, fluxo)
    if pedidos is None:
        faixa = config.anos()
        escolhidos = [
            a
            for a in disponiveis
            if a >= faixa.inicial and (faixa.final is None or a <= faixa.final)
        ]
    else:
        escolhidos = sorted(set(pedidos))
        faltando = sorted(set(escolhidos) - set(disponiveis))
        if faltando:
            raise ErroTransformacao(
                f"{fluxo}: ano(s) {faltando} não estão no lake ({_uri(base, fluxo)}/); "
                "rode a captura e o envio (pipeline/01 e 02) antes"
            )
    if not escolhidos:
        raise ErroTransformacao(f"{fluxo}: nenhum arquivo no lake em {_uri(base, fluxo)}/")
    return escolhidos


# --- Produtos e dimensões ---


def carregar_produtos(con: duckdb.DuckDBPyConnection) -> None:
    """Tabela ``produtos`` a partir de ``PRODUTOS_SH4`` (seleção da Fase 4)."""
    con.execute(
        "CREATE OR REPLACE TABLE produtos ("
        "co_sh4 VARCHAR PRIMARY KEY, produto VARCHAR NOT NULL, categoria VARCHAR NOT NULL)"
    )
    con.executemany(
        "INSERT INTO produtos VALUES (?, ?, ?)",
        [(sh4, info["produto"], info["categoria"]) for sh4, info in PRODUTOS_SH4.items()],
    )


def _falhar_se(con: duckdb.DuckDBPyConnection, sql: str, mensagem: str, limite: int = 10) -> None:
    """Erro com até ``limite`` exemplos se a consulta devolver alguma linha."""
    linhas = con.execute(sql).fetchall()
    if linhas:
        exemplos = ", ".join(str(r[0] if len(r) == 1 else r) for r in linhas[:limite])
        mais = f" (+{len(linhas) - limite})" if len(linhas) > limite else ""
        raise ErroTransformacao(f"{mensagem}: {exemplos}{mais}")


def _dim_ncm(con: duckdb.DuckDBPyConnection, base: str) -> None:
    uri = _uri(base, fontes.chave_lake("dados_mestres", "NCM_SH.csv"))
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE _ncm_sh4 AS
        SELECT lpad(trim(CO_SH4), 4, '0') AS co_sh4,
               count(DISTINCT trim(NO_SH4_POR)) AS n_nomes,
               count(DISTINCT trim(CO_SH2)) AS n_sh2,
               count(DISTINCT trim(CO_NCM_SECROM)) AS n_secoes,
               any_value(trim(NO_SH4_POR)) AS no_sh4_por,
               any_value(nullif(trim(NO_SH4_ING), '')) AS no_sh4_ing,
               any_value(lpad(trim(CO_SH2), 2, '0')) AS co_sh2,
               any_value(nullif(trim(NO_SH2_POR), '')) AS no_sh2_por,
               any_value(nullif(trim(CO_NCM_SECROM), '')) AS co_secao,
               any_value(nullif(trim(NO_SEC_POR), '')) AS no_secao_por
        FROM read_csv({_sql(uri)}, {OPCOES_NCM})
        GROUP BY 1
    """)  # uri escapada por _sql
    _falhar_se(
        con,
        "SELECT co_sh4 FROM _ncm_sh4 WHERE n_nomes > 1 OR n_sh2 > 1 OR n_secoes > 1 ORDER BY 1",
        "NCM_SH.csv: SH4 com mais de um nome, SH2 ou seção",
    )
    _falhar_se(
        con,
        "SELECT co_sh4 FROM _ncm_sh4 WHERE NOT regexp_full_match(co_sh4, '[0-9]{4}') "
        "OR co_sh2 <> left(co_sh4, 2) ORDER BY 1",
        "NCM_SH.csv: SH4 inválido ou SH2 que não é prefixo do SH4",
    )
    con.execute("""
        CREATE OR REPLACE TABLE dim_ncm AS
        SELECT n.co_sh4, n.no_sh4_por, n.no_sh4_ing, n.co_sh2, n.no_sh2_por,
               n.co_secao, n.no_secao_por,
               p.produto, p.categoria, p.produto IS NOT NULL AS selecionado
        FROM _ncm_sh4 n LEFT JOIN produtos p ON p.co_sh4 = n.co_sh4
        ORDER BY n.co_sh4
    """)
    _falhar_se(
        con,
        "SELECT co_sh4 FROM produtos WHERE co_sh4 NOT IN (SELECT co_sh4 FROM dim_ncm) ORDER BY 1",
        "SH4 escolhido(s) em produtos.py ausente(s) do NCM_SH.csv",
    )


def _dim_municipios(con: duckdb.DuckDBPyConnection, base: str) -> None:
    uri = _uri(base, fontes.chave_lake("dados_mestres", "UF_MUN.csv"))
    con.execute(f"""
        CREATE OR REPLACE TABLE dim_municipios AS
        SELECT DISTINCT CAST(trim(CO_MUN_GEO) AS INTEGER) AS co_mun,
               trim(NO_MUN) AS no_mun,
               nullif(trim(NO_MUN_MIN), '') AS no_mun_min,
               upper(trim(SG_UF)) AS sg_uf
        FROM read_csv({_sql(uri)}, {OPCOES_TABELAS})
        ORDER BY co_mun
    """)
    _falhar_se(
        con,
        "SELECT co_mun FROM dim_municipios GROUP BY 1 HAVING count(*) > 1 ORDER BY 1",
        "UF_MUN.csv: município com mais de um nome ou UF",
    )


def _dim_paises(con: duckdb.DuckDBPyConnection, base: str) -> None:
    uri = _uri(base, fontes.chave_lake("dados_mestres", "PAIS.csv"))
    con.execute(f"""
        CREATE OR REPLACE TABLE dim_paises AS
        SELECT DISTINCT CAST(trim(CO_PAIS) AS INTEGER) AS co_pais,
               nullif(trim(CO_PAIS_ISOA3), '') AS co_pais_isoa3,
               nullif(trim(CO_PAIS_ISON3), '') AS co_pais_ison3,
               trim(NO_PAIS) AS no_pais,
               nullif(trim(NO_PAIS_ING), '') AS no_pais_ing
        FROM read_csv({_sql(uri)}, {OPCOES_TABELAS})
        ORDER BY co_pais
    """)
    _falhar_se(
        con,
        "SELECT co_pais FROM dim_paises GROUP BY 1 HAVING count(*) > 1 ORDER BY 1",
        "PAIS.csv: país com mais de uma linha",
    )


def transformar_dimensoes(con: duckdb.DuckDBPyConnection, base: str) -> None:
    """``dim_ncm`` (grão SH4, com a marcação dos produtos), ``dim_municipios``, ``dim_paises``."""
    _dim_ncm(con, base)
    _dim_municipios(con, base)
    _dim_paises(con, base)


# --- Fatos ---


def transformar_fatos(
    con: duckdb.DuckDBPyConnection, base: str, fluxo: str, anos: Sequence[int]
) -> tuple[int, int]:
    """Cria ``fato_<fluxo>`` com os SH4 escolhidos. Devolve (linhas lidas, chaves duplicadas).

    O filtro de SH4 é aplicado na leitura: só as linhas dos produtos ficam em memória.
    """
    tabela = TABELA_FATO[fluxo]
    arquivos = [_uri(base, fontes.arquivo_mun(fluxo, ano).chave_lake) for ano in anos]
    lista = "[" + ", ".join(_sql(a) for a in arquivos) + "]"
    con.execute(f"""
        CREATE OR REPLACE TABLE {tabela} AS
        SELECT CAST(CO_ANO AS SMALLINT) AS ano,
               CAST(CO_MES AS SMALLINT) AS mes,
               lpad(trim(SH4), 4, '0') AS co_sh4,
               CAST(CO_PAIS AS INTEGER) AS co_pais,
               CAST(CO_MUN AS INTEGER) AS co_mun,
               min(upper(trim(SG_UF_MUN))) AS sg_uf_mun,
               CAST(sum(CAST(KG_LIQUIDO AS BIGINT)) AS BIGINT) AS kg_liquido,
               CAST(sum(CAST(VL_FOB AS BIGINT)) AS BIGINT) AS vl_fob,
               count(*) AS _linhas,
               count(DISTINCT upper(trim(SG_UF_MUN))) AS _ufs,
               count(*) FILTER (
                   WHERE trim(CO_ANO) <> regexp_extract(replace(filename, '\\', '/'),
                                                        '/ano=([0-9]{{4}})/', 1)
               ) AS _fora_do_arquivo
        FROM read_csv({lista}, {OPCOES_CSV}, filename=true)
        WHERE lpad(trim(SH4), 4, '0') IN (SELECT co_sh4 FROM produtos)
        GROUP BY ALL
        ORDER BY ano, mes, co_sh4, co_pais, co_mun
    """)  # tabela constante; caminhos escapados

    lista_anos = ", ".join(str(a) for a in anos)
    _falhar_se(
        con,
        f"SELECT DISTINCT ano FROM {tabela} "
        f"WHERE _fora_do_arquivo > 0 OR ano NOT IN ({lista_anos})",
        f"{fluxo}: linhas com ano diferente do arquivo/partição",
    )
    _falhar_se(
        con,
        f"SELECT (ano, mes, co_sh4, co_pais, co_mun) FROM {tabela} WHERE _ufs > 1",
        f"{fluxo}: mesmo município com mais de uma UF na mesma chave",
    )
    _falhar_se(
        con,
        f"SELECT (ano, mes) FROM {tabela} WHERE mes NOT BETWEEN 1 AND 12",
        f"{fluxo}: mês fora de 1-12",
    )
    _falhar_se(
        con,
        f"SELECT (ano, mes, co_sh4, co_pais, co_mun, kg_liquido, vl_fob) FROM {tabela} "
        "WHERE vl_fob < 0 OR kg_liquido < 0",
        f"{fluxo}: KG ou FOB negativo (o CHECK do banco recusaria)",
    )
    lidas, duplicadas = con.execute(
        f"SELECT coalesce(sum(_linhas), 0), count(*) FILTER (WHERE _linhas > 1) FROM {tabela}"
    ).fetchone()
    con.execute(
        f"ALTER TABLE {tabela} DROP COLUMN _linhas; ALTER TABLE {tabela} DROP COLUMN _ufs; "
        f"ALTER TABLE {tabela} DROP COLUMN _fora_do_arquivo"
    )
    return int(lidas), int(duplicadas)


# --- Órfãos ---

# Dimensão -> coluna do fato. SH4 órfão não deveria existir: os fatos são filtrados pelos SH4
# de produtos, e todos eles foram exigidos na dim_ncm.
_CHAVES = {"dim_municipios": "co_mun", "dim_paises": "co_pais", "dim_ncm": "co_sh4"}


def tratar_orfaos(con: duckdb.DuckDBPyConnection, fatos: Iterable[str]) -> list[Orfao]:
    """Códigos do fato ausentes da dimensão viram membros "NÃO IDENTIFICADO (cód. X)".

    A linha do fato nunca é descartada (perderia FOB). Devolve o que foi inserido.
    """
    fatos = list(fatos)
    if not fatos:
        return []
    uniao = " UNION ALL ".join(
        f"SELECT co_mun, co_pais, co_sh4, sg_uf_mun, vl_fob FROM {f}" for f in fatos
    )
    orfaos: list[Orfao] = []
    for dimensao, coluna in _CHAVES.items():
        linhas = con.execute(f"""
            SELECT f.{coluna} AS codigo, min(f.sg_uf_mun) AS uf,
                   count(*) AS linhas, CAST(sum(f.vl_fob) AS BIGINT) AS fob
            FROM ({uniao}) f ANTI JOIN {dimensao} d ON d.{coluna} = f.{coluna}
            GROUP BY 1 ORDER BY 1
        """).fetchall()  # nomes constantes
        if not linhas:
            continue
        if dimensao == "dim_ncm":
            raise ErroTransformacao(
                f"SH4 dos fatos ausente(s) da dim_ncm: {[r[0] for r in linhas]}"
            )
        for codigo, uf, n, fob in linhas:
            nome = NOME_NAO_IDENTIFICADO.format(codigo=codigo)
            if dimensao == "dim_municipios":
                con.execute(
                    "INSERT INTO dim_municipios VALUES (?, ?, ?, ?)", [codigo, nome, nome, uf]
                )
            else:
                con.execute(
                    "INSERT INTO dim_paises VALUES (?, NULL, NULL, ?, NULL)", [codigo, nome]
                )
            orfaos.append(Orfao(dimensao, str(codigo), int(n), int(fob or 0)))
            log.warning(
                "%s: código %s ausente; inserido como %r (%d linha(s), FOB US$ %s)",
                dimensao, codigo, nome, n, f"{fob or 0:,}",
            )  # fmt: skip
    return orfaos


# --- Orquestração ---


def transformar(
    anos: Iterable[int] | None = None,
    fluxos: Sequence[str] = FLUXOS,
    *,
    base: str | None = None,
    con: duckdb.DuckDBPyConnection | None = None,
) -> Transformacao:
    """Lê do lake (ou de ``base``), trata e deixa as tabelas prontas para a carga."""
    inicio = time.monotonic()
    base = base or base_do_lake()
    con = con or conectar()
    pedidos = None if anos is None else list(anos)
    resumo = Resumo(base=base)

    carregar_produtos(con)
    t = time.monotonic()
    transformar_dimensoes(con, base)
    log.info("dimensões lidas de %s/dados_mestres/ em %.1f s", base, time.monotonic() - t)

    for fluxo in fluxos:
        resumo.anos[fluxo] = escolher_anos(con, base, fluxo, pedidos)
        t = time.monotonic()
        lidas, duplicadas = transformar_fatos(con, base, fluxo, resumo.anos[fluxo])
        resumo.linhas_lidas[fluxo] = lidas
        resumo.chaves_duplicadas[fluxo] = duplicadas
        anos_txt = f"{resumo.anos[fluxo][0]}-{resumo.anos[fluxo][-1]}"
        log.info(
            "%s %s: %d linhas dos SH4 escolhidos em %.1f s (%d chave(s) duplicada(s))",
            fluxo, anos_txt, lidas, time.monotonic() - t, duplicadas,
        )  # fmt: skip
        for ano, n, kg, fob in con.execute(
            f"SELECT ano, count(*), sum(kg_liquido), sum(vl_fob) FROM {TABELA_FATO[fluxo]} "
            "GROUP BY ano ORDER BY ano"
        ).fetchall():
            resumo.totais.append(TotalAno(fluxo, int(ano), int(n), int(kg), int(fob)))

    resumo.orfaos = tratar_orfaos(con, [TABELA_FATO[f] for f in fluxos])
    for dimensao in DIMENSOES:
        resumo.dimensoes[dimensao] = con.execute(f"SELECT count(*) FROM {dimensao}").fetchone()[0]
    resumo.selecionados = con.execute("SELECT count(*) FROM dim_ncm WHERE selecionado").fetchone()[
        0
    ]
    resumo.segundos = time.monotonic() - inicio
    return Transformacao(con=con, resumo=resumo)


# --- CLI ---


def imprimir_resumo(resumo: Resumo) -> None:
    print(f"\n{'fluxo':<12} {'ano':>4} {'linhas':>9} {'KG líquido':>18} {'FOB (US$)':>18}")
    for t in resumo.totais:
        print(f"{t.fluxo:<12} {t.ano:>4} {t.linhas:>9,} {t.kg_liquido:>18,} {t.vl_fob:>18,}")
    for fluxo in resumo.anos:
        tot = resumo.total(fluxo)
        print(
            f"{'TOTAL ' + fluxo:<17} {tot.linhas:>9,} {tot.kg_liquido:>18,} {tot.vl_fob:>18,}"
            f"   (US$ {tot.vl_fob / 1e9:,.2f} bi)"
        )
    duplicadas = sum(resumo.chaves_duplicadas.values())
    print(f"\nChaves duplicadas na fonte (somadas): {duplicadas}")
    if resumo.orfaos:
        print("Órfãos inseridos como NÃO IDENTIFICADO:")
        for o in resumo.orfaos:
            print(f"  {o.dimensao} {o.codigo}: {o.linhas} linha(s), FOB US$ {o.vl_fob:,}")
    else:
        print("Órfãos: nenhum (todo código dos fatos existe nas dimensões)")
    dims = ", ".join(f"{d} {n:,}" for d, n in resumo.dimensoes.items())
    print(f"Dimensões: {dims} ({resumo.selecionados} SH4 selecionados)")
    print(f"Tempo: {resumo.segundos:.1f} s. Nada foi gravado (a carga é a Fase 7).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m comex.transform",
        description="Lê o lake com DuckDB, filtra soja/milho/algodão e confere (não grava).",
    )
    parser.add_argument("--anos", type=parse_anos, help="AAAA ou AAAA-AAAA (padrão: todos)")
    parser.add_argument("--fluxos", nargs="+", choices=FLUXOS, default=list(FLUXOS))
    parser.add_argument("--timeout", type=float, default=30, help="espera pelo lake (s)")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args(argv)
    configurar_log(args.verbose)

    try:
        config.validar("s3", "anos")
        print(f"Lendo de: {s3.descrever_alvo()} ({base_do_lake()}/)", flush=True)
        s3.aguardar_lake(timeout=args.timeout)
        resultado = transformar(args.anos, args.fluxos)
    except config.ConfigError as erro:
        print(erro, file=sys.stderr)
        return 1
    except (s3.LakeIndisponivel, ErroTransformacao) as erro:
        print(f"ERRO: {erro}", file=sys.stderr)
        return 1
    except (ClientError, BotoCoreError) as erro:
        print(f"ERRO ao acessar o lake: {type(erro).__name__}", file=sys.stderr)
        return 1
    except duckdb.Error as erro:
        print(f"ERRO no DuckDB: {erro}", file=sys.stderr)
        return 1
    imprimir_resumo(resultado.resumo)
    return 0


if __name__ == "__main__":
    sys.exit(main())
