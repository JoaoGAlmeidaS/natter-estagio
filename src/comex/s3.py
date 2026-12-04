"""Acesso ao data lake: o mesmo código para o lake local (MinIO) e para a AWS da Natter.

O destino vem de ``LAKE_TARGET`` (ver ``config.s3_settings``). Todo acesso ao S3 do
projeto passa por ``get_client()``: nada de ``boto3.client("s3")`` direto em outros módulos.

Travas de segurança:
- toda chave passa por ``_key()``, que só monta chaves dentro de ``<S3_PREFIX>/``: as funções
  públicas recebem chaves *relativas* ao prefixo, nunca a chave completa;
- este módulo não tem nenhuma operação de exclusão (o bruto é imutável);
- ``garantir_bucket`` só cria bucket no alvo local e se recusa antes de qualquer chamada
  quando o alvo é a AWS (o bucket ``natter-estagio`` é da Natter);
- as credenciais vão explícitas para o boto3, então as ``AWS_*`` do ambiente (o VS Code
  injeta o ``.env`` no terminal) nunca são usadas por engano no alvo local.
"""

import hashlib
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import boto3
from boto3.s3.transfer import TransferConfig
from botocore.config import Config
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    ConnectTimeoutError,
    EndpointConnectionError,
    ReadTimeoutError,
)

from comex import config
from comex.config import S3Settings

log = logging.getLogger(__name__)

REGIAO_PADRAO_AWS = "us-east-1"  # única região em que create_bucket dispensa LocationConstraint
# Erros que esperar não resolve: a credencial está errada.
ERROS_DE_CREDENCIAL = frozenset(
    {
        "InvalidAccessKeyId",
        "InvalidClientTokenId",
        "SignatureDoesNotMatch",
        "ExpiredToken",
        "InvalidToken",
    }
)
_ERROS_DE_CONEXAO = (
    EndpointConnectionError,
    ConnectionClosedError,
    ConnectTimeoutError,
    ReadTimeoutError,
)


class LakeIndisponivel(RuntimeError):
    """O endpoint do lake não respondeu dentro do prazo."""


class OperacaoProibida(RuntimeError):
    """Operação bloqueada pelas travas do projeto (ex.: criar bucket na AWS real)."""


class ArquivoLocalDivergente(RuntimeError):
    """O arquivo em data/raw/ não confere com o manifesto, então não pode ir para o lake."""


MIB = 1024 * 1024
# Acima de 64 MB o upload é multipart (partes de 16 MB enviadas em paralelo).
TRANSFER = TransferConfig(multipart_threshold=64 * MIB, multipart_chunksize=16 * MIB)


@dataclass(frozen=True)
class Destino:
    """Bucket e prefixo onde o projeto pode operar; são os mesmos nos dois alvos."""

    bucket: str
    prefixo: str

    @classmethod
    def do_config(cls) -> "Destino":
        cfg = config.s3()
        return cls(cfg.bucket, cfg.prefixo)

    def uri(self, relativa: str = "") -> str:
        return f"s3://{self.bucket}/{self.prefixo}/{relativa}"


@dataclass(frozen=True)
class ObjetoRemoto:
    bytes: int
    sha256: str | None  # metadado gravado no envio; None se o objeto não tiver


@dataclass(frozen=True)
class Comparacao:
    iguais: list[str] = field(default_factory=list)
    so_em_a: list[str] = field(default_factory=list)
    so_em_b: list[str] = field(default_factory=list)
    divergentes: list[str] = field(default_factory=list)

    @property
    def identicos(self) -> bool:
        return not (self.so_em_a or self.so_em_b or self.divergentes)


def _key(relativa: str, prefixo: str) -> str:
    """Chave completa ``<prefixo>/<relativa>``: a trava que impede operar fora do prefixo.

    Recusa chaves que escapariam do prefixo ou ficariam ambíguas (``..``, ``/`` inicial,
    segmentos vazios, barra invertida). Levanta exceção em vez de usar ``assert``, que o
    ``python -O`` removeria.
    """
    segmentos = relativa.split("/")
    if (
        not relativa
        or relativa.startswith("/")
        or "\\" in relativa
        or any(s in ("", ".", "..") for s in segmentos)
    ):
        raise OperacaoProibida(f"chave relativa inválida: {relativa!r}")
    chave = f"{prefixo}/{relativa}"
    if not prefixo or "/" in prefixo or not chave.startswith(f"{prefixo}/"):
        raise OperacaoProibida(f"chave fora do prefixo do projeto: {chave!r}")
    return chave


def _prefixo_de_busca(prefixo_relativo: str, prefixo: str) -> str:
    if not prefixo_relativo:
        return f"{prefixo}/"
    barra = "/" if prefixo_relativo.endswith("/") else ""
    return _key(prefixo_relativo.rstrip("/"), prefixo) + barra


