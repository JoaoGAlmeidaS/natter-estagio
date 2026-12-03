"""Consultas do painel (Etapa 04): todo o SQL do Streamlit fica aqui.

Regras:
- **Valores sempre vinculados.** Nenhum valor de filtro entra no texto do SQL; as únicas partes
  dinâmicas (colunas do filtro, nível da tabela) vêm de dicionários fixos deste módulo.
- **Agregação no PostgreSQL**, via ``vw_comercio``: só o resultado vai para o pandas.
- Não importa o Streamlit: o app (``app/streamlit_app.py``) cuida de cache e tela, e estas
  funções são testadas contra o banco real em ``tests/test_consultas.py``.
"""

from dataclasses import dataclass, replace
from datetime import datetime

import pandas as pd
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from comex import config
from comex.db.engine import descrever
from comex.db.models import FATOS, VIEW_COMERCIO
from comex.produtos import PRODUTOS

FLUXOS = tuple(FATOS)  # ("Exportação", "Importação"), como na coluna fluxo da view
EXPORTACAO, IMPORTACAO = FLUXOS
ROTULOS_UF = {"ND": "ND – não declarada", "EX": "EX – exterior"}
MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")
MESES_LONGOS = ("janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
                "setembro", "outubro", "novembro", "dezembro")  # fmt: skip
_NOME_MUN = "coalesce(m.no_mun_min, m.no_mun)"  # nome com acentos, se a fonte trouxer
ISO_SEM_PAIS = "ZZZ"  # códigos especiais (provisão de navios etc.): fora do mapa

# Campo de Filtros -> coluna da view (lista fixa: só estes nomes entram no SQL).
_COLUNAS_FILTRO = {
    "fluxos": "fluxo",
    "produtos": "produto",
    "categorias": "categoria",
    "meses": "mes",
    "ufs": "sg_uf_mun",
    "municipios": "co_mun",
}
# Nível da aba Dados -> colunas do GROUP BY (lista fixa).
NIVEIS_TABELA = {
    "anual": ("ano", "fluxo", "produto", "categoria", "co_sh4", "no_sh4_por"),
    "municipio": ("ano", "fluxo", "produto", "categoria", "co_sh4", "sg_uf", "no_mun"),
    "detalhado": ("ano", "mes", "fluxo", "produto", "categoria", "co_sh4", "sg_uf", "no_mun",
                  "no_pais"),
}  # fmt: skip


# --- Tipos ---


@dataclass(frozen=True)
class Filtros:
    """Tupla vazia = todos. ``ate`` (ano, mês) corta os meses posteriores (período anterior)."""

    fluxos: tuple[str, ...] = ()
    produtos: tuple[str, ...] = ()
    categorias: tuple[str, ...] = ()
    ano_inicio: int | None = None
    ano_fim: int | None = None
    meses: tuple[int, ...] = ()
    ufs: tuple[str, ...] = ()
    municipios: tuple[int, ...] = ()
    ate: tuple[int, int] | None = None


@dataclass(frozen=True)
class Estado:
    codigo: str  # ok | sem_conexao | sem_schema | vazio
    mensagem: str
    comando: str | None = None

    @property
    def ok(self) -> bool:
        return self.codigo == "ok"


@dataclass(frozen=True)
class Opcoes:
    ano_min: int
    ano_max: int
    ultimo_mes: int  # último mês com dado no ano_max
    ufs: tuple[str, ...]
    produtos: tuple[str, ...]
    categorias: tuple[tuple[str, str], ...]  # (produto, categoria)

    @property
    def ano_parcial(self) -> bool:
        return self.ultimo_mes < 12

    def categorias_de(self, produtos: tuple[str, ...] | list[str] = ()) -> list[str]:
        """Categorias dos produtos escolhidos (todos, se nenhum), sem repetir."""
        vistas: list[str] = []
        for produto, categoria in self.categorias:
            if (not produtos or produto in produtos) and categoria not in vistas:
                vistas.append(categoria)
        return vistas


