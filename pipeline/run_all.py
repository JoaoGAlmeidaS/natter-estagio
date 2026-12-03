"""Comando único: 01 extrair → 02 enviar ao lake → 03 transformar e carregar → 04 validar.

    python pipeline/run_all.py                           # pipeline completo, todos os anos
    python pipeline/run_all.py --anos 2025-2026          # só reprocessa esses anos
    python pipeline/run_all.py --desde 03 --conferir-api # recarrega e valida (lake já pronto)

Cada etapa roda no mesmo Python (``sys.executable``); o pipeline para na primeira que falhar
e devolve o código dela. As etapas são idempotentes, então rodar de novo é seguro.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path

from comex import fontes
from comex.cli import parse_anos

PASTA = Path(__file__).resolve().parent
ETAPAS = {
    "01": ("Extração (MDIC → data/raw)", "01_extrair.py"),
    "02": ("Envio ao lake", "02_enviar_s3.py"),
    "03": ("Transformação e carga", "03_transformar_carregar.py"),
    "04": ("Validação", "04_validar.py"),
}


def _anos(texto: str) -> str:
    """Valida como os scripts (``parse_anos``), mas repassa o texto original."""
    parse_anos(texto)
    return texto.strip()


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Roda o pipeline inteiro (01 → 04).")
    parser.add_argument("--anos", type=_anos, help="AAAA ou AAAA-AAAA (padrão: todos)")
    parser.add_argument(
        "--fluxos", nargs="+", choices=list(fontes.FLUXOS), default=list(fontes.FLUXOS)
    )
    parser.add_argument(
        "--desde", choices=list(ETAPAS), default="01", help="começa nesta etapa (padrão: 01)"
    )
    parser.add_argument(
        "--conferir-api", action="store_true", help="na validação, confere um número na API"
    )
    return parser.parse_args(argv)


def comandos(args: argparse.Namespace) -> list[tuple[str, list[str]]]:
    """(etapa, argumentos) a partir de ``--desde``, com o que cada script aceita."""
    anos = ["--anos", args.anos] if args.anos else []
    fluxos = ["--fluxos", *args.fluxos]
    por_etapa = {
        "01": [*anos, *fluxos],
        "02": [*anos, "--somente", *args.fluxos, "dados_mestres", "conferencia"],
        "03": [*anos, *fluxos],
        "04": [*anos, *(["--conferir-api"] if args.conferir_api else [])],
    }
    return [(etapa, argumentos) for etapa, argumentos in por_etapa.items() if etapa >= args.desde]


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    inicio = time.monotonic()
    for etapa, argumentos in comandos(args):
        titulo, script = ETAPAS[etapa]
        comando = [sys.executable, str(PASTA / script), *argumentos]
        print(f"\n=== {etapa} {titulo}: {script} {' '.join(argumentos)}", flush=True)
        t = time.monotonic()
        codigo = subprocess.run(comando, check=False).returncode
        print(f"=== {etapa} terminou em {time.monotonic() - t:.0f} s (código {codigo})", flush=True)
        if codigo != 0:
            print(f"\nPipeline interrompido na etapa {etapa} ({script}).", file=sys.stderr)
            return codigo
    print(f"\nPipeline concluído em {time.monotonic() - inicio:.0f} s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
