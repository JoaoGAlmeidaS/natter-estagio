"""Etapa 02: envia os arquivos brutos de data/raw/ para o data lake e confere o resultado.

O destino vem do .env: ``LAKE_TARGET=local`` (MinIO do docker-compose) ou ``natter`` (AWS).
O bucket e o prefixo (``S3_BUCKET``/``S3_PREFIX``) são os mesmos nos dois alvos.

Exemplos:
    python pipeline/02_enviar_s3.py                           # envia tudo o que está no manifesto
    python pipeline/02_enviar_s3.py --somente dados_mestres   # envio pequeno (teste de escrita)
    python pipeline/02_enviar_s3.py --somente exportacoes --anos 2025-2026
    python pipeline/02_enviar_s3.py --listar                  # só lista o que está no lake
    python pipeline/02_enviar_s3.py --comparar-alvos          # lake local x AWS, chave a chave

Reexecutar é seguro: o que já está no lake com o mesmo SHA-256 é pulado, e um arquivo
revisado (SHA-256 diferente) é reenviado e aparece como "atualizado". Nada é apagado.
"""

import argparse
import logging
import sys
import time
from collections import Counter
from dataclasses import dataclass

from boto3.exceptions import S3UploadFailedError
from botocore.exceptions import BotoCoreError, ClientError

from comex import config, extract, fontes, s3
from comex.cli import configurar_log, parse_anos

log = logging.getLogger("02_enviar_s3")

STATUS = ("enviado", "atualizado", "pulado", "falhou")
CONTENT_TYPE_CSV = "text/csv"
CONTENT_TYPE_MANIFESTO = "application/x-ndjson"


@dataclass
class Resultado:
    categoria: str
    relativa: str
    bytes: int
    status: str
    mensagem: str = ""


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Envia data/raw/ para o lake (alvo definido por LAKE_TARGET) e confere."
    )
    parser.add_argument(
        "--somente",
        nargs="+",
        choices=fontes.CATEGORIAS,
        metavar="CATEGORIA",
        help=f"envia só estas categorias ({', '.join(fontes.CATEGORIAS)})",
    )
    parser.add_argument(
        "--anos", type=parse_anos, help="AAAA ou AAAA-AAAA: limita os anos dos fluxos"
    )
    acoes = parser.add_mutually_exclusive_group()
    acoes.add_argument(
        "--listar", action="store_true", help="só lista os objetos do prefixo (não envia)"
    )
    acoes.add_argument(
        "--comparar-alvos",
        action="store_true",
        help="compara o lake local e a AWS chave a chave (tamanho e sha256); não envia",
    )
    parser.add_argument(
        "--timeout", type=float, default=30, help="segundos de espera pelo lake (padrão: 30)"
    )
    return parser.parse_args(argv)


def _codigo(erro: Exception) -> str:
    if isinstance(erro, ClientError):
        return str(erro.response.get("Error", {}).get("Code", "erro"))
    return type(erro).__name__


def _dica_bucket(texto: str) -> str:
    if "NoSuchBucket" in texto:
        return " (o bucket não existe: rode pipeline/00_preparar_lake.py)"
    return ""


def _relativa(entrada: dict) -> str:
    return fontes.chave_lake(entrada["categoria"], entrada["nome"], entrada.get("ano"))


def _filtrar(entradas: list[dict], somente: list[str] | None, anos: list[int] | None) -> list:
    selecionadas = []
    for entrada in entradas:
        if somente and entrada["categoria"] not in somente:
            continue
        if anos and entrada["categoria"] in fontes.FLUXOS and entrada.get("ano") not in anos:
            continue
        selecionadas.append(entrada)
    return sorted(selecionadas, key=_relativa)


def _enviar_um(cliente, destino: s3.Destino, entrada: dict) -> Resultado:
    relativa = _relativa(entrada)
    resultado = Resultado(entrada["categoria"], relativa, entrada["bytes"], "falhou")
    try:
        resultado.status = s3.enviar_arquivo(
            cliente,
            destino,
            config.RAW_DIR / entrada["arquivo_local"],
            relativa,
            sha256=entrada["sha256"],
            tamanho=entrada["bytes"],
            metadados={"source_url": entrada["url"], "downloaded_at": entrada["baixado_em"]},
            content_type=CONTENT_TYPE_CSV,
        )
    except s3.ArquivoLocalDivergente as erro:
        resultado.mensagem = str(erro)
    except S3UploadFailedError as erro:
        resultado.mensagem = f"upload recusado pelo lake: {erro}{_dica_bucket(str(erro))}"
    except (ClientError, BotoCoreError) as erro:
        codigo = _codigo(erro)
        resultado.mensagem = f"o lake recusou a operação: {codigo}{_dica_bucket(codigo)}"
    nivel = logging.WARNING if resultado.status == "falhou" else logging.INFO
    log.log(nivel, "%-10s %s (%.1f MB)", resultado.status, relativa, entrada["bytes"] / 1e6)
    return resultado