@dataclass(frozen=True)
class Kpi:
    fob: int
    kg: int
    paises: int
    municipios: int

    @property
    def preco(self) -> float | None:
        """US$ por tonelada."""
        return self.fob / self.kg * 1000 if self.kg else None


@dataclass(frozen=True)
class UltimaCarga:
    id: int
    finalizado_em: datetime
    anos: str | None


# --- Conexão e estado ---


def criar_engine() -> Engine:
    """Engine do app: ``connect_timeout`` curto para a tela não travar com o banco fora."""
    return create_engine(config.PG_URL, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def estado_do_banco(engine: Engine) -> Estado:
    """Diz se o painel tem o que mostrar e, se não, o que rodar."""
    try:
        with engine.connect() as conn:
            if conn.execute(text("SELECT to_regclass(:v)"), {"v": VIEW_COMERCIO}).scalar() is None:
                return Estado(
                    "sem_schema",
                    "O banco ainda não tem as tabelas do projeto.",
                    "python pipeline/run_all.py",
                )
            tem_dados = conn.execute(
                text(f"SELECT EXISTS (SELECT 1 FROM {VIEW_COMERCIO})")  # nome constante
            ).scalar()
    except SQLAlchemyError as erro:
        motivo = str(getattr(erro, "orig", None) or erro).strip().splitlines()
        return Estado(
            "sem_conexao",
            f"O PostgreSQL não respondeu ({descrever(engine)}): {motivo[0] if motivo else ''}",
            "docker compose up -d postgres",
        )
    if not tem_dados:
        return Estado(
            "vazio",
            "As tabelas existem, mas estão vazias: o pipeline ainda não carregou dados.",
            "python pipeline/run_all.py",
        )
    return Estado("ok", "")


# --- SQL ---


def _onde(f: Filtros, ignorar: tuple[str, ...] = ()) -> tuple[str, dict]:
    """``WHERE`` com colunas fixas e valores vinculados."""
    partes, params = [], {}
    for campo, coluna in _COLUNAS_FILTRO.items():
        valores = getattr(f, campo)
        if valores and campo not in ignorar:
            partes.append(f"{coluna} = ANY(:{campo})")
            params[campo] = list(valores)
    if f.ano_inicio is not None:
        partes.append("ano >= :ano_inicio")
        params["ano_inicio"] = f.ano_inicio
    if f.ano_fim is not None:
        partes.append("ano <= :ano_fim")
        params["ano_fim"] = f.ano_fim
    if f.ate is not None:
        partes.append("ano * 100 + mes <= :ate")
        params["ate"] = f.ate[0] * 100 + f.ate[1]
    return ("WHERE " + " AND ".join(partes) if partes else ""), params


def _df(engine: Engine, sql: str, params: dict | None = None) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})


def opcoes(engine: Engine) -> Opcoes:
    """Limites dos filtros, lidos do banco."""
    with engine.connect() as conn:
        ano_min, ano_max = conn.execute(
            text(f"SELECT min(ano), max(ano) FROM {VIEW_COMERCIO}")
        ).one()
        ultimo_mes = conn.execute(
            text(f"SELECT max(mes) FROM {VIEW_COMERCIO} WHERE ano = :ano"), {"ano": ano_max}
        ).scalar()
        ufs = [r[0] for r in conn.execute(text(f"SELECT DISTINCT sg_uf_mun FROM {VIEW_COMERCIO}"))]
        pares = conn.execute(
            text("SELECT DISTINCT produto, categoria FROM dim_ncm WHERE selecionado")
        ).all()
    ordem = {p: i for i, p in enumerate(PRODUTOS)}
    pares = sorted(pares, key=lambda r: (ordem.get(r[0], 99), r[1]))
    produtos = tuple(dict.fromkeys(p for p, _ in pares))
    ufs = sorted(ufs, key=lambda uf: (uf in ROTULOS_UF, uf))  # ND e EX no fim
    return Opcoes(int(ano_min), int(ano_max), int(ultimo_mes), tuple(ufs), produtos,
                  tuple((p, c) for p, c in pares))  # fmt: skip


