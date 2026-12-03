"""Etapa 03: lê o lake com DuckDB, trata e carrega no PostgreSQL de forma idempotente.

    python pipeline/03_transformar_carregar.py                    # todos os anos do lake
    python pipeline/03_transformar_carregar.py --anos 2025-2026   # só reprocessa esses anos

Passos: criar schema → dimensões (upsert) → fatos por ano (DELETE + INSERT numa transação)
→ resumo lido do próprio banco. Estratégia de reexecução: README, seção "Carga".
"""

import argparse
import logging
import sys

import duckdb
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.exc import SQLAlchemyError

from comex import config, load, s3, transform
from comex.cli import configurar_log, parse_anos
from comex.db.engine import (
    BancoIndisponivel,
    SchemaDivergente,
    aguardar_banco,
    descrever,
    get_engine,
)

log = logging.getLogger("03_transformar_carregar")


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Transforma (DuckDB, lendo do lake) e carrega no PostgreSQL."
    )
    parser.add_argument(
        "--anos", type=parse_anos, help="AAAA ou AAAA-AAAA (padrão: todos os anos do lake)"
    )
    parser.add_argument(
        "--fluxos", nargs="+", choices=transform.FLUXOS, default=list(transform.FLUXOS)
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
        config.validar("s3", "anos", "pg")
    except config.ConfigError as erro:
        print(erro, file=sys.stderr)
        return 1

    engine = get_engine()
    print(f"Lake:  {s3.descrever_alvo()} ({transform.base_do_lake()}/)")
    print(f"Banco: {descrever(engine)}", flush=True)
    try:
        s3.aguardar_lake(timeout=args.timeout)
        aguardar_banco(engine, timeout=args.timeout)
        resumo = load.executar_carga(args.anos, args.fluxos, engine=engine)
        anos_carregados = {a for lista in resumo.transformacao.anos.values() for a in lista}
        no_banco = load.totais_no_banco(engine, args.fluxos, anos_carregados)
    except (
        s3.LakeIndisponivel,
        BancoIndisponivel,
        SchemaDivergente,
        transform.ErroTransformacao,
    ) as erro:
        print(f"ERRO: {load.sem_segredos(str(erro))}", file=sys.stderr)
        return 1
    except (ClientError, BotoCoreError) as erro:
        print(f"ERRO ao acessar o lake: {type(erro).__name__}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, duckdb.Error) as erro:
        primeira = str(erro).strip().splitlines()[0] if str(erro).strip() else ""
        print(f"ERRO ({type(erro).__name__}): {load.sem_segredos(primeira)}", file=sys.stderr)
        return 1

    return 0 if load.imprimir_resumo(resumo, no_banco) else 1


if __name__ == "__main__":
    sys.exit(main())
