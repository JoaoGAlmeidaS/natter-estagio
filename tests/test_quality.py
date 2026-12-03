"""Checagens de qualidade sobre o mini-lake carregado num schema temporário do PostgreSQL."""

import importlib.util
from datetime import date
from pathlib import Path

import pytest
import requests
from mini_lake import escrever_conferencia, montar_lake
from pg_temporario import MOTIVO_PULO, pg_disponivel, schema_temporario
from sqlalchemy import text

from comex import config, load, quality, transform
from comex.db.engine import criar_schema

_SCRIPT = Path(__file__).resolve().parents[1] / "pipeline" / "04_validar.py"
_spec = importlib.util.spec_from_file_location("validar", _SCRIPT)
script04 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script04)

pytestmark = pytest.mark.skipif(not pg_disponivel(), reason=MOTIVO_PULO)

HOJE = date(2023, 7, 10)  # o mini-lake vai até 05/2023: 2 meses de atraso


class _Resposta:
    def __init__(self, corpo):
        self.corpo = corpo

    def raise_for_status(self):
        pass

    def json(self):
        return self.corpo


class SessaoFalsa:
    """Imita a API do Comex Stat sem rede; guarda os pedidos."""

    def __init__(self, fob=505, kg=1010, erro=None):
        self.fob, self.kg, self.erro = fob, kg, erro
        self.pedidos = []

    def post(self, url, json, timeout):
        self.pedidos.append((url, json))
        if self.erro:
            raise self.erro
        item = {"year": "2023", "headingCode": "1201", "metricFOB": str(self.fob),
                "metricKG": str(self.kg)}  # fmt: skip
        return _Resposta({"data": {"list": [item]}, "success": True})


@pytest.fixture
def carregado(pg_admin, tmp_path):
    base = montar_lake(tmp_path / "lake")
    with schema_temporario(pg_admin) as eng:
        load.executar_carga((2023,), engine=eng, base=base, con=transform.conectar(lake=False))
        yield eng, base


def checar(engine, base=None, hoje=HOJE, **kwargs):
    con = transform.conectar(lake=False) if base else None
    checagens = quality.executar_checagens(engine, con=con, base=base, hoje=hoje, **kwargs)
    return {c.numero: c for c in checagens}


def executar(engine, sql):
    with engine.begin() as c:
        c.execute(text(sql))


def test_tudo_ok_no_mini_lake(carregado):
    engine, base = carregado
    sessao = SessaoFalsa()
    checagens = checar(engine, base, sessao_api=sessao)

    assert {n: c.ok for n, c in checagens.items()} == dict.fromkeys(checagens, True)
    assert list(checagens) == ["1", "2", "3", "4", "5", "6a", "6b", "6c", "6d", "7", "8"]
    assert "6 linhas no lake → 5 no banco (1 chave(s) duplicada(s) somada(s))" in (
        checagens["1"].detalhe
    )
    assert checagens["6b"].detalhe == "de 500 (2023) a 500 (2023) US$/t"
    url, corpo = sessao.pedidos[0]
    assert url == quality.URL_API
    assert corpo["filters"] == [{"filter": "heading", "values": ["1201"]}]
    assert corpo["period"] == {"from": "2023-01", "to": "2023-12"} and corpo["flow"] == "export"


def test_fob_alterado_no_banco_quebra_a_reconciliacao(carregado):
    engine, base = carregado
    executar(engine, "UPDATE fato_exportacoes SET vl_fob = vl_fob + 1 WHERE co_sh4 = '1005'")
    checagens = checar(engine, base)
    assert checagens["1"].ok is False
    assert "exportacoes 2023 SH4 1005: banco (1, 300, 121) × lake (1, 300, 120)" in (
        checagens["1"].detalhe
    )
    assert all(checagens[n].ok for n in ("2", "3", "4", "5"))


def test_total_oficial_divergente_falha(carregado):
    engine, base = carregado
    escrever_conferencia(Path(base), "exportacoes", {2023: (6, 1499, 999)})
    checagens = checar(engine, base)
    assert checagens["5"].ok is False and "exportacoes 2023: oficial (6, 1499, 999)" in (
        checagens["5"].detalhe
    )
    assert checagens["1"].ok  # a reconciliação dos SH4 escolhidos não depende dos oficiais


