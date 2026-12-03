"""``python -m comex.db``: cria (ou confere) o esquema no PostgreSQL do ``.env``. Idempotente."""

import argparse
import sys

from comex import config
from comex.db.engine import (
    BancoIndisponivel,
    SchemaDivergente,
    aguardar_banco,
    criar_schema,
    descrever,
    get_engine,
    resumo,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m comex.db",
        description="Cria as tabelas, constraints, índices e a view que faltarem (idempotente).",
    )
    parser.add_argument(
        "--timeout", type=float, default=30, help="segundos esperando o banco (padrão: 30)"
    )
    args = parser.parse_args(argv)

    try:
        config.validar("pg")
    except config.ConfigError as erro:
        print(erro, file=sys.stderr)
        return 1

    engine = get_engine()
    print(f"Banco: {descrever(engine)}", flush=True)
    try:
        aguardar_banco(engine, timeout=args.timeout)
        status = criar_schema(engine)
        tabelas = resumo(engine)
    except (BancoIndisponivel, SchemaDivergente) as erro:
        print(f"ERRO: {erro}", file=sys.stderr)
        return 1

    print(
        f"\n{'objeto':<18} {'status':<11} {'linhas':>8} {'PK':>3} {'FK':>3} {'CHECK':>6} {'IX':>3}"
    )
    por_tabela = {t.tabela: t for t in tabelas}
    for nome, estado in status.items():
        t = por_tabela.get(nome)
        if t:
            print(
                f"{nome:<18} {estado:<11} {t.linhas:>8} {t.pk:>3} {t.fks:>3} "
                f"{t.checks:>6} {t.indices:>3}"
            )
        else:
            print(f"{nome:<18} {estado:<11} {'(view)':>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