def municipios(engine: Engine, ufs: tuple[str, ...] = ()) -> pd.DataFrame:
    """Municípios que aparecem nos fatos (das UFs escolhidas, ou todos): co_mun, rotulo.

    O rótulo usa o nome com acentos (``no_mun_min``, "Paranaguá (PR)") quando a fonte o traz.
    """
    filtro = "AND m.sg_uf = ANY(:ufs)" if ufs else ""
    return _df(
        engine,
        f"""SELECT m.co_mun, {_NOME_MUN} || ' (' || m.sg_uf || ')' AS rotulo
            FROM dim_municipios m
            WHERE (EXISTS (SELECT 1 FROM fato_exportacoes f WHERE f.co_mun = m.co_mun)
                   OR EXISTS (SELECT 1 FROM fato_importacoes f WHERE f.co_mun = m.co_mun))
                  {filtro}
            ORDER BY m.no_mun, m.sg_uf""",
        {"ufs": list(ufs)} if ufs else {},
    )


def kpis(engine: Engine, f: Filtros) -> dict[str, Kpi]:
    """FOB, KG, países e municípios por fluxo (fluxo sem linhas não aparece)."""
    onde, params = _onde(f)
    df = _df(
        engine,
        f"""SELECT fluxo, sum(vl_fob)::bigint AS fob, sum(kg_liquido)::bigint AS kg,
                   count(DISTINCT co_pais) AS paises, count(DISTINCT co_mun) AS municipios
            FROM {VIEW_COMERCIO} {onde} GROUP BY fluxo""",
        params,
    )
    return {
        r.fluxo: Kpi(int(r.fob), int(r.kg), int(r.paises), int(r.municipios))
        for r in df.itertuples(index=False)
    }


def periodo_anterior(f: Filtros, op: Opcoes) -> Filtros | None:
    """Os mesmos meses, N anos antes (N = anos da seleção).

    Se a seleção termina no ano parcial, o período anterior também para no último mês
    publicado (ex.: 2026 jan–out × 2025 jan–out). ``None`` se ele começaria antes da base.
    """
    inicio = op.ano_min if f.ano_inicio is None else f.ano_inicio
    fim = op.ano_max if f.ano_fim is None else f.ano_fim
    n = fim - inicio + 1
    if inicio - n < op.ano_min:
        return None
    corte = (fim - n, op.ultimo_mes) if fim == op.ano_max and op.ano_parcial else None
    return replace(f, ano_inicio=inicio - n, ano_fim=fim - n, ate=corte)


def descrever_periodo(f: Filtros) -> str:
    """``"2019–2025"``, ``"2025"`` ou ``"2025 (até out)"``."""
    anos = str(f.ano_inicio) if f.ano_inicio == f.ano_fim else f"{f.ano_inicio}–{f.ano_fim}"
    return anos + (f" (até {MESES[f.ate[1] - 1]})" if f.ate else "")


def serie_anual(engine: Engine, f: Filtros) -> pd.DataFrame:
    onde, params = _onde(f)
    return _df(
        engine,
        f"""SELECT ano, fluxo, produto, sum(vl_fob)::bigint AS fob, sum(kg_liquido)::bigint AS kg
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""",
        params,
    )


