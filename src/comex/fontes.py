"""URLs, nomes e layout esperado dos arquivos do Comex Stat (MDIC).

Evidências e detalhes da exploração: docs/fontes.md.
"""

from collections.abc import Iterable
from dataclasses import dataclass

BASE_MUN = "https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun"
BASE_TAB = "https://balanca.mdic.gov.br/balanca/bd/tabelas"

FLUXOS = {"exportacoes": "EXP", "importacoes": "IMP"}

# Cabeçalhos exatos (1ª linha, sem aspas). A validação pega o "soft-404" do servidor
# (arquivo inexistente responde HTTP 200 com o index.php do Joomla) e mudanças de layout.
COLUNAS_MUN = (
    "CO_ANO",
    "CO_MES",
    "SH4",
    "CO_PAIS",
    "SG_UF_MUN",
    "CO_MUN",
    "KG_LIQUIDO",
    "VL_FOB",
)
COLUNAS_CONFERENCIA = ("ARQUIVO", "CO_ANO", "KG_LIQUIDO", "VL_FOB", "NUMERO_LINHAS")
COLUNAS_TABELAS = {
    "NCM_SH.csv": (
        "CO_SH6",
        "NO_SH6_POR",
        "NO_SH6_ESP",
        "NO_SH6_ING",
        "CO_SH4",
        "NO_SH4_POR",
        "NO_SH4_ESP",
        "NO_SH4_ING",
        "CO_SH2",
        "NO_SH2_POR",
        "NO_SH2_ESP",
        "NO_SH2_ING",
        "CO_NCM_SECROM",
        "NO_SEC_POR",
        "NO_SEC_ESP",
        "NO_SEC_ING",
    ),
    "UF_MUN.csv": ("CO_MUN_GEO", "NO_MUN", "NO_MUN_MIN", "SG_UF"),
    "PAIS.csv": (
        "CO_PAIS",
        "CO_PAIS_ISON3",
        "CO_PAIS_ISOA3",
        "NO_PAIS",
        "NO_PAIS_ING",
        "NO_PAIS_ESP",
    ),
    "UF.csv": ("CO_UF", "SG_UF", "NO_UF", "NO_REGIAO"),
}
TABELAS_MESTRES = list(COLUNAS_TABELAS)
CONFERENCIA = ["EXP_TOTAIS_CONFERENCIA_MUN.csv", "IMP_TOTAIS_CONFERENCIA_MUN.csv"]

# Tabelas auxiliares vêm em latin-1; os arquivos MUN só têm códigos e números (ASCII).
ENCODING_TABELAS = "latin-1"

CATEGORIAS = ("exportacoes", "importacoes", "dados_mestres", "conferencia")
# Chave (relativa ao prefixo do lake) onde o manifesto de data/manifest/ é publicado.
CHAVE_MANIFESTO = "_manifest/manifest.jsonl"


def chave_lake(categoria: str, nome: str, ano: int | None = None) -> str:
    """Chave do arquivo no lake, relativa a ``<bucket>/<prefixo>/``.

    Fluxos ficam particionados por ano no estilo Hive (``exportacoes/ano=2010/...``), o que
    permite ao DuckDB ler só os anos pedidos; o nome original do arquivo é mantido.
    """
    if categoria not in CATEGORIAS:
        raise ValueError(f"categoria desconhecida: {categoria!r}; use {list(CATEGORIAS)}")
    if categoria in FLUXOS:
        if ano is None:
            raise ValueError(f"{categoria}/{nome}: arquivo de fluxo sem ano")
        return f"{categoria}/ano={ano}/{nome}"
    return f"{categoria}/{nome}"


@dataclass(frozen=True)
class Arquivo:
    """Um arquivo da fonte. O nome original é mantido no disco e no S3."""

    categoria: str  # exportacoes | importacoes | dados_mestres | conferencia
    nome: str
    url: str
    colunas: tuple[str, ...]
    fluxo: str | None = None
    ano: int | None = None

    @property
    def destino_relativo(self) -> str:
        """Caminho relativo a data/raw/ (também a chave do manifesto)."""
        return f"{self.categoria}/{self.nome}"

    @property
    def chave_lake(self) -> str:
        """Chave no lake, relativa ao prefixo (ver ``chave_lake``)."""
        return chave_lake(self.categoria, self.nome, self.ano)


def _validar_fluxo(fluxo: str) -> str:
    if fluxo not in FLUXOS:
        raise ValueError(f"fluxo desconhecido: {fluxo!r}; use {list(FLUXOS)}")
    return FLUXOS[fluxo]


def url_mun(fluxo: str, ano: int, base: str = BASE_MUN) -> str:
    return f"{base}/{_validar_fluxo(fluxo)}_{ano}_MUN.csv"


def arquivo_mun(fluxo: str, ano: int, base: str = BASE_MUN) -> Arquivo:
    url = url_mun(fluxo, ano, base)
    return Arquivo(fluxo, url.rsplit("/", 1)[1], url, COLUNAS_MUN, fluxo=fluxo, ano=ano)


def arquivos_mun(fluxos: Iterable[str], anos: Iterable[int]) -> list[Arquivo]:
    anos = list(anos)
    return [arquivo_mun(fluxo, ano) for fluxo in fluxos for ano in anos]


def arquivos_mestres() -> list[Arquivo]:
    """Tabelas auxiliares e totais de conferência (pequenos, baixados a cada execução)."""
    tabelas = [
        Arquivo("dados_mestres", nome, f"{BASE_TAB}/{nome}", colunas)
        for nome, colunas in COLUNAS_TABELAS.items()
    ]
    conferencia = [
        Arquivo(
            "conferencia",
            nome,
            f"{BASE_MUN}/{nome}",
            COLUNAS_CONFERENCIA,
            fluxo={v: k for k, v in FLUXOS.items()}[nome[:3]],
        )
        for nome in CONFERENCIA
    ]
    return tabelas + conferencia
