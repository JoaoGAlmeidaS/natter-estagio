"""Etapa 01: baixa do MDIC os arquivos do Comex Stat para data/raw/ e atualiza o manifesto.

Exemplos:
    python pipeline/01_extrair.py                    # ANO_INICIAL até o último ano publicado
    python pipeline/01_extrair.py --anos 2010-2011   # teste rápido
    python pipeline/01_extrair.py --so-mestres       # só tabelas auxiliares e conferência
    python pipeline/01_extrair.py --force            # rebaixa tudo

Reexecutar é seguro: arquivos inalterados no servidor são pulados (ver src/comex/extract.py).
"""

import argparse
import logging
import sys
import time
from collections import Counter

from comex import config, extract, fontes
from comex.cli import configurar_log, parse_anos
from comex.rede import criar_sessao

log = logging.getLogger("01_extrair")


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Baixa EXP/IMP por município, tabelas auxiliares e totais de conferência."
    )
    parser.add_argument(
        "--anos",
        type=parse_anos,
        help="AAAA ou AAAA-AAAA (padrão: ANO_INICIAL do .env até ANO_FINAL ou o último ano "
        "publicado)",
    )
    parser.add_argument(
        "--fluxos",
        nargs="+",
        choices=list(fontes.FLUXOS),
        default=list(fontes.FLUXOS),
        help="padrão: exportacoes importacoes",
    )
    parser.add_argument("--force", action="store_true", help="rebaixa mesmo o que não mudou")
    parser.add_argument(
        "--so-mestres",
        action="store_true",
        help="baixa só as tabelas auxiliares e os totais de conferência",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="DESLIGA a verificação TLS (último recurso; ver README, seção Captura)",
    )
    return parser.parse_args(argv)


def _anos_padrao(sessao) -> list[int]:
    cfg = config.anos()
    final = cfg.final or extract.ultimo_ano_disponivel(sessao)
    return list(range(cfg.inicial, final + 1))


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    configurar_log()
    sessao = criar_sessao(insecure=args.insecure)

    arquivos = fontes.arquivos_mestres()
    if not args.so_mestres:
        try:
            anos = args.anos or _anos_padrao(sessao)
        except (config.ConfigError, extract.ErroDownload) as erro:
            log.error("%s", erro)
            return 1
        log.info("anos: %s-%s | fluxos: %s", anos[0], anos[-1], " ".join(args.fluxos))
        arquivos += fontes.arquivos_mun(args.fluxos, anos)

    manifesto = extract.Manifesto(config.MANIFEST_DIR / "manifest.jsonl")
    inicio = time.monotonic()
    resultados = extract.processar(
        sessao,
        arquivos,
        config.RAW_DIR,
        manifesto,
        forcar=args.force,
        tls_verificado=not args.insecure,
    )
    duracao = time.monotonic() - inicio

    contagem = Counter(r.status for r in resultados)
    transferido = sum(r.bytes for r in resultados if r.status in ("baixado", "atualizado"))
    print(
        f"\nResumo: {contagem['baixado']} baixado(s), {contagem['atualizado']} atualizado(s), "
        f"{contagem['pulado']} pulado(s), {contagem['falhou']} falho(s) | "
        f"{transferido / 1e6:.1f} MB transferidos em {duracao:.0f} s | "
        f"manifesto: {len(manifesto.entradas)} arquivo(s) em {manifesto.caminho}"
    )
    falhas = [r for r in resultados if r.status == "falhou"]
    for r in falhas:
        print(f"  FALHOU {r.arquivo.destino_relativo}: {r.mensagem}")
    return 1 if falhas else 0


if __name__ == "__main__":
    sys.exit(main())