def sazonalidade(engine: Engine, f: Filtros) -> pd.DataFrame:
    onde, params = _onde(f)
    return _df(
        engine,
        f"""SELECT ano, mes, sum(vl_fob)::bigint AS fob
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )


def top_paises(engine: Engine, f: Filtros, n: int = 10) -> pd.DataFrame:
    onde, params = _onde(f)
    return _df(
        engine,
        f"""SELECT no_pais, co_pais_isoa3, sum(vl_fob)::bigint AS fob,
                   sum(kg_liquido)::bigint AS kg
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1, 2 ORDER BY fob DESC, no_pais LIMIT :n""",
        params | {"n": n},
    )


def mapa_paises(engine: Engine, f: Filtros) -> pd.DataFrame:
    """FOB por país com código ISO (sem os códigos especiais ``ZZZ`` e os não identificados)."""
    onde, params = _onde(f)
    condicao = ("AND" if onde else "WHERE") + " co_pais_isoa3 IS NOT NULL AND co_pais_isoa3 <> :zzz"
    return _df(
        engine,
        f"""SELECT co_pais_isoa3, no_pais, sum(vl_fob)::bigint AS fob
            FROM {VIEW_COMERCIO} {onde} {condicao} GROUP BY 1, 2 ORDER BY fob DESC""",
        params | {"zzz": ISO_SEM_PAIS},
    )


def rotulo_uf(uf: str) -> str:
    return ROTULOS_UF.get(uf, uf)


def top_municipios(engine: Engine, f: Filtros, n: int = 15) -> pd.DataFrame:
    onde, params = _onde(f)
    df = _df(
        engine,
        f"""SELECT t.co_mun, coalesce({_NOME_MUN}, t.no_mun) AS no_mun, t.sg_uf, t.fob, t.kg
            FROM (SELECT co_mun, no_mun, sg_uf, sum(vl_fob)::bigint AS fob,
                         sum(kg_liquido)::bigint AS kg
                  FROM {VIEW_COMERCIO} {onde}
                  GROUP BY 1, 2, 3 ORDER BY fob DESC, no_mun LIMIT :n) t
            LEFT JOIN dim_municipios m USING (co_mun)
            ORDER BY t.fob DESC, t.no_mun""",
        params | {"n": n},
    )
    df["rotulo"] = df["no_mun"] + " (" + df["sg_uf"] + ")"
    return df


def por_uf(engine: Engine, f: Filtros) -> pd.DataFrame:
    onde, params = _onde(f)
    df = _df(
        engine,
        f"""SELECT sg_uf_mun AS sg_uf, sum(vl_fob)::bigint AS fob, sum(kg_liquido)::bigint AS kg,
                   count(DISTINCT co_mun) AS municipios
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1 ORDER BY fob DESC, 1""",
        params,
    )
    df["rotulo"] = df["sg_uf"].map(rotulo_uf)
    return df


def exp_imp_por_ano(engine: Engine, f: Filtros) -> pd.DataFrame:
    """Os dois fluxos por ano (ignora o filtro de fluxo)."""
    onde, params = _onde(f, ignorar=("fluxos",))
    return _df(
        engine,
        f"""SELECT ano, fluxo, sum(vl_fob)::bigint AS fob
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1, 2 ORDER BY 1, 2""",
        params,
    )


def saldo_por_produto(engine: Engine, f: Filtros) -> pd.DataFrame:
    """Exportação, importação e saldo (exp − imp) por produto (ignora o filtro de fluxo)."""
    onde, params = _onde(f, ignorar=("fluxos",))
    df = _df(
        engine,
        f"""SELECT produto,
                   coalesce(sum(vl_fob) FILTER (WHERE fluxo = :exp), 0)::bigint AS exportacao,
                   coalesce(sum(vl_fob) FILTER (WHERE fluxo = :imp), 0)::bigint AS importacao
            FROM {VIEW_COMERCIO} {onde} GROUP BY 1""",
        params | {"exp": EXPORTACAO, "imp": IMPORTACAO},
    )
    df["saldo"] = df["exportacao"] - df["importacao"]
    ordem = {p: i for i, p in enumerate(PRODUTOS)}
    return df.sort_values("produto", key=lambda s: s.map(ordem)).reset_index(drop=True)


def tabela(engine: Engine, f: Filtros, nivel: str = "anual") -> pd.DataFrame:
    """Dados filtrados no nível escolhido (``NIVEIS_TABELA``), com FOB e KG somados."""
    colunas = ", ".join(NIVEIS_TABELA[nivel])  # KeyError para nível fora da lista
    onde, params = _onde(f)
    return _df(
        engine,
        f"""SELECT {colunas}, sum(vl_fob)::bigint AS vl_fob, sum(kg_liquido)::bigint AS kg_liquido
            FROM {VIEW_COMERCIO} {onde} GROUP BY {colunas} ORDER BY {colunas}""",
        params,
    )


def ultima_carga(engine: Engine) -> UltimaCarga | None:
    with engine.connect() as conn:
        linha = conn.execute(
            text(
                "SELECT id, finalizado_em, anos FROM etl_execucoes WHERE status = 'sucesso' "
                "ORDER BY id DESC LIMIT 1"
            )
        ).first()
    return UltimaCarga(*linha) if linha else None


def sh4_usados(engine: Engine) -> pd.DataFrame:
    df = _df(
        engine,
        "SELECT co_sh4, no_sh4_por, produto, categoria FROM dim_ncm WHERE selecionado",
    )
    df["_ordem"] = df["produto"].map({p: i for i, p in enumerate(PRODUTOS)})
    return df.sort_values(["_ordem", "co_sh4"]).drop(columns="_ordem").reset_index(drop=True)


# --- Formatação (vírgula decimal) ---


def _br(valor: float, casas: int = 0) -> str:
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _escala(valor: float) -> str:
    """Valor já dividido pela escala (bi, mi, mil): uma casa abaixo de 1.000, nenhuma acima
    ("158,3"; "2.014"), para caber nos KPIs."""
    return _br(valor, 1 if abs(valor) < 1000 else 0)


def formatar_dolar(valor: float, unidade: bool = True) -> str:
    """US$ em bi/mi (uma casa) a partir de 1 milhão; abaixo, o valor inteiro.

    ``unidade=False`` tira o "US$ " (nos KPIs a unidade vai no rótulo, para o valor caber)."""
    if abs(valor) >= 1e9:
        texto = f"{_escala(valor / 1e9)} bi"
    elif abs(valor) >= 1e6:
        texto = f"{_escala(valor / 1e6)} mi"
    else:
        texto = _br(valor)
    return f"US$ {texto}" if unidade else texto


def formatar_toneladas(kg: float, unidade: bool = True) -> str:
    """Peso líquido em milhões, milhares ou unidades de toneladas (``unidade=False``: sem " t")."""
    toneladas = kg / 1000
    if abs(toneladas) >= 1e6:
        texto = f"{_escala(toneladas / 1e6)} mi"
    elif abs(toneladas) >= 1000:
        texto = f"{_escala(toneladas / 1000)} mil"
    else:
        texto = _br(toneladas, 1)
    return f"{texto} t" if unidade else texto


def formatar_inteiro(valor: int) -> str:
    return _br(valor)


def formatar_diferenca(atual: int, anterior: int | None) -> str | None:
    """``"+1.234"`` (delta de contagens no st.metric); None sem base de comparação."""
    if anterior is None:
        return None
    diferenca = atual - anterior
    return ("+" if diferenca >= 0 else "-") + _br(abs(diferenca))


def formatar_preco(preco: float | None, unidade: bool = True) -> str:
    if preco is None:
        return "—"
    return f"US$ {_br(preco)}/t" if unidade else _br(preco)


def variacao(atual: float | None, anterior: float | None) -> str | None:
    """``"+12,3%"`` (para o delta do st.metric); None sem base de comparação."""
    if atual is None or not anterior:
        return None
    return f"{(atual / anterior - 1) * 100:+.1f}%".replace(".", ",")
