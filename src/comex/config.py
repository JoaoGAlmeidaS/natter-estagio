"""Configuração central do projeto.

Lê o ``.env`` da raiz do repositório (variáveis já definidas no ambiente têm
precedência) e expõe as constantes usadas pelo pipeline e pelo app::

    from comex import config
    config.S3_PREFIX            # grupo "s3" validado no primeiro acesso
    config.PG_URL               # sqlalchemy.URL; str() mascara a senha
    config.validar("s3", "pg")  # no início de um script: confere tudo de uma vez

As variáveis são validadas por grupo ("s3", "anos", "pg") e só quando o grupo é
usado: o app Streamlit, que só fala com o PostgreSQL, não exige credenciais AWS.
Cada grupo reporta todos os problemas numa única mensagem.

Diagnóstico sem expor segredos: ``python -m comex.config``.
"""

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from sqlalchemy.engine import URL

RAIZ = Path(__file__).resolve().parents[2]
ARQUIVO_ENV = RAIZ / ".env"
load_dotenv(ARQUIVO_ENV, override=False)

DATA_DIR = RAIZ / "data"
RAW_DIR = DATA_DIR / "raw"
MANIFEST_DIR = DATA_DIR / "manifest"

ANO_MINIMO_FONTE = 1997  # primeiro ano publicado no Comex Stat
ANO_INICIAL_PADRAO = 2010
SUFIXO_PREFIXO = "_comex"
# Valores de exemplo do .env.example: contam como "não preenchido".
_PLACEHOLDERS = frozenset({"coloque_aqui", "seunome_comex"})


class ConfigError(RuntimeError):
    """Variáveis de ambiente ausentes ou inválidas (lista completa em ``erros``)."""

    def __init__(self, erros: list[str]) -> None:
        self.erros = list(erros)
        itens = "\n".join(f"  - {erro}" for erro in self.erros)
        super().__init__(f"Configuração inválida no .env (modelo em .env.example):\n{itens}")


@dataclass(frozen=True)
class ConfigS3:
    bucket: str
    prefixo: str
    regiao: str


@dataclass(frozen=True)
class ConfigAnos:
    inicial: int
    final: int | None  # None = detectar o último ano disponível na fonte


@dataclass(frozen=True)
class ConfigPG:
    url: URL


def _obrigatoria(nome: str, erros: list[str]) -> str:
    valor = os.getenv(nome, "").strip()
    if not valor:
        erros.append(f"{nome} não está definida")
    elif valor.lower() in _PLACEHOLDERS:
        erros.append(f"{nome} ainda está com o valor de exemplo ({valor!r})")
    return valor


def _inteiro(
    nome: str, erros: list[str], *, padrao: int | None = None, obrigatoria: bool = False
) -> int | None:
    texto = os.getenv(nome, "").strip()
    if not texto:
        if obrigatoria:
            erros.append(f"{nome} não está definida")
        return padrao
    try:
        return int(texto)
    except ValueError:
        erros.append(f"{nome}={texto!r} não é um número inteiro")
        return None


@cache
def s3() -> ConfigS3:
    """Bucket, prefixo e região do data lake; exige as credenciais AWS no ambiente."""
    erros: list[str] = []
    bucket = _obrigatoria("S3_BUCKET", erros)
    prefixo = _obrigatoria("S3_PREFIX", erros)
    regiao = _obrigatoria("AWS_DEFAULT_REGION", erros)
    # As chaves não ficam guardadas aqui: boto3 e DuckDB as leem do ambiente.
    _obrigatoria("AWS_ACCESS_KEY_ID", erros)
    _obrigatoria("AWS_SECRET_ACCESS_KEY", erros)

    if prefixo and prefixo.lower() not in _PLACEHOLDERS:
        if "/" in prefixo or "\\" in prefixo:
            erros.append(f"S3_PREFIX={prefixo!r} não pode conter barras")
        if any(c.isspace() for c in prefixo):
            erros.append(f"S3_PREFIX={prefixo!r} não pode conter espaços")
        if not prefixo.endswith(SUFIXO_PREFIXO) or prefixo == SUFIXO_PREFIXO:
            erros.append(f"S3_PREFIX={prefixo!r} deve seguir o formato <seu-primeiro-nome>_comex")

    if erros:
        raise ConfigError(erros)
    return ConfigS3(bucket=bucket, prefixo=prefixo, regiao=regiao)


