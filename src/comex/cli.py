"""Utilitários de linha de comando compartilhados pelos scripts de pipeline/."""

import argparse
import logging
from datetime import date

from comex.config import ANO_MINIMO_FONTE


def parse_anos(texto: str) -> list[int]:
    """Converte ``"2010-2026"`` em ``[2010, ..., 2026]`` e ``"2015"`` em ``[2015]``.

    Levanta ``argparse.ArgumentTypeError``, então serve direto como ``type=`` do argparse.
    """
    texto = texto.strip()
    try:
        if "-" in texto:
            inicio_txt, fim_txt = texto.split("-", 1)
            inicio, fim = int(inicio_txt), int(fim_txt)
        else:
            inicio = fim = int(texto)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"anos inválidos: {texto!r} (use AAAA ou AAAA-AAAA)"
        ) from None

    corrente = date.today().year
    if inicio > fim:
        raise argparse.ArgumentTypeError(f"intervalo invertido: {texto!r}")
    if inicio < ANO_MINIMO_FONTE or fim > corrente:
        raise argparse.ArgumentTypeError(
            f"anos fora do intervalo {ANO_MINIMO_FONTE}-{corrente}: {texto!r}"
        )
    return list(range(inicio, fim + 1))


# No nível DEBUG o botocore registra o header Authorization, que contém o access key ID
# completo. Esses loggers ficam em WARNING mesmo com --verbose.
LOGGERS_SILENCIADOS = ("botocore", "boto3", "s3transfer", "urllib3")


def configurar_log(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    for nome in LOGGERS_SILENCIADOS:
        logging.getLogger(nome).setLevel(logging.WARNING)