def _codigo(erro: ClientError) -> str:
    return str(erro.response.get("Error", {}).get("Code", ""))


def _status(erro: ClientError) -> int:
    return int(erro.response.get("ResponseMetadata", {}).get("HTTPStatusCode") or 0)


def get_client(settings: S3Settings | None = None, *, tentativas: int = 5) -> Any:
    """Cliente S3 do alvo configurado (``LAKE_TARGET``), ou de ``settings`` se informado."""
    s = settings or config.s3_settings()
    opcoes: dict[str, Any] = {
        "connect_timeout": 5,
        "read_timeout": 60,
        "retries": {"max_attempts": tentativas, "mode": "standard"},
    }
    if s.is_local:
        # MinIO: bucket no caminho (http://host:9000/bucket/chave), não no subdomínio.
        opcoes["s3"] = {"addressing_style": "path"}
    return boto3.client(
        "s3",
        endpoint_url=s.endpoint_url,
        aws_access_key_id=s.access_key,
        aws_secret_access_key=s.secret_key,
        aws_session_token=s.session_token,
        region_name=s.region,
        config=Config(**opcoes),
    )


def descrever_alvo(settings: S3Settings | None = None) -> str:
    """Linha de log que deixa claro para onde os dados vão, sem segredos."""
    s = settings or config.s3_settings()
    cfg = config.s3()
    endpoint = s.endpoint_url or "AWS"
    return f"alvo={s.alvo} endpoint={endpoint} bucket={cfg.bucket} prefixo={cfg.prefixo}/"


def aguardar_lake(
    settings: S3Settings | None = None,
    *,
    timeout: float = 30.0,
    intervalo: float = 1.0,
    cliente: Any = None,
    destino: Destino | None = None,
) -> None:
    """Espera o endpoint do lake responder (o MinIO leva alguns segundos para subir).

    A sonda é uma listagem de no máximo 1 objeto **dentro do prefixo do projeto**, nunca
    ``list_buckets``: na AWS, aquela listaria a conta inteira da Natter.

    Erro de conexão ou HTTP 5xx: tenta de novo até ``timeout``. Erro de credencial: sai na
    hora. Qualquer outra resposta HTTP (ex.: AccessDenied, ou NoSuchBucket no MinIO antes de
    ``garantir_bucket``) prova que o serviço está no ar.
    """
    s = settings or config.s3_settings()
    destino = destino or Destino.do_config()
    # Uma tentativa por chamada: quem repete é este laço, que controla o prazo total.
    cliente = cliente or get_client(s, tentativas=1)
    limite = time.monotonic() + timeout
    while True:
        try:
            cliente.list_objects_v2(
                Bucket=destino.bucket, Prefix=_prefixo_de_busca("", destino.prefixo), MaxKeys=1
            )
            return
        except ClientError as erro:
            if _codigo(erro) in ERROS_DE_CREDENCIAL:
                raise
            if _status(erro) < 500:
                return
            ultimo = f"{_codigo(erro)} (HTTP {_status(erro)})"
        except _ERROS_DE_CONEXAO as erro:
            ultimo = type(erro).__name__
        if time.monotonic() >= limite:
            raise LakeIndisponivel(
                f"o lake em {s.endpoint_url or 'AWS'} não respondeu em {timeout:.0f} s "
                f"(último erro: {ultimo}). Para o lake local: docker compose up -d lake"
            )
        log.debug("lake ainda indisponível (%s); nova tentativa em %.1f s", ultimo, intervalo)
        time.sleep(intervalo)


def garantir_bucket(cliente: Any, settings: S3Settings, bucket: str) -> str:
    """Cria o bucket no lake local se ele não existir. Retorna ``criado`` ou ``ja_existia``.

    Nunca cria bucket na AWS real: levanta ``OperacaoProibida`` antes de qualquer chamada.
    """
    endpoint = (getattr(cliente.meta, "endpoint_url", "") or "").lower()
    if not settings.is_local or "amazonaws.com" in endpoint:
        raise OperacaoProibida(
            "create_bucket só é permitido no lake local (LAKE_TARGET=local); "
            "o bucket da AWS é administrado pela Natter"
        )
    try:
        cliente.head_bucket(Bucket=bucket)
        return "ja_existia"
    except ClientError as erro:
        if _codigo(erro) not in ("404", "NoSuchBucket", "NotFound"):
            raise

    parametros: dict[str, Any] = {"Bucket": bucket}
    if settings.region != REGIAO_PADRAO_AWS:
        parametros["CreateBucketConfiguration"] = {"LocationConstraint": settings.region}
    try:
        cliente.create_bucket(**parametros)
    except ClientError as erro:
        if _codigo(erro) == "BucketAlreadyOwnedByYou":
            return "ja_existia"
        raise
    log.info("bucket %s criado no lake local", bucket)
    return "criado"


