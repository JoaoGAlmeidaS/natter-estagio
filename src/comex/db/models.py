"""Modelo relacional em estrela (SQLAlchemy 2.x, ``DeclarativeBase``).

::

    dim_ncm (co_sh4)        ◄──┐
    dim_paises (co_pais)    ◄──┼── fato_exportacoes / fato_importacoes
    dim_municipios (co_mun) ◄──┘   PK (ano, mes, co_sh4, co_pais, co_mun)
    etl_execucoes (log)            vw_comercio (fatos + nomes das dimensões)

O grão de ``dim_ncm`` é o **SH4**: a base municipal não tem NCM. O nome foi mantido por
exigência do desafio. Decisões e evidências: docs/decisoes.md, seção "Modelo relacional".
"""

from datetime import datetime

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column

from comex.config import ANO_MINIMO_FONTE
from comex.produtos import PRODUTOS

# Nomes previsíveis para constraints e índices (aparecem nas mensagens de erro do PostgreSQL).
CONVENCAO_DE_NOMES = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}
STATUS_EXECUCAO = ("executando", "sucesso", "erro")
VIEW_COMERCIO = "vw_comercio"


def _lista_sql(valores: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in valores)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=CONVENCAO_DE_NOMES)


# --- Dimensões ---


class DimNcm(Base):
    """Uma linha por SH4 (todos os ~1.274 da tabela NCM_SH, não só os escolhidos)."""

    __tablename__ = "dim_ncm"

    co_sh4: Mapped[str] = mapped_column(CHAR(4), primary_key=True)
    no_sh4_por: Mapped[str] = mapped_column(Text)
    no_sh4_ing: Mapped[str | None] = mapped_column(Text)
    co_sh2: Mapped[str | None] = mapped_column(CHAR(2))
    no_sh2_por: Mapped[str | None] = mapped_column(Text)
    co_secao: Mapped[str | None] = mapped_column(String(5))  # CO_NCM_SECROM, em romanos
    no_secao_por: Mapped[str | None] = mapped_column(Text)
    produto: Mapped[str | None] = mapped_column(String(20))  # soja/milho/algodão ou NULL
    categoria: Mapped[str | None] = mapped_column(String(30))  # grão/óleo/farelo/pluma...
    selecionado: Mapped[bool] = mapped_column(Boolean, server_default=false())

    __table_args__ = (
        CheckConstraint("co_sh4 ~ '^[0-9]{4}$'", name="co_sh4_4_digitos"),
        CheckConstraint("co_sh2 IS NULL OR co_sh2 = left(co_sh4, 2)", name="co_sh2_prefixo"),
        CheckConstraint(
            f"produto IS NULL OR produto IN ({_lista_sql(PRODUTOS)})", name="produto_valido"
        ),
        CheckConstraint("(produto IS NULL) = (categoria IS NULL)", name="produto_e_categoria"),
        CheckConstraint("selecionado = (produto IS NOT NULL)", name="selecionado_coerente"),
    )


class DimMunicipio(Base):
    """Municípios do Comex Stat (código próprio, não o do IBGE), incluindo ND e EX."""

    __tablename__ = "dim_municipios"

    co_mun: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    no_mun: Mapped[str] = mapped_column(Text)
    no_mun_min: Mapped[str | None] = mapped_column(Text)
    sg_uf: Mapped[str] = mapped_column(CHAR(2))

    __table_args__ = (
        CheckConstraint("co_mun BETWEEN 1000000 AND 9999999", name="co_mun_7_digitos"),
        CheckConstraint("sg_uf ~ '^[A-Z]{2}$'", name="sg_uf_2_letras"),
    )


class DimPais(Base):
    __tablename__ = "dim_paises"

    co_pais: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    co_pais_isoa3: Mapped[str | None] = mapped_column(CHAR(3))  # "ZZZ" nos códigos especiais
    co_pais_ison3: Mapped[str | None] = mapped_column(String(3))
    no_pais: Mapped[str] = mapped_column(Text)
    no_pais_ing: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (CheckConstraint("co_pais BETWEEN 0 AND 999", name="co_pais_3_digitos"),)


# --- Fatos (exportação e importação têm a mesma estrutura) ---


