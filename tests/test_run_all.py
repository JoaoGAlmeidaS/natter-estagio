"""Orquestrador pipeline/run_all.py, com ``subprocess.run`` falso (nenhuma etapa roda de fato)."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PIPELINE = Path(__file__).resolve().parents[1] / "pipeline"


def _importar(nome_arquivo: str):
    spec = importlib.util.spec_from_file_location(nome_arquivo.removesuffix(".py"),
                                                  PIPELINE / nome_arquivo)  # fmt: skip
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


run_all = _importar("run_all.py")


@pytest.fixture
def chamadas(monkeypatch):
    """Registra cada comando; o código de saída de cada etapa vem de ``codigos``."""
    registro = SimpleNamespace(comandos=[], codigos={})

    def run(comando, check):
        assert check is False
        registro.comandos.append(comando)
        etapa = Path(comando[1]).name[:2]
        return SimpleNamespace(returncode=registro.codigos.get(etapa, 0))

    monkeypatch.setattr(run_all.subprocess, "run", run)
    return registro


def test_roda_as_quatro_etapas_em_ordem_com_os_argumentos(chamadas):
    argv = ["--anos", "2024-2025", "--fluxos", "exportacoes", "--conferir-api"]
    assert run_all.main(argv) == 0
    assert [c[0] for c in chamadas.comandos] == [sys.executable] * 4
    assert [Path(c[1]).name for c in chamadas.comandos] == [
        "01_extrair.py",
        "02_enviar_s3.py",
        "03_transformar_carregar.py",
        "04_validar.py",
    ]
    assert [c[2:] for c in chamadas.comandos] == [
        ["--anos", "2024-2025", "--fluxos", "exportacoes"],
        ["--anos", "2024-2025", "--somente", "exportacoes", "dados_mestres", "conferencia"],
        ["--anos", "2024-2025", "--fluxos", "exportacoes"],
        ["--anos", "2024-2025", "--conferir-api"],
    ]


def test_para_na_primeira_etapa_que_falha(chamadas, capsys):
    chamadas.codigos["02"] = 3
    assert run_all.main([]) == 3
    assert len(chamadas.comandos) == 2
    assert "interrompido na etapa 02" in capsys.readouterr().err


def test_desde_pula_as_etapas_anteriores(chamadas):
    assert run_all.main(["--desde", "03"]) == 0
    assert [c[2:] for c in chamadas.comandos] == [["--fluxos", "exportacoes", "importacoes"], []]


def test_anos_invalidos_param_antes_de_rodar(chamadas):
    with pytest.raises(SystemExit):
        run_all.main(["--anos", "1990"])
    assert chamadas.comandos == []


def test_cada_script_aceita_os_argumentos_repassados():
    """Os argumentos montados pelo run_all passam no argparse de cada script."""
    args = run_all._argumentos(["--anos", "2024-2025", "--fluxos", "importacoes", "--conferir-api"])
    for etapa, argumentos in run_all.comandos(args):
        script = _importar(run_all.ETAPAS[etapa][1])
        script._argumentos(argumentos)  # SystemExit se algum argumento fosse recusado