def _enviar_manifesto(cliente, destino: s3.Destino, manifesto: extract.Manifesto) -> Resultado:
    caminho = manifesto.caminho
    tamanho = caminho.stat().st_size
    resultado = Resultado("_manifest", fontes.CHAVE_MANIFESTO, tamanho, "falhou")
    try:
        resultado.status = s3.enviar_arquivo(
            cliente,
            destino,
            caminho,
            fontes.CHAVE_MANIFESTO,
            sha256=s3.sha256_arquivo(caminho),
            tamanho=tamanho,
            metadados={},
            content_type=CONTENT_TYPE_MANIFESTO,
        )
    except (S3UploadFailedError, ClientError, BotoCoreError) as erro:
        resultado.mensagem = f"o lake recusou o manifesto: {_codigo(erro)}"
    log.info("%-10s %s", resultado.status, fontes.CHAVE_MANIFESTO)
    return resultado


def _imprimir_resumo(resultados: list[Resultado], alvo: str, duracao: float) -> None:
    por_categoria: dict[str, Counter] = {}
    for r in resultados:
        por_categoria.setdefault(r.categoria, Counter())[r.status] += 1
    total = Counter(r.status for r in resultados)
    transferido = sum(r.bytes for r in resultados if r.status in ("enviado", "atualizado"))

    print(f"\nResumo do envio (alvo={alvo})")
    print(f"  {'categoria':<14}" + "".join(f"{s:>12}" for s in STATUS))
    for categoria, contagem in por_categoria.items():
        print(f"  {categoria:<14}" + "".join(f"{contagem[s]:>12}" for s in STATUS))
    print(f"  {'total':<14}" + "".join(f"{total[s]:>12}" for s in STATUS))
    print(f"  {transferido / 1e6:.1f} MB enviados em {duracao:.0f} s")
    for r in resultados:
        if r.status == "falhou":
            print(f"  FALHOU {r.relativa}: {r.mensagem}")


def _conferir(
    cliente, destino: s3.Destino, manifesto: extract.Manifesto, enviadas: list[dict], completo: bool
) -> list[str]:
    """Confere no lake cada arquivo enviado (tamanho e sha256). Retorna os problemas."""
    inventario = s3.inventario(cliente, destino)
    problemas = []
    for entrada in enviadas:
        relativa = _relativa(entrada)
        objeto = inventario.get(relativa)
        if objeto is None:
            problemas.append(f"ausente no lake: {relativa}")
        elif objeto.bytes != entrada["bytes"] or objeto.sha256 != entrada["sha256"]:
            problemas.append(f"diverge do manifesto (tamanho ou sha256): {relativa}")
    ok = len(enviadas) - len(problemas)
    print(f"\nConferência no lake: {ok}/{len(enviadas)} arquivo(s) com tamanho e sha256 iguais")

    esperadas = {_relativa(e) for e in manifesto.entradas.values()} | {fontes.CHAVE_MANIFESTO}
    sobrando = sorted(set(inventario) - esperadas)
    dados = sum(1 for chave in inventario if not chave.startswith("_manifest/"))
    print(
        f"  objetos no prefixo: {len(inventario)} ({dados} de dados + "
        f"{len(inventario) - dados} de manifesto) | arquivos no manifesto: "
        f"{len(manifesto.entradas)}"
    )
    if completo:
        objeto = inventario.get(fontes.CHAVE_MANIFESTO)
        if objeto is None or objeto.sha256 != s3.sha256_arquivo(manifesto.caminho):
            problemas.append(f"manifesto ausente ou desatualizado: {fontes.CHAVE_MANIFESTO}")
    if sobrando:
        # Não é erro: o pipeline nunca apaga nada do lake. Só fica registrado.
        log.warning("objetos no prefixo que não estão no manifesto: %s", ", ".join(sobrando))
    for problema in problemas:
        print(f"  PROBLEMA {problema}")
    return problemas