def test_sanidade_detecta_preco_lideranca_e_atraso(carregado):
    engine, _ = carregado
    executar(engine, "UPDATE fato_exportacoes SET vl_fob = 50 WHERE co_sh4 = '1201'")
    checagens = checar(engine, hoje=date(2024, 6, 1))
    assert checagens["6a"].ok is False and "2023: 1005" in checagens["6a"].detalhe
    assert checagens["6b"].ok is False and "2023: 50" in checagens["6b"].detalhe
    assert checagens["6c"].ok is False and "13 mês(es)" in checagens["6c"].detalhe
    assert checagens["1"].ok is None and checagens["8"].ok is None  # puladas


def test_defasagem_so_vale_para_o_ano_corrente(carregado):
    engine, _ = carregado
    checagem = checar(engine, hoje=date(2026, 12, 3))["6c"]
    assert checagem.ok is None and checagem.rotulo == "PULADA"


def test_sh4_nao_escolhido_marcado_falha(carregado):
    engine, _ = carregado
    executar(engine, "UPDATE dim_ncm SET produto = 'soja', categoria = 'x', selecionado = true "
             "WHERE co_sh4 = '0201'")  # fmt: skip
    assert checar(engine)["6d"].ok is False


def test_ultima_carga_com_erro_falha(carregado):
    engine, _ = carregado
    executar(engine, "INSERT INTO etl_execucoes (status, mensagem) VALUES ('erro', 'caiu')")
    checagem = checar(engine)["7"]
    assert checagem.ok is False and checagem.detalhe.endswith(": caiu")


def test_api_divergente_ou_fora_do_ar_falha(carregado):
    engine, _ = carregado
    assert checar(engine, sessao_api=SessaoFalsa(fob=1))["8"].ok is False
    fora = checar(engine, sessao_api=SessaoFalsa(erro=requests.ConnectionError("sem rede")))["8"]
    assert fora.ok is False and fora.detalhe == "ConnectionError: sem rede"
    assert (
        "2030 não está no banco"
        in checar(engine, sessao_api=SessaoFalsa(), ano_api=2030)["8"].detalhe
    )


def test_lake_indisponivel_falha_1_e_5_e_as_outras_seguem(carregado, tmp_path):
    engine, _ = carregado
    checagens = checar(engine, (tmp_path / "nao_existe").as_posix())
    assert checagens["1"].ok is False and checagens["1"].detalhe.startswith("lake: ")
    assert checagens["5"].ok is False
    assert all(checagens[n].ok for n in ("2", "3", "4", "6a", "6b", "6c", "6d", "7"))


def test_banco_vazio(pg_admin, tmp_path):
    base = montar_lake(tmp_path)
    with schema_temporario(pg_admin) as eng:
        criar_schema(eng)
        checagens = checar(eng, base)
    assert "nenhum ano no banco" in checagens["1"].detalhe
    assert "nenhuma execução" in checagens["7"].detalhe
    assert checagens["6a"].ok is False and checagens["2"].ok and checagens["3"].ok


def test_imprimir_conta_falhas_e_puladas(capsys):
    checagens = [
        quality.Checagem("1", "a", True, "x"),
        quality.Checagem("2", "b", False, "y"),
        quality.Checagem("8", "c", None, "pulada"),
    ]
    assert quality.imprimir(checagens) is False
    saida = capsys.readouterr().out
    assert "FALHA  2   b: y" in saida and "1/2 checagem(ns) OK, 1 pulada(s)" in saida


# --- pipeline/04_validar.py ---


def _preparar_script(monkeypatch, engine, base):
    conectar = transform.conectar
    monkeypatch.setattr(config, "validar", lambda *_: None)
    monkeypatch.setattr(script04, "get_engine", lambda: engine)
    monkeypatch.setattr(script04.s3, "descrever_alvo", lambda: "alvo=local")
    monkeypatch.setattr(script04.s3, "aguardar_lake", lambda **_: None)
    monkeypatch.setattr(transform, "base_do_lake", lambda: base)
    monkeypatch.setattr(transform, "conectar", lambda *a, **k: conectar(lake=False))


def test_script_04_ok_e_falha(carregado, monkeypatch, capsys):
    engine, base = carregado
    _preparar_script(monkeypatch, engine, base)
    assert script04.main([]) == 0
    saida = capsys.readouterr().out
    assert "OK     1   Reconciliação lake × PostgreSQL" in saida
    assert "PULADA 8" in saida

    executar(engine, "UPDATE fato_exportacoes SET vl_fob = 50 WHERE co_sh4 = '1201'")
    assert script04.main(["--rapido"]) == 1
    saida = capsys.readouterr().out
    assert "FALHA  6b" in saida and "PULADA 1" in saida and "Lake:" not in saida
