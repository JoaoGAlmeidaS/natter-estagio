"""Validação: checagens de qualidade e reconciliação do banco (OK/FALHA; código 1 se falhar).

    python pipeline/04_validar.py                  # tudo, menos a API (lê o lake: ~1 min)
    python pipeline/04_validar.py --conferir-api   # + 1 número contra a API pública do MDIC
    python pipeline/04_validar.py --rapido         # só o PostgreSQL (pula 1 e 5)

As checagens estão descritas em src/comex/quality.py e no README, seção "Validação".
"""

import argparse
import sys

from comex import config, quality, s3, transform
from comex.cli import configurar_log, parse_anos
from comex.db.engine import BancoIndisponivel, aguardar_banco, descrever, get_engine
from comex.load import sem_segredos
from comex.rede import criar_sessao


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Checagens de qualidade do banco carregado.")
    parser.add_argument(
        "--anos", type=parse_anos, help="limita as checagens 1 e 5 (padrão: anos do banco)"
    )
    parser.add_argument(
        "--rapido", action="store_true", help="não lê o lake (pula as checagens 1 e 5)"
    )
    parser.add_argument(
        "--conferir-api",
        action="store_true",
        help="confere um número na API pública do Comex Stat (envia só o filtro da consulta)",
    )
    parser.add_argument(
        "--api-ano", type=int, help=f"ano da conferência na API (padrão: {quality.ANO_API_PADRAO})"
    )
    parser.add_argument(
        "--timeout", type=float, default=30, help="espera pelo lake e pelo banco (s)"
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    configurar_log(args.verbose)
    try:
        config.validar("pg", *(() if args.rapido else ("s3",)))
    except config.ConfigError as erro:
        print(erro, file=sys.stderr)
        return 1

    engine = get_engine()
    print(f"Banco: {descrever(engine)}")
    con = base = None
    try:
        aguardar_banco(engine, timeout=args.timeout)
        if not args.rapido:
            base = transform.base_do_lake()
            print(f"Lake:  {s3.descrever_alvo()} ({base}/)")
            s3.aguardar_lake(timeout=args.timeout)
            con = transform.conectar()
    except (BancoIndisponivel, s3.LakeIndisponivel, transform.ErroTransformacao) as erro:
        print(f"ERRO: {sem_segredos(str(erro))}", file=sys.stderr)
        return 1
    print(flush=True)

    checagens = quality.executar_checagens(
        engine,
        con=con,
        base=base,
        anos=args.anos,
        sessao_api=criar_sessao() if args.conferir_api else None,
        ano_api=args.api_ano,
    )
    return 0 if quality.imprimir(checagens) else 1


if __name__ == "__main__":
    sys.exit(main())