def _enviar(cliente, destino: s3.Destino, alvo: str, args: argparse.Namespace) -> int:
    manifesto = extract.Manifesto(config.MANIFEST_DIR / "manifest.jsonl")
    if not manifesto.entradas:
        log.error("manifesto vazio em %s: rode pipeline/01_extrair.py", manifesto.caminho)
        return 1
    entradas = _filtrar(list(manifesto.entradas.values()), args.somente, args.anos)
    if not entradas:
        log.error("nenhum arquivo do manifesto corresponde aos filtros")
        return 1
    completo = len(entradas) == len(manifesto.entradas)
    log.info(
        "%d de %d arquivo(s) do manifesto selecionado(s)", len(entradas), len(manifesto.entradas)
    )

    inicio = time.monotonic()
    resultados = [_enviar_um(cliente, destino, entrada) for entrada in entradas]
    falhas = [r for r in resultados if r.status == "falhou"]
    # O manifesto só vai para o lake quando descreve exatamente o que está lá.
    if completo and not falhas:
        resultados.append(_enviar_manifesto(cliente, destino, manifesto))
    elif not completo:
        log.info("manifesto não enviado: execução parcial (--somente/--anos)")
    else:
        log.warning("manifesto não enviado: houve falhas no envio")
    _imprimir_resumo(resultados, alvo, time.monotonic() - inicio)

    problemas = _conferir(cliente, destino, manifesto, entradas, completo and not falhas)
    return 1 if any(r.status == "falhou" for r in resultados) or problemas else 0


def _listar(cliente, destino: s3.Destino) -> int:
    inventario = s3.inventario(cliente, destino)
    print(f"\n{destino.uri()}")
    for relativa, objeto in inventario.items():
        sha = (objeto.sha256 or "AUSENTE")[:12]
        print(f"  {objeto.bytes / 1e6:9.1f} MB  {sha:<12}  {relativa}")
    total = sum(o.bytes for o in inventario.values())
    sem_sha = sum(1 for o in inventario.values() if o.sha256 is None)
    print(f"{len(inventario)} objeto(s), {total / 1e9:.3f} GB, {sem_sha} sem o metadado sha256")
    return 0


def _comparar_alvos(destino: s3.Destino) -> int:
    print(f"Comparando os alvos {' x '.join(config.ALVOS_LAKE)} em {destino.uri()} (só leitura)")
    inventarios: dict[str, dict] = {}
    for alvo in config.ALVOS_LAKE:
        try:
            cliente = s3.get_client(config.s3_settings(alvo), tentativas=2)
            inventarios[alvo] = s3.inventario(cliente, destino)
        except config.ConfigError as erro:
            print(f"  {alvo}: indisponível (configuração incompleta: {len(erro.erros)} erro(s))")
        except (ClientError, BotoCoreError) as erro:
            print(f"  {alvo}: indisponível ({_codigo(erro)})")
        else:
            print(f"  {alvo}: {len(inventarios[alvo])} objeto(s)")
    if len(inventarios) < len(config.ALVOS_LAKE):
        print("Comparação impossível: um dos alvos não respondeu.")
        return 1

    a, b = config.ALVOS_LAKE
    comparacao = s3.comparar_inventarios(inventarios[a], inventarios[b])
    print(
        f"  iguais: {len(comparacao.iguais)} | só no {a}: {len(comparacao.so_em_a)} | "
        f"só no {b}: {len(comparacao.so_em_b)} | divergentes: {len(comparacao.divergentes)}"
    )
    for rotulo, chaves in (
        (f"só no {a}", comparacao.so_em_a),
        (f"só no {b}", comparacao.so_em_b),
        ("divergente", comparacao.divergentes),
    ):
        for chave in chaves:
            print(f"    {rotulo}: {chave}")
    print("Resultado: 100% igual" if comparacao.identicos else "Resultado: há diferenças")
    return 0 if comparacao.identicos else 1


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    configurar_log()
    try:
        destino = s3.Destino.do_config()
        settings = config.s3_settings()
    except config.ConfigError as erro:
        log.error("%s", erro)
        return 1

    if args.comparar_alvos:
        return _comparar_alvos(destino)

    endpoint = settings.endpoint_url or "AWS"
    # flush: o destino precisa aparecer antes dos logs do envio (que vão para o stderr)
    print(f"Destino: alvo={settings.alvo}  endpoint={endpoint}  {destino.uri()}", flush=True)
    try:
        s3.aguardar_lake(settings, timeout=args.timeout)
    except s3.LakeIndisponivel as erro:
        log.error("%s", erro)
        return 1
    except ClientError as erro:
        log.error("o lake recusou a credencial: %s", _codigo(erro))
        return 1

    cliente = s3.get_client(settings)
    try:
        if args.listar:
            return _listar(cliente, destino)
        return _enviar(cliente, destino, settings.alvo, args)
    except (ClientError, BotoCoreError) as erro:
        log.error("o lake recusou a operação: %s", _codigo(erro))
        return 1


if __name__ == "__main__":
    sys.exit(main())
