import argparse
import logging
from datetime import date

import pytest

from comex.cli import LOGGERS_SILENCIADOS, configurar_log, parse_anos


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("2010-2012", [2010, 2011, 2012]),
        ("2015", [2015]),
        (" 2010-2010 ", [2010]),
        ("1997", [1997]),
    ],
)
def test_parse_anos_valido(texto, esperado):
    assert parse_anos(texto) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "2012-2010",  # invertido
        "1996",  # antes da série do Comex Stat
        f"2010-{date.today().year + 1}",  # futuro
        "abc",
        "2010-",
        "",
        "2010-2012-2014",
    ],
)
def test_parse_anos_invalido(texto):
    with pytest.raises(argparse.ArgumentTypeError):
        parse_anos(texto)


def test_verbose_nao_liga_o_debug_do_botocore():
    # O DEBUG do botocore registraria o header Authorization, com o access key ID.
    configurar_log(verbose=True)
    for nome in LOGGERS_SILENCIADOS:
        assert logging.getLogger(nome).getEffectiveLevel() >= logging.WARNING