def sha256_arquivo(caminho: Path) -> str:
    h = hashlib.sha256()
    with caminho.open("rb") as f:
        for bloco in iter(lambda: f.read(MIB), b""):
            h.update(bloco)
    return h.hexdigest()


def conferir_local(caminho: Path, sha256: str, tamanho: int) -> None:
    """Garante que o arquivo local é exatamente o registrado no manifesto."""
    if not caminho.is_file():
        raise ArquivoLocalDivergente(f"{caminho} não existe; rode pipeline/01_extrair.py")
    if caminho.stat().st_size != tamanho or sha256_arquivo(caminho) != sha256:
        raise ArquivoLocalDivergente(
            f"{caminho} não confere com o manifesto (tamanho ou SHA-256); "
            "rode pipeline/01_extrair.py --force para baixá-lo de novo"
        )


def metadados_remotos(cliente: Any, destino: Destino, relativa: str) -> ObjetoRemoto | None:
    """Tamanho e metadado ``sha256`` do objeto, ou None se ele não existe."""
    try:
        resposta = cliente.head_object(Bucket=destino.bucket, Key=_key(relativa, destino.prefixo))
    except ClientError as erro:
        if _codigo(erro) in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return ObjetoRemoto(
        bytes=int(resposta["ContentLength"]),
        sha256=resposta.get("Metadata", {}).get("sha256"),
    )


def enviar_arquivo(
    cliente: Any,
    destino: Destino,
    caminho: Path,
    relativa: str,
    *,
    sha256: str,
    tamanho: int,
    metadados: dict[str, str],
    content_type: str,
) -> str:
    """Envia o arquivo sem alterar nenhum byte. Retorna ``enviado``, ``atualizado`` ou ``pulado``.

    Idempotente: se o objeto remoto já tem o mesmo ``sha256`` (metadado) e o mesmo tamanho,
    nada é enviado. Antes de enviar, o arquivo local é conferido contra o manifesto, para que
    o lake nunca receba bytes diferentes dos registrados.
    """
    chave = _key(relativa, destino.prefixo)
    remoto = metadados_remotos(cliente, destino, relativa)
    if remoto is not None and remoto.sha256 == sha256 and remoto.bytes == tamanho:
        return "pulado"

    conferir_local(caminho, sha256, tamanho)
    cliente.upload_file(
        Filename=str(caminho),
        Bucket=destino.bucket,
        Key=chave,
        ExtraArgs={"Metadata": {**metadados, "sha256": sha256}, "ContentType": content_type},
        Config=TRANSFER,
    )
    return "enviado" if remoto is None else "atualizado"


def listar(cliente: Any, destino: Destino, prefixo_relativo: str = "") -> list[tuple[str, int]]:
    """Objetos sob o prefixo do projeto: lista de (chave relativa, bytes), com paginação."""
    raiz = f"{destino.prefixo}/"
    paginas = cliente.get_paginator("list_objects_v2").paginate(
        Bucket=destino.bucket, Prefix=_prefixo_de_busca(prefixo_relativo, destino.prefixo)
    )
    objetos = [
        (obj["Key"].removeprefix(raiz), int(obj["Size"]))
        for pagina in paginas
        for obj in pagina.get("Contents", [])
        if obj["Key"].startswith(raiz)
    ]
    return sorted(objetos)


def inventario(
    cliente: Any, destino: Destino, prefixo_relativo: str = ""
) -> dict[str, ObjetoRemoto]:
    """Como ``listar``, mas com o metadado ``sha256`` de cada objeto (um HEAD por objeto)."""
    resultado: dict[str, ObjetoRemoto] = {}
    for relativa, tamanho in listar(cliente, destino, prefixo_relativo):
        remoto = metadados_remotos(cliente, destino, relativa)
        resultado[relativa] = remoto or ObjetoRemoto(tamanho, None)
    return resultado


def comparar_inventarios(a: dict[str, ObjetoRemoto], b: dict[str, ObjetoRemoto]) -> Comparacao:
    """Compara dois inventários chave a chave por tamanho e ``sha256``.

    Um objeto sem metadado ``sha256`` conta como divergente: sem ele não há como afirmar que
    os bytes são os mesmos.
    """
    comparacao = Comparacao(
        so_em_a=sorted(set(a) - set(b)),
        so_em_b=sorted(set(b) - set(a)),
    )
    for chave in sorted(set(a) & set(b)):
        x, y = a[chave], b[chave]
        mesmo = x.bytes == y.bytes and x.sha256 is not None and x.sha256 == y.sha256
        (comparacao.iguais if mesmo else comparacao.divergentes).append(chave)
    return comparacao
