"""Qualidade e validação: checagens que provam que o banco está certo.

Cada checagem devolve ``Checagem`` (OK, FALHA ou pulada) e ``pipeline/04_validar.py`` sai
com código 1 se alguma falhar::

    1  Reconciliação lake × PostgreSQL (linhas, KG e FOB por fluxo, ano e SH4)
    2  Sem multiplicação na vw_comercio
    3  Integridade referencial (0 órfãos)
    4  Unicidade das chaves
    5  Totais oficiais (base sem filtro × *_TOTAIS_CONFERENCIA_MUN.csv)
    6  Sanidade de negócio (6a soja lidera, 6b preço da soja, 6c defasagem, 6d só SH4 escolhidos)
    7  Última carga registrada com sucesso (a idempotência é coberta por tests/test_load.py)
    8  Conferência externa na API pública do Comex Stat (opcional)

O lado DuckDB das checagens 1 e 5 é uma agregação **independente** dos CSV brutos do lake:
não passa pelo código de ``transform``, então um erro lá não se esconde aqui.
"""

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date

import duckdb
from sqlalchemy import Engine, text

from comex import fontes, load
from comex.db.models import FATOS as FATOS_VIEW
from comex.db.models import VIEW_COMERCIO
from comex.load import FATOS, faixas
from comex.produtos import PRODUTOS_SH4
from comex.transform import OPCOES_CSV

log = logging.getLogger(__name__)

SH4_SOJA_GRAO = "1201"
FAIXA_PRECO_SOJA = (300, 700)  # US$/t; medido 2010-2026: 344 a 591
DEFASAGEM_MESES = (1, 4)  # o MDIC publica o mês M no início de M+1
URL_API = "https://api-comexstat.mdic.gov.br/cities"  # base por município, a mesma do lake
FLUXO_API = {"exportacoes": "export", "importacoes": "import"}
ANO_API_PADRAO = 2023
CHAVES_DIMENSAO = {"dim_ncm": "co_sh4", "dim_paises": "co_pais", "dim_municipios": "co_mun"}
PK_FATO = "ano, mes, co_sh4, co_pais, co_mun"


@dataclass(frozen=True)
class Checagem:
    numero: str
    nome: str
    ok: bool | None  # None = pulada
    detalhe: str

    @property
    def rotulo(self) -> str:
        return {True: "OK", False: "FALHA", None: "PULADA"}[self.ok]


@dataclass(frozen=True)
class Grupo:
    """Totais de um fluxo, ano e SH4 lidos direto dos CSV do lake."""

    linhas: int  # linhas do arquivo
    chaves: int  # chaves (mês, país, município) distintas: o que vira linha no banco
    kg: int
    fob: int


Agregado = dict[tuple[str, int, str], Grupo]  # (fluxo, ano, SH4) -> Grupo


def _sql(valor: str) -> str:
    return "'" + valor.replace("'", "''") + "'"


def _uri(base: str, relativa: str) -> str:
    return f"{base.rstrip('/')}/{relativa}"


def _motivo(erro: Exception) -> str:
    """Tipo e primeira linha do erro, sem chaves do .env."""
    texto = str(erro).strip()
    return load.sem_segredos(f"{type(erro).__name__}: {texto.splitlines()[0] if texto else ''}")