class _FatoMixin:
    """Grão: ano, mês, SH4, país e município. A chave natural é única na fonte."""

    ano: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    mes: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    co_sh4: Mapped[str] = mapped_column(CHAR(4), ForeignKey("dim_ncm.co_sh4"), primary_key=True)
    co_pais: Mapped[int] = mapped_column(
        Integer, ForeignKey("dim_paises.co_pais"), primary_key=True, autoincrement=False
    )
    co_mun: Mapped[int] = mapped_column(
        Integer, ForeignKey("dim_municipios.co_mun"), primary_key=True, autoincrement=False
    )
    sg_uf_mun: Mapped[str] = mapped_column(CHAR(2))  # redundante com dim_municipios; vem na fonte
    kg_liquido: Mapped[int] = mapped_column(BigInteger)
    vl_fob: Mapped[int] = mapped_column(BigInteger)  # US$, inteiro na fonte
    carregado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    @declared_attr.directive
    def __table_args__(cls) -> tuple:
        # Função: cada tabela precisa dos próprios objetos de constraint e índice.
        tabela = cls.__tablename__
        return (
            CheckConstraint(f"ano >= {ANO_MINIMO_FONTE}", name="ano_minimo"),
            CheckConstraint("mes BETWEEN 1 AND 12", name="mes_valido"),
            CheckConstraint("kg_liquido >= 0", name="kg_nao_negativo"),
            CheckConstraint("vl_fob >= 0", name="fob_nao_negativo"),
            Index(f"ix_{tabela}_co_sh4_ano", "co_sh4", "ano"),
            Index(f"ix_{tabela}_co_mun", "co_mun"),
            Index(f"ix_{tabela}_co_pais", "co_pais"),
        )


class FatoExportacao(_FatoMixin, Base):
    __tablename__ = "fato_exportacoes"


class FatoImportacao(_FatoMixin, Base):
    __tablename__ = "fato_importacoes"


# --- Log das execuções do pipeline ---


class EtlExecucao(Base):
    __tablename__ = "etl_execucoes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)  # SERIAL
    iniciado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    finalizado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(10), server_default=text("'executando'"))
    anos: Mapped[str | None] = mapped_column(Text)
    origem: Mapped[str | None] = mapped_column(Text)  # alvo e URI do lake lido (local ou natter)
    linhas_exp: Mapped[int | None] = mapped_column(Integer)
    linhas_imp: Mapped[int | None] = mapped_column(Integer)
    mensagem: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        CheckConstraint(f"status IN ({_lista_sql(STATUS_EXECUCAO)})", name="status_valido"),
        CheckConstraint(
            "finalizado_em IS NULL OR finalizado_em >= iniciado_em", name="fim_apos_inicio"
        ),
        CheckConstraint(
            "coalesce(linhas_exp, 0) >= 0 AND coalesce(linhas_imp, 0) >= 0",
            name="linhas_nao_negativas",
        ),
    )


# --- View para o Streamlit ---

FATOS = {"Exportação": FatoExportacao, "Importação": FatoImportacao}


def _select_comercio(fluxo: str, tabela: str) -> str:
    # Todos os JOINs usam a PK da dimensão (1:N), então não multiplicam linhas. Colunas
    # explícitas: com f.* a lista congela na criação e CREATE OR REPLACE VIEW não remove colunas.
    return f"""SELECT '{fluxo}'::text AS fluxo,
       f.ano, f.mes, f.co_sh4, f.co_pais, f.co_mun, f.sg_uf_mun, f.kg_liquido, f.vl_fob,
       n.produto, n.categoria, n.no_sh4_por,
       m.no_mun, m.sg_uf,
       p.no_pais, p.co_pais_isoa3
FROM {tabela} f
JOIN dim_ncm n ON n.co_sh4 = f.co_sh4
JOIN dim_municipios m ON m.co_mun = f.co_mun
JOIN dim_paises p ON p.co_pais = f.co_pais"""


SQL_VW_COMERCIO = f"CREATE OR REPLACE VIEW {VIEW_COMERCIO} AS\n" + "\nUNION ALL\n".join(
    _select_comercio(fluxo, modelo.__tablename__) for fluxo, modelo in FATOS.items()
)
