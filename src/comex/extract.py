"""Download idempotente dos arquivos do Comex Stat, com retry, hash e manifesto.

Regras (detalhes em docs/fontes.md):

* streaming para ``arquivo.part`` e ``os.replace`` só depois de validar: um download
  interrompido nunca deixa um CSV pela metade com o nome final;
* validação do cabeçalho: o servidor do MDIC responde **200** para arquivo inexistente
  (com o index.php do Joomla), então status HTTP sozinho não prova nada;
* retry com backoff exponencial só para falhas transitórias (rede, timeout, 5xx,
  truncamento). 404, cabeçalho inválido e erro de certificado falham na hora;
* reexecução: o arquivo é pulado se o local bate com o manifesto e o servidor devolve
  o mesmo ETag, tamanho e Last-Modified no HEAD. Esses metadados mudam quando o MDIC
  revisa um arquivo, então revisões são detectadas sem rebaixar tudo.
"""

import hashlib
import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from tenacity import (
    Retrying,
    before_sleep_log,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from tenacity.wait import wait_base

from comex.fontes import BASE_MUN, Arquivo, arquivo_mun

log = logging.getLogger(__name__)

TIMEOUT = (10, 300)  # (conexão, leitura) em segundos
TIMEOUT_HEAD = (10, 60)
TAMANHO_BLOCO = 1024 * 1024
TENTATIVAS = 5
ESPERA_PADRAO = wait_exponential(multiplier=2, min=2, max=60)


class ErroDownload(Exception):
    """Falha definitiva: repetir não resolve (404, soft-404, layout, certificado)."""


class ErroTransitorio(Exception):
    """Falha que vale repetir: rede, timeout, HTTP 5xx/429, download truncado."""


# --------------------------------------------------------------------------- cabeçalho


def colunas_da_linha(linha: bytes) -> tuple[str, ...]:
    """Colunas de uma linha de cabeçalho ``"A";"B";...`` (aceita BOM e CRLF)."""
    if linha.startswith(b"\xef\xbb\xbf"):
        linha = linha[3:]
    texto = linha.decode("latin-1").strip()
    return tuple(campo.strip().strip('"') for campo in texto.split(";"))


def validar_cabecalho(arquivo: Arquivo, primeira_linha: bytes) -> None:
    if colunas_da_linha(primeira_linha) != arquivo.colunas:
        trecho = primeira_linha[:60].decode("latin-1", "replace")
        raise ErroDownload(
            f"{arquivo.nome}: cabeçalho inesperado ({trecho!r}). O arquivo não existe no "
            "servidor (o MDIC responde 200 com uma página PHP) ou o layout mudou."
        )


# --------------------------------------------------------------------------- manifesto


class Manifesto:
    """``manifest.jsonl``: uma linha por arquivo, com o estado atual de cada um.

    Chave: ``arquivo_local`` (caminho relativo a data/raw/). Gravado de forma atômica
    a cada arquivo processado, então uma interrupção não perde o que já foi baixado.
    """

    def __init__(self, caminho: Path) -> None:
        self.caminho = caminho
        self.entradas: dict[str, dict] = {}
        if caminho.exists():
            with caminho.open(encoding="utf-8") as f:
                for linha in f:
                    if linha.strip():
                        entrada = json.loads(linha)
                        self.entradas[entrada["arquivo_local"]] = entrada

    def get(self, arquivo_local: str) -> dict | None:
        return self.entradas.get(arquivo_local)

    def registrar(self, entrada: dict) -> None:
        self.entradas[entrada["arquivo_local"]] = entrada
        self.salvar()

    def salvar(self) -> None:
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.caminho.with_name(self.caminho.name + ".tmp")
        with temporario.open("w", encoding="utf-8", newline="\n") as f:
            for chave in sorted(self.entradas):
                f.write(json.dumps(self.entradas[chave], ensure_ascii=False) + "\n")
        os.replace(temporario, self.caminho)


# --------------------------------------------------------------------------- reexecução


def metadados_remotos(sessao: requests.Session, arquivo: Arquivo) -> dict | None:
    """ETag, tamanho e Last-Modified via HEAD; ``None`` se o servidor não respondeu."""
    try:
        resposta = sessao.head(arquivo.url, timeout=TIMEOUT_HEAD, allow_redirects=True)
    except requests.RequestException as erro:
        log.warning("HEAD falhou para %s: %s", arquivo.nome, erro)
        return None
    if resposta.status_code != 200:
        return None
    tamanho = resposta.headers.get("Content-Length")
    return {
        "bytes": int(tamanho) if tamanho is not None else None,
        "etag": resposta.headers.get("ETag"),
        "last_modified": resposta.headers.get("Last-Modified"),
    }


def precisa_baixar(
    entrada: dict | None, tamanho_local: int | None, remoto: dict | None, forcar: bool
) -> tuple[bool, str]:
    """Decide se o arquivo deve ser (re)baixado. Retorna (decisão, motivo)."""
    if forcar:
        return True, "forçado (--force)"
    if entrada is None or tamanho_local is None:
        return True, "novo"
    if tamanho_local != entrada.get("bytes"):
        return True, "arquivo local diferente do manifesto"
    if remoto is None:
        return True, "servidor não respondeu ao HEAD"
    comparacoes = {
        "bytes": entrada.get("bytes"),
        "etag": entrada.get("etag"),
        "last_modified": entrada.get("http_last_modified"),
    }
    conhecidos = {campo: valor for campo, valor in remoto.items() if valor is not None}
    if not conhecidos:
        return True, "servidor não informou ETag/tamanho/Last-Modified"
    for campo, valor in conhecidos.items():
        if valor != comparacoes[campo]:
            return True, f"revisado no servidor ({campo} mudou)"
    return False, "inalterado"


# --------------------------------------------------------------------------- download


def _baixar_uma_vez(sessao: requests.Session, arquivo: Arquivo, destino: Path) -> dict:
    parcial = destino.with_name(destino.name + ".part")
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        try:
            resposta = sessao.get(arquivo.url, stream=True, timeout=TIMEOUT)
        except requests.exceptions.SSLError as erro:
            raise ErroDownload(
                f"{arquivo.nome}: erro de certificado TLS ({erro}). Veja docs/fontes.md, "
                "seção TLS; como último recurso use --insecure."
            ) from erro
        except (requests.ConnectionError, requests.Timeout) as erro:
            raise ErroTransitorio(f"{arquivo.nome}: erro de rede: {erro}") from erro
        except requests.RequestException as erro:
            raise ErroDownload(f"{arquivo.nome}: {erro}") from erro

        with resposta:
            if resposta.status_code >= 500 or resposta.status_code == 429:
                raise ErroTransitorio(f"{arquivo.nome}: HTTP {resposta.status_code}")
            if resposta.status_code != 200:
                raise ErroDownload(f"{arquivo.nome}: HTTP {resposta.status_code}")

            # Com Content-Encoding (ex.: gzip) o Content-Length é do corpo comprimido.
            comprimido = resposta.headers.get("Content-Encoding", "identity") != "identity"
            tamanho_esperado = None if comprimido else resposta.headers.get("Content-Length")
            sha = hashlib.sha256()
            total = quebras = 0
            inicio = b""
            ultimo_byte = b""
            try:
                with parcial.open("wb") as f:
                    for bloco in resposta.iter_content(TAMANHO_BLOCO):
                        if not bloco:
                            continue
                        if len(inicio) < 4096 and b"\n" not in inicio:
                            inicio += bloco[:4096]
                            if b"\n" in inicio:
                                validar_cabecalho(arquivo, inicio.split(b"\n", 1)[0])
                        f.write(bloco)
                        sha.update(bloco)
                        total += len(bloco)
                        quebras += bloco.count(b"\n")
                        ultimo_byte = bloco[-1:]
            except (requests.ConnectionError, requests.Timeout) as erro:
                raise ErroTransitorio(f"{arquivo.nome}: conexão caiu no meio: {erro}") from erro
            except requests.exceptions.ChunkedEncodingError as erro:
                raise ErroTransitorio(f"{arquivo.nome}: download truncado: {erro}") from erro

        if total == 0:
            raise ErroDownload(f"{arquivo.nome}: resposta vazia")
        if b"\n" not in inicio:  # arquivo de uma linha só: valida agora
            validar_cabecalho(arquivo, inicio)
        if tamanho_esperado is not None and total != int(tamanho_esperado):
            raise ErroTransitorio(
                f"{arquivo.nome}: download truncado ({total} de {tamanho_esperado} bytes)"
            )

        linhas = quebras + (1 if ultimo_byte != b"\n" else 0)
        os.replace(parcial, destino)
        return {
            "bytes": total,
            "sha256": sha.hexdigest(),
            "linhas_dados": linhas - 1,  # sem o cabeçalho
            "http_last_modified": resposta.headers.get("Last-Modified"),
            "etag": resposta.headers.get("ETag"),
        }
    finally:
        parcial.unlink(missing_ok=True)


def baixar(
    sessao: requests.Session,
    arquivo: Arquivo,
    destino: Path,
    tentativas: int = TENTATIVAS,
    espera: wait_base = ESPERA_PADRAO,
) -> dict:
    """Baixa ``arquivo`` para ``destino`` com retry; devolve os metadados do download."""
    for tentativa in Retrying(
        stop=stop_after_attempt(tentativas),
        wait=espera,
        retry=retry_if_exception_type(ErroTransitorio),
        before_sleep=before_sleep_log(log, logging.WARNING),
        reraise=True,
    ):
        with tentativa:
            return _baixar_uma_vez(sessao, arquivo, destino)
    raise AssertionError("inalcançável")  # pragma: no cover


@dataclass
class Resultado:
    arquivo: Arquivo
    status: str  # baixado | atualizado | pulado | falhou
    bytes: int = 0
    mensagem: str = ""


def processar(
    sessao: requests.Session,
    arquivos: list[Arquivo],
    raw_dir: Path,
    manifesto: Manifesto,
    forcar: bool = False,
    tls_verificado: bool = True,
    tentativas: int = TENTATIVAS,
    espera: wait_base = ESPERA_PADRAO,
) -> list[Resultado]:
    """Baixa o que for preciso, atualiza o manifesto e devolve um resultado por arquivo.

    Uma falha num arquivo não interrompe os demais.
    """
    resultados = []
    for arquivo in arquivos:
        destino = raw_dir / arquivo.destino_relativo
        entrada = manifesto.get(arquivo.destino_relativo)
        tamanho_local = destino.stat().st_size if destino.exists() else None
        remoto = None
        if not forcar and entrada is not None and tamanho_local is not None:
            remoto = metadados_remotos(sessao, arquivo)
        decisao, motivo = precisa_baixar(entrada, tamanho_local, remoto, forcar)
        if not decisao:
            log.info("pulado     %s (%s)", arquivo.destino_relativo, motivo)
            resultados.append(Resultado(arquivo, "pulado", tamanho_local or 0))
            continue

        inicio = time.monotonic()
        try:
            meta = baixar(sessao, arquivo, destino, tentativas=tentativas, espera=espera)
        except (ErroDownload, ErroTransitorio) as erro:
            log.error("FALHOU     %s: %s", arquivo.destino_relativo, erro)
            resultados.append(Resultado(arquivo, "falhou", mensagem=str(erro)))
            continue

        segundos = max(time.monotonic() - inicio, 1e-6)
        status = "atualizado" if entrada and entrada.get("sha256") != meta["sha256"] else "baixado"
        manifesto.registrar(
            {
                "categoria": arquivo.categoria,
                "fluxo": arquivo.fluxo,
                "ano": arquivo.ano,
                "nome": arquivo.nome,
                "url": arquivo.url,
                "arquivo_local": arquivo.destino_relativo,
                **meta,
                "baixado_em": datetime.now(UTC).isoformat(timespec="seconds"),
                "tls_verificado": tls_verificado,
            }
        )
        mb = meta["bytes"] / 1e6
        log.info(
            "%-10s %s (%.1f MB em %.1f s, motivo: %s)",
            status,
            arquivo.destino_relativo,
            mb,
            segundos,
            motivo,
        )
        resultados.append(Resultado(arquivo, status, meta["bytes"]))
    return resultados


# --------------------------------------------------------------------------- último ano


def ano_disponivel(sessao: requests.Session, arquivo: Arquivo) -> bool:
    """Lê só o começo do arquivo e confere o cabeçalho (status 200 não basta aqui)."""
    try:
        with sessao.get(
            arquivo.url, headers={"Range": "bytes=0-1023"}, stream=True, timeout=TIMEOUT_HEAD
        ) as resposta:
            if resposta.status_code not in (200, 206):
                return False
            inicio = next(resposta.iter_content(1024), b"")
    except requests.RequestException as erro:
        raise ErroDownload(f"não foi possível consultar {arquivo.url}: {erro}") from erro
    return colunas_da_linha(inicio.split(b"\n", 1)[0]) == arquivo.colunas


def ultimo_ano_disponivel(
    sessao: requests.Session, hoje: date | None = None, base: str = BASE_MUN
) -> int:
    """Ano corrente, se o MDIC já publicou; senão o anterior."""
    corrente = (hoje or date.today()).year
    for ano in (corrente, corrente - 1):
        if ano_disponivel(sessao, arquivo_mun("exportacoes", ano, base)):
            parcial = " (parcial: atualizado mensalmente pelo MDIC)" if ano == corrente else ""
            log.info("último ano disponível: %s%s", ano, parcial)
            return ano
    raise ErroDownload(f"nenhum arquivo EXP_*_MUN.csv publicado para {corrente} ou {corrente - 1}")