@cache
def anos() -> ConfigAnos:
    """Intervalo de anos a capturar. ANO_FINAL vazio = detecção automática."""
    erros: list[str] = []
    inicial = _inteiro("ANO_INICIAL", erros, padrao=ANO_INICIAL_PADRAO)
    final = _inteiro("ANO_FINAL", erros)
    ano_corrente = date.today().year

    if inicial is not None and not ANO_MINIMO_FONTE <= inicial <= ano_corrente:
        erros.append(f"ANO_INICIAL={inicial} fora do intervalo {ANO_MINIMO_FONTE}-{ano_corrente}")
    if final is not None:
        if final > ano_corrente:
            erros.append(f"ANO_FINAL={final} está no futuro (ano corrente: {ano_corrente})")
        if inicial is not None and final < inicial:
            erros.append(f"ANO_FINAL={final} é menor que ANO_INICIAL={inicial}")

    if erros or inicial is None:
        raise ConfigError(erros)
    return ConfigAnos(inicial=inicial, final=final)


@cache
def pg() -> ConfigPG:
    """URL de conexão do PostgreSQL local."""
    erros: list[str] = []
    host = _obrigatoria("PG_HOST", erros)
    porta = _inteiro("PG_PORT", erros, obrigatoria=True)
    banco = _obrigatoria("PG_DB", erros)
    usuario = _obrigatoria("PG_USER", erros)
    senha = _obrigatoria("PG_PASSWORD", erros)

    if porta is not None and not 1 <= porta <= 65535:
        erros.append(f"PG_PORT={porta} fora do intervalo 1-65535")

    if erros:
        raise ConfigError(erros)
    # URL.create escapa caracteres especiais da senha; str(url) a exibe como ***.
    url = URL.create(
        "postgresql+psycopg2",
        username=usuario,
        password=senha,
        host=host,
        port=porta,
        database=banco,
    )
    return ConfigPG(url=url)


_GRUPOS: dict[str, Callable[[], object]] = {"s3": s3, "anos": anos, "pg": pg}


def validar(*grupos: str) -> None:
    """Valida os grupos pedidos (todos, se nenhum for passado) e reporta os erros juntos."""
    desconhecidos = set(grupos) - set(_GRUPOS)
    if desconhecidos:
        raise ValueError(f"grupo(s) desconhecido(s): {sorted(desconhecidos)}; use {list(_GRUPOS)}")
    erros: list[str] = []
    for nome in grupos or tuple(_GRUPOS):
        try:
            _GRUPOS[nome]()
        except ConfigError as erro:
            erros.extend(erro.erros)
    if erros:
        raise ConfigError(erros)


# Constantes validadas sob demanda (PEP 562): ``config.S3_PREFIX``,
# ``from comex.config import PG_URL`` etc. só validam o grupo que usam.
_CONSTANTES: dict[str, Callable[[], Any]] = {
    "S3_BUCKET": lambda: s3().bucket,
    "S3_PREFIX": lambda: s3().prefixo,
    "AWS_REGION": lambda: s3().regiao,
    "ANO_INICIAL": lambda: anos().inicial,
    "ANO_FINAL": lambda: anos().final,
    "PG_URL": lambda: pg().url,
}


def __getattr__(nome: str) -> Any:
    obter = _CONSTANTES.get(nome)
    if obter is None:
        raise AttributeError(f"module {__name__!r} has no attribute {nome!r}")
    return obter()


def __dir__() -> list[str]:
    return sorted([*globals(), *_CONSTANTES])


def main() -> int:
    """Imprime um resumo da configuração (sem segredos). Código de saída 1 se houver erro."""
    descricoes: dict[str, Callable[[], str]] = {
        "s3": lambda: (
            f"s3://{s3().bucket}/{s3().prefixo}/  região={s3().regiao}  credenciais=definidas"
        ),
        "anos": lambda: (
            f"{anos().inicial} até {anos().final or 'o último disponível (detecção automática)'}"
        ),
        "pg": lambda: str(pg().url),
    }
    origem = "encontrado" if ARQUIVO_ENV.exists() else "NÃO encontrado (usando só o ambiente)"
    print(f".env: {ARQUIVO_ENV} ({origem})")

    erros: list[str] = []
    for nome, descrever in descricoes.items():
        try:
            print(f"[ok]   {nome:<5} {descrever()}")
        except ConfigError as erro:
            print(f"[erro] {nome:<5} {len(erro.erros)} problema(s)")
            erros.extend(erro.erros)

    if erros:
        print(f"\n{ConfigError(erros)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