def _fmt(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _exemplos(itens: list, limite: int = 5) -> str:
    mais = f" (+{len(itens) - limite})" if len(itens) > limite else ""
    return ", ".join(str(i) for i in itens[:limite]) + mais


def _consulta(engine: Engine, sql: str, **parametros) -> list:
    with engine.connect() as conn:
        return conn.execute(text(sql), parametros).all()


# --- Anos ---


def anos_no_banco(engine: Engine) -> dict[str, list[int]]:
    return {
        fluxo: [r[0] for r in _consulta(engine, f"SELECT DISTINCT ano FROM {t.name} ORDER BY 1")]
        for fluxo, t in FATOS.items()
    }


# --- Agregação independente do lake (checagens 1 e 5) ---


def agregar_lake(con: duckdb.DuckDBPyConnection, base: str, anos: dict[str, list[int]]) -> Agregado:
    """Uma leitura por fluxo de todos os SH4. Para os SH4 escolhidos, conta também as chaves
    distintas, que é o número de linhas que o banco deve ter depois do GROUP BY."""
    escolhidos = ", ".join(_sql(sh4) for sh4 in PRODUTOS_SH4)
    agregado: Agregado = {}
    for fluxo, lista in anos.items():
        if not lista:
            continue
        t = time.monotonic()
        arquivos = (
            "["
            + ", ".join(
                _sql(_uri(base, fontes.arquivo_mun(fluxo, ano).chave_lake)) for ano in lista
            )
            + "]"
        )
        linhas = con.execute(f"""
            SELECT CAST(CO_ANO AS INTEGER), SH4, count(*),
                   count(DISTINCT CASE WHEN SH4 IN ({escolhidos})
                       THEN (CAST(CO_MES AS INTEGER), CAST(CO_PAIS AS INTEGER),
                             CAST(CO_MUN AS INTEGER)) END),
                   sum(CAST(KG_LIQUIDO AS BIGINT)), sum(CAST(VL_FOB AS BIGINT))
            FROM read_csv({arquivos}, {OPCOES_CSV})
            GROUP BY ALL
        """).fetchall()  # caminhos escapados; SH4 de produtos.py
        for ano, sh4, n, chaves, kg, fob in linhas:
            agregado[(fluxo, int(ano), sh4)] = Grupo(int(n), int(chaves), int(kg), int(fob))
        log.info("%s %s: lake agregado em %.1f s", fluxo, faixas(lista), time.monotonic() - t)
    return agregado


def reconciliar(engine: Engine, agregado: Agregado, anos: dict[str, list[int]]) -> Checagem:
    """1. Por fluxo, ano e SH4 escolhido: linhas, KG e FOB do banco = os do lake."""
    nome = "Reconciliação lake × PostgreSQL"
    if not any(anos.values()):
        return Checagem("1", nome, False, "nenhum ano no banco: rode pipeline/03")
    divergencias, grupos, brutas, no_banco = [], 0, 0, 0
    for fluxo, lista in anos.items():
        if not lista:
            continue
        banco = {
            (int(ano), sh4): (int(n), int(kg), int(fob))
            for ano, sh4, n, kg, fob in _consulta(
                engine,
                f"SELECT ano, co_sh4, count(*), sum(kg_liquido), sum(vl_fob) "
                f"FROM {FATOS[fluxo].name} WHERE ano = ANY(:anos) GROUP BY 1, 2",
                anos=list(lista),
            )
        }
        lake = {
            (ano, sh4): (g.chaves, g.kg, g.fob)
            for (f, ano, sh4), g in agregado.items()
            if f == fluxo and ano in lista and sh4 in PRODUTOS_SH4
        }
        brutas += sum(g.linhas for (f, a, s), g in agregado.items()
                      if f == fluxo and a in lista and s in PRODUTOS_SH4)  # fmt: skip
        no_banco += sum(v[0] for v in banco.values())
        for chave in sorted(set(banco) | set(lake)):
            grupos += 1
            if banco.get(chave) != lake.get(chave):
                divergencias.append(
                    f"{fluxo} {chave[0]} SH4 {chave[1]}: banco {banco.get(chave)} × "
                    f"lake {lake.get(chave)}"
                )
    if divergencias:
        return Checagem(
            "1", nome, False, f"{len(divergencias)} grupo(s): {_exemplos(divergencias)}"
        )
    return Checagem(
        "1",
        nome,
        True,
        f"{grupos} grupos fluxo×ano×SH4 idênticos (linhas, KG e FOB); "
        f"{_fmt(brutas)} linhas no lake → {_fmt(no_banco)} no banco "
        f"({_fmt(brutas - no_banco)} chave(s) duplicada(s) somada(s))",
    )


def _totais_oficiais(con: duckdb.DuckDBPyConnection, base: str, fluxo: str) -> dict:
    nome = f"{fontes.FLUXOS[fluxo]}_TOTAIS_CONFERENCIA_MUN.csv"
    uri = _uri(base, fontes.chave_lake("conferencia", nome))
    linhas = con.execute(f"""
        SELECT CAST(CO_ANO AS INTEGER), CAST(NUMERO_LINHAS AS BIGINT),
               CAST(KG_LIQUIDO AS BIGINT), CAST(VL_FOB AS BIGINT)
        FROM read_csv({_sql(uri)}, {OPCOES_CSV})
    """).fetchall()  # caminho escapado
    return {int(ano): (int(n), int(kg), int(fob)) for ano, n, kg, fob in linhas}


def conferir_totais_oficiais(
    con: duckdb.DuckDBPyConnection, base: str, agregado: Agregado, anos: dict[str, list[int]]
) -> Checagem:
    """5. A base sem filtro (todos os SH4) soma o mesmo que os totais publicados pelo MDIC."""
    nome = "Totais oficiais (base sem filtro)"
    divergencias, arquivos = [], 0
    for fluxo, lista in anos.items():
        if not lista:
            continue
        oficiais = _totais_oficiais(con, base, fluxo)
        for ano in lista:
            arquivos += 1
            grupos = [g for (f, a, _), g in agregado.items() if f == fluxo and a == ano]
            lake = (sum(g.linhas for g in grupos), sum(g.kg for g in grupos),
                    sum(g.fob for g in grupos))  # fmt: skip
            if oficiais.get(ano) != lake:
                divergencias.append(f"{fluxo} {ano}: oficial {oficiais.get(ano)} × lake {lake}")
    if not arquivos:
        return Checagem("5", nome, False, "nenhum ano no banco: rode pipeline/03")
    if divergencias:
        return Checagem("5", nome, False, _exemplos(divergencias))
    return Checagem(
        "5", nome, True, f"{arquivos} arquivo(s) anuais: linhas, KG e FOB iguais aos oficiais"
    )


# --- Checagens só no PostgreSQL ---


def sem_multiplicacao(engine: Engine) -> Checagem:
    """2. A view tem exatamente as linhas (e o FOB) dos fatos: os JOINs não multiplicam."""
    nome = "Sem multiplicação na vw_comercio"
    view = {
        fluxo: (int(n), int(fob))
        for fluxo, n, fob in _consulta(
            engine,
            f"SELECT fluxo, count(*), coalesce(sum(vl_fob), 0) FROM {VIEW_COMERCIO} GROUP BY 1",
        )
    }
    divergencias, total = [], 0
    for rotulo, modelo in FATOS_VIEW.items():
        n, fob = _consulta(
            engine, f"SELECT count(*), coalesce(sum(vl_fob), 0) FROM {modelo.__tablename__}"
        )[0]
        total += n
        if view.get(rotulo, (0, 0)) != (int(n), int(fob)):
            divergencias.append(f"{rotulo}: view {view.get(rotulo)} × fato {(n, fob)}")
    if divergencias:
        return Checagem("2", nome, False, _exemplos(divergencias))
    return Checagem("2", nome, True, f"{_fmt(total)} linhas na view = soma dos dois fatos")


def integridade(engine: Engine) -> Checagem:
    """3. Todo código dos fatos existe na dimensão (as FKs garantem; aqui se confere)."""
    nome = "Integridade referencial"
    orfaos = []
    for tabela in FATOS.values():
        for dimensao, coluna in CHAVES_DIMENSAO.items():
            n = _consulta(
                engine,
                f"SELECT count(*) FROM {tabela.name} f WHERE NOT EXISTS "
                f"(SELECT 1 FROM {dimensao} d WHERE d.{coluna} = f.{coluna})",
            )[0][0]
            if n:
                orfaos.append(f"{tabela.name}.{coluna}: {n}")
    if orfaos:
        return Checagem("3", nome, False, f"linhas sem dimensão: {_exemplos(orfaos)}")
    return Checagem("3", nome, True, "0 órfãos (2 fatos × 3 dimensões)")


def unicidade(engine: Engine) -> Checagem:
    """4. Nenhuma chave repetida nos fatos (PK natural) nem nas dimensões."""
    nome = "Unicidade das chaves"
    alvos = [(t.name, PK_FATO) for t in FATOS.values()] + list(CHAVES_DIMENSAO.items())
    repetidas = []
    for tabela, chave in alvos:
        n = _consulta(
            engine,
            f"SELECT count(*) FROM (SELECT 1 FROM {tabela} GROUP BY {chave} HAVING count(*) > 1) r",
        )[0][0]
        if n:
            repetidas.append(f"{tabela}: {n}")
    if repetidas:
        return Checagem("4", nome, False, f"chaves repetidas: {_exemplos(repetidas)}")
    return Checagem("4", nome, True, f"nenhuma chave repetida em {len(alvos)} tabelas")


def soja_lidera(engine: Engine) -> Checagem:
    """6a. Em todo ano, o SH4 1201 (soja em grão) tem o maior FOB exportado."""
    nome = "Sanidade: soja em grão é o maior FOB exportado"
    linhas = _consulta(
        engine,
        "SELECT DISTINCT ON (ano) ano, co_sh4, sum(vl_fob) AS fob FROM fato_exportacoes "
        "GROUP BY ano, co_sh4 ORDER BY ano, fob DESC",
    )
    if not linhas:
        return Checagem("6a", nome, False, "sem exportações no banco")
    fora = [f"{ano}: {sh4}" for ano, sh4, _ in linhas if sh4 != SH4_SOJA_GRAO]
    if fora:
        return Checagem("6a", nome, False, f"outro SH4 lidera em {_exemplos(fora)}")
    return Checagem("6a", nome, True, f"1201 lidera em todos os {len(linhas)} anos")


def preco_soja(engine: Engine) -> Checagem:
    """6b. Preço médio da soja em grão exportada (US$/t) em faixa plausível, ano a ano."""
    minimo, maximo = FAIXA_PRECO_SOJA
    nome = f"Sanidade: preço da soja em grão entre {minimo} e {maximo} US$/t"
    linhas = _consulta(
        engine,
        "SELECT ano, sum(vl_fob) / (sum(kg_liquido) / 1000.0) FROM fato_exportacoes "
        "WHERE co_sh4 = :sh4 AND kg_liquido > 0 GROUP BY ano ORDER BY ano",
        sh4=SH4_SOJA_GRAO,
    )
    if not linhas:
        return Checagem("6b", nome, False, "sem exportação de soja em grão no banco")
    precos = {int(ano): float(p) for ano, p in linhas}
    fora = [f"{ano}: {p:.0f}" for ano, p in precos.items() if not minimo <= p <= maximo]
    if fora:
        return Checagem("6b", nome, False, f"fora da faixa: {_exemplos(fora)}")
    barato, caro = min(precos, key=precos.get), max(precos, key=precos.get)
    return Checagem(
        "6b",
        nome,
        True,
        f"de {precos[barato]:.0f} ({barato}) a {precos[caro]:.0f} ({caro}) US$/t",
    )


def defasagem(engine: Engine, hoje: date | None = None) -> Checagem:
    """6c. O mês mais recente no banco é coerente com a data de hoje (atraso de 1 a 4 meses)."""
    hoje = hoje or date.today()
    minimo, maximo = DEFASAGEM_MESES
    nome = "Sanidade: último mês carregado coerente com hoje"
    ultimo = _consulta(
        engine,
        "SELECT max(ano * 100 + mes) FROM (SELECT ano, mes FROM fato_exportacoes "
        "UNION ALL SELECT ano, mes FROM fato_importacoes) f",
    )[0][0]
    if ultimo is None:
        return Checagem("6c", nome, False, "banco sem fatos")
    ano, mes = divmod(int(ultimo), 100)
    if ano < hoje.year - 1:
        return Checagem(
            "6c", nome, None, f"último ano carregado é {ano}: só se confere com o ano corrente"
        )
    atraso = (hoje.year * 12 + hoje.month) - (ano * 12 + mes)
    detalhe = f"último mês {mes:02d}/{ano}, {atraso} mês(es) antes de {hoje:%m/%Y}"
    return Checagem(
        "6c", nome, minimo <= atraso <= maximo, f"{detalhe} (esperado {minimo}-{maximo})"
    )


def so_produtos_escolhidos(engine: Engine) -> Checagem:
    """6d. A dim_ncm marca exatamente os SH4 de produtos.py e os fatos só têm esses SH4."""
    nome = "Sanidade: fatos só com os SH4 escolhidos"
    marcados = {r[0] for r in _consulta(engine, "SELECT co_sh4 FROM dim_ncm WHERE selecionado")}
    nos_fatos = {
        r[0]
        for r in _consulta(
            engine,
            "SELECT co_sh4 FROM fato_exportacoes UNION SELECT co_sh4 FROM fato_importacoes",
        )
    }
    problemas = []
    if marcados != set(PRODUTOS_SH4):
        problemas.append(f"dim_ncm marca {sorted(marcados)} × produtos.py {sorted(PRODUTOS_SH4)}")
    if extras := sorted(nos_fatos - set(PRODUTOS_SH4)):
        problemas.append(f"SH4 não escolhidos nos fatos: {extras}")
    if problemas:
        return Checagem("6d", nome, False, "; ".join(problemas))
    return Checagem(
        "6d", nome, True, f"{len(nos_fatos)} SH4 nos fatos, todos entre os {len(marcados)} marcados"
    )


def ultima_carga(engine: Engine) -> Checagem:
    """7. A última execução registrada terminou com sucesso (nada pela metade)."""
    nome = "Última carga registrada com sucesso"
    linhas = _consulta(
        engine,
        "SELECT id, status, iniciado_em, anos, mensagem FROM etl_execucoes "
        "ORDER BY id DESC LIMIT 1",
    )
    if not linhas:
        return Checagem("7", nome, False, "nenhuma execução em etl_execucoes: rode pipeline/03")
    id_, status, inicio, anos, mensagem = linhas[0]
    detalhe = f"#{id_} de {inicio.astimezone():%d/%m/%Y %H:%M}: {status} ({anos})"
    if status != "sucesso":
        detalhe += f": {mensagem}" if mensagem else ""
    return Checagem("7", nome, status == "sucesso", detalhe)


# --- 8. Conferência externa ---


def conferir_api(
    engine: Engine,
    sessao,
    *,
    ano: int | None = None,
    sh4: str = SH4_SOJA_GRAO,
    fluxo: str = "exportacoes",
) -> Checagem:
    """8. Um número do banco contra a API pública do Comex Stat (base por município).

    Envia só o filtro (fluxo, período e SH4); nenhum dado do projeto ou do usuário.
    """
    anos = anos_no_banco(engine)[fluxo]
    if ano is None:
        ano = ANO_API_PADRAO if ANO_API_PADRAO in anos else max(anos, default=ANO_API_PADRAO)
    nome = f"Conferência na API do Comex Stat ({fluxo} SH4 {sh4} {ano})"
    if ano not in anos:
        return Checagem("8", nome, False, f"{ano} não está no banco")
    kg, fob = _consulta(
        engine,
        f"SELECT coalesce(sum(kg_liquido), 0), coalesce(sum(vl_fob), 0) FROM {FATOS[fluxo].name} "
        "WHERE ano = :ano AND co_sh4 = :sh4",
        ano=ano,
        sh4=sh4,
    )[0]
    corpo = {
        "flow": FLUXO_API[fluxo],
        "monthDetail": False,
        "period": {"from": f"{ano}-01", "to": f"{ano}-12"},
        "filters": [{"filter": "heading", "values": [sh4]}],
        "details": ["heading"],
        "metrics": ["metricFOB", "metricKG"],
    }
    resposta = sessao.post(URL_API, json=corpo, timeout=60)
    resposta.raise_for_status()
    itens = resposta.json()["data"]["list"]
    api_fob = sum(int(i["metricFOB"]) for i in itens)
    api_kg = sum(int(i["metricKG"]) for i in itens)
    detalhe = (
        f"banco US$ {_fmt(int(fob))} e {_fmt(int(kg))} kg; "
        f"API US$ {_fmt(api_fob)} e {_fmt(api_kg)} kg"
    )
    return Checagem("8", nome, (int(fob), int(kg)) == (api_fob, api_kg), detalhe)


# --- Execução ---


def _protegida(numero: str, nome: str, funcao: Callable[[], Checagem]) -> Checagem:
    """Erro inesperado numa checagem vira FALHA dela, e as outras continuam."""
    try:
        return funcao()
    except Exception as erro:
        log.debug("checagem %s falhou", numero, exc_info=True)
        return Checagem(numero, nome, False, _motivo(erro))


def executar_checagens(
    engine: Engine,
    *,
    con: duckdb.DuckDBPyConnection | None = None,
    base: str | None = None,
    anos: Iterable[int] | None = None,
    sessao_api=None,
    ano_api: int | None = None,
    hoje: date | None = None,
) -> list[Checagem]:
    """Todas as checagens. Sem ``con``/``base``, 1 e 5 ficam puladas; sem ``sessao_api``, a 8.

    ``anos`` limita 1 e 5 (padrão: os anos que estão no banco).
    """
    no_banco = anos_no_banco(engine)
    if anos is not None:
        pedidos = set(anos)
        no_banco = {f: sorted(pedidos) for f in no_banco}
    le_lake = con is not None and base is not None
    agregado: Agregado = {}
    erro_lake = ""
    if le_lake:
        try:
            agregado = agregar_lake(con, base, no_banco)
        except Exception as erro:  # lake fora, ano ausente...
            log.debug("agregação do lake falhou", exc_info=True)
            erro_lake = _motivo(erro)

    # (número, nome, motivo para pular ou None, checagem)
    plano: list[tuple[str, str, str | None, Callable[[], Checagem]]] = [
        ("1", "Reconciliação lake × PostgreSQL", None if le_lake else "--rapido",
         lambda: reconciliar(engine, agregado, no_banco)),
        ("2", "Sem multiplicação", None, lambda: sem_multiplicacao(engine)),
        ("3", "Integridade referencial", None, lambda: integridade(engine)),
        ("4", "Unicidade das chaves", None, lambda: unicidade(engine)),
        ("5", "Totais oficiais (base sem filtro)", None if le_lake else "--rapido",
         lambda: conferir_totais_oficiais(con, base, agregado, no_banco)),
        ("6a", "Sanidade: soja lidera", None, lambda: soja_lidera(engine)),
        ("6b", "Sanidade: preço da soja", None, lambda: preco_soja(engine)),
        ("6c", "Sanidade: defasagem", None, lambda: defasagem(engine, hoje)),
        ("6d", "Sanidade: só SH4 escolhidos", None, lambda: so_produtos_escolhidos(engine)),
        ("7", "Última carga", None, lambda: ultima_carga(engine)),
        ("8", "Conferência na API do Comex Stat",
         None if sessao_api is not None else "use --conferir-api",
         lambda: conferir_api(engine, sessao_api, ano=ano_api)),
    ]  # fmt: skip
    checagens = []
    for numero, nome, pular, funcao in plano:
        if pular:
            checagens.append(Checagem(numero, nome, None, f"pulada ({pular})"))
        elif erro_lake and numero in ("1", "5"):
            checagens.append(Checagem(numero, nome, False, f"lake: {erro_lake}"))
        else:
            checagens.append(_protegida(numero, nome, funcao))
    return checagens


def imprimir(checagens: list[Checagem]) -> bool:
    """Uma linha por checagem; devolve se nenhuma falhou."""
    for c in checagens:
        print(f"{c.rotulo:<6} {c.numero:<3} {c.nome}: {c.detalhe}")
    falhas = sum(1 for c in checagens if c.ok is False)
    puladas = sum(1 for c in checagens if c.ok is None)
    feitas = len(checagens) - puladas
    print(
        f"\n{feitas - falhas}/{feitas} checagem(ns) OK"
        + (f", {puladas} pulada(s)" if puladas else "")
    )
    return falhas == 0
