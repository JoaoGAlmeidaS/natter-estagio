"""Testes do download contra um servidor HTTP local (sem rede externa)."""

import hashlib
import http.server
import threading
from collections import Counter
from dataclasses import dataclass
from datetime import date

import pytest
from tenacity import wait_none

from comex.extract import (
    ErroDownload,
    ErroTransitorio,
    Manifesto,
    baixar,
    colunas_da_linha,
    precisa_baixar,
    processar,
    ultimo_ano_disponivel,
)
from comex.fontes import COLUNAS_MUN, Arquivo
from comex.rede import criar_sessao

CSV_OK = (
    b'"CO_ANO";"CO_MES";"SH4";"CO_PAIS";"SG_UF_MUN";"CO_MUN";"KG_LIQUIDO";"VL_FOB"\r\n'
    b'"2010";"06";"0207";"198";"PR";"4118204";6750589;10963969\r\n'
    b'"2010";"06";"8708";"890";"RS";"4305108";123;6295\r\n'
)
LINHA_EXTRA = b'"2010";"07";"1201";"160";"MT";"5107925";1000;500\r\n'
# O que o servidor do MDIC devolve, com HTTP 200, para um arquivo que não existe.
JOOMLA = b"<?php\n/**\n * @package    Joomla.Site\n */\ndefine('JOOMLA_MINIMUM_PHP', '5.3.10');\n"
CAMINHO = "/EXP_2010_MUN.csv"
DESTINO = "exportacoes/EXP_2010_MUN.csv"


@dataclass
class Rota:
    corpo: bytes
    etag: str = '"v1"'
    last_modified: str = "Wed, 07 Apr 2021 19:19:52 GMT"
    falhas_antes: int = 0  # quantos GETs respondem 503 antes de funcionar
    bytes_faltando: int = 0  # >0: anuncia mais bytes do que envia (conexão cai)


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # silencia o log do servidor de teste
        pass

    def _responder(self, com_corpo: bool) -> None:
        self.server.contagem[(self.command, self.path)] += 1
        rota = self.server.rotas.get(self.path)
        if rota is None or (self.command == "GET" and rota.falhas_antes > 0):
            if rota is not None:
                rota.falhas_antes -= 1
            self.send_response(404 if rota is None else 503)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(rota.corpo) + rota.bytes_faltando))
        self.send_header("ETag", rota.etag)
        self.send_header("Last-Modified", rota.last_modified)
        self.end_headers()
        if com_corpo:
            self.wfile.write(rota.corpo)

    def do_GET(self):
        self._responder(com_corpo=True)

    def do_HEAD(self):
        self._responder(com_corpo=False)


@pytest.fixture
def servidor():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    srv.rotas = {}
    srv.contagem = Counter()
    srv.url = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def sessao():
    s = criar_sessao()
    s.trust_env = False  # ignora proxies do ambiente para falar com 127.0.0.1
    return s


def _arquivo(srv, caminho: str = CAMINHO) -> Arquivo:
    return Arquivo(
        "exportacoes", caminho.lstrip("/"), srv.url + caminho, COLUNAS_MUN, "exportacoes", 2010
    )


def _rodar(srv, sessao, tmp_path, **kwargs):
    manifesto = Manifesto(tmp_path / "manifest" / "manifest.jsonl")
    resultados = processar(
        sessao,
        [_arquivo(srv)],
        tmp_path / "raw",
        manifesto,
        tentativas=3,
        espera=wait_none(),
        **kwargs,
    )
    return resultados[0], manifesto


def _arquivos_em(pasta):
    return sorted(p.name for p in pasta.rglob("*") if p.is_file()) if pasta.exists() else []


def test_download_valido_registra_no_manifesto(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK)
    resultado, manifesto = _rodar(servidor, sessao, tmp_path)

    assert resultado.status == "baixado"
    destino = tmp_path / "raw" / DESTINO
    assert destino.read_bytes() == CSV_OK  # byte a byte, sem .part sobrando
    assert _arquivos_em(tmp_path / "raw") == ["EXP_2010_MUN.csv"]

    entrada = manifesto.get(DESTINO)
    assert entrada["sha256"] == hashlib.sha256(CSV_OK).hexdigest()
    assert entrada["bytes"] == len(CSV_OK)
    assert entrada["linhas_dados"] == 2
    assert (entrada["etag"], entrada["fluxo"], entrada["ano"]) == ('"v1"', "exportacoes", 2010)
    assert entrada["tls_verificado"] is True
    assert Manifesto(manifesto.caminho).get(DESTINO) == entrada  # JSONL relido igual


def test_segunda_execucao_pula_sem_baixar(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK)
    _rodar(servidor, sessao, tmp_path)
    resultado, _ = _rodar(servidor, sessao, tmp_path)

    assert resultado.status == "pulado"
    assert servidor.contagem[("GET", CAMINHO)] == 1
    assert servidor.contagem[("HEAD", CAMINHO)] == 1


def test_revisao_no_servidor_e_rebaixada(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK)
    _rodar(servidor, sessao, tmp_path)
    servidor.rotas[CAMINHO] = Rota(CSV_OK + LINHA_EXTRA, etag='"v2"')
    resultado, manifesto = _rodar(servidor, sessao, tmp_path)

    assert resultado.status == "atualizado"
    assert manifesto.get(DESTINO)["linhas_dados"] == 3
    assert (tmp_path / "raw" / DESTINO).read_bytes() == CSV_OK + LINHA_EXTRA


def test_force_rebaixa_mesmo_inalterado(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK)
    _rodar(servidor, sessao, tmp_path)
    resultado, _ = _rodar(servidor, sessao, tmp_path, forcar=True)

    assert resultado.status == "baixado"
    assert servidor.contagem[("GET", CAMINHO)] == 2


def test_soft_404_do_mdic_e_recusado_sem_repetir(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(JOOMLA)
    resultado, manifesto = _rodar(servidor, sessao, tmp_path)

    assert resultado.status == "falhou"
    assert "cabeçalho inesperado" in resultado.mensagem
    assert _arquivos_em(tmp_path / "raw") == []
    assert manifesto.entradas == {}
    assert servidor.contagem[("GET", CAMINHO)] == 1


def test_http_404_nao_repete(servidor, sessao, tmp_path):
    with pytest.raises(ErroDownload, match="HTTP 404"):
        baixar(sessao, _arquivo(servidor), tmp_path / DESTINO, tentativas=3, espera=wait_none())
    assert servidor.contagem[("GET", CAMINHO)] == 1


def test_erro_5xx_e_repetido_ate_funcionar(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK, falhas_antes=2)
    meta = baixar(sessao, _arquivo(servidor), tmp_path / DESTINO, tentativas=3, espera=wait_none())

    assert meta["bytes"] == len(CSV_OK)
    assert servidor.contagem[("GET", CAMINHO)] == 3


def test_download_truncado_e_repetido_e_nao_deixa_lixo(servidor, sessao, tmp_path):
    servidor.rotas[CAMINHO] = Rota(CSV_OK, bytes_faltando=100)
    with pytest.raises(ErroTransitorio):
        baixar(sessao, _arquivo(servidor), tmp_path / DESTINO, tentativas=2, espera=wait_none())

    assert servidor.contagem[("GET", CAMINHO)] == 2
    assert _arquivos_em(tmp_path) == []


def test_ultimo_ano_ignora_soft_404(servidor, sessao):
    servidor.rotas["/EXP_2026_MUN.csv"] = Rota(JOOMLA)  # ainda não publicado: 200 + PHP
    servidor.rotas["/EXP_2025_MUN.csv"] = Rota(CSV_OK)
    hoje = date(2026, 12, 3)
    assert ultimo_ano_disponivel(sessao, hoje=hoje, base=servidor.url) == 2025

    servidor.rotas["/EXP_2026_MUN.csv"] = Rota(CSV_OK)
    assert ultimo_ano_disponivel(sessao, hoje=hoje, base=servidor.url) == 2026


ENTRADA = {"bytes": 10, "etag": '"v1"', "http_last_modified": "Wed, 07 Apr 2021"}
REMOTO = {"bytes": 10, "etag": '"v1"', "last_modified": "Wed, 07 Apr 2021"}


@pytest.mark.parametrize(
    ("entrada", "tamanho_local", "remoto", "forcar", "esperado"),
    [
        (ENTRADA, 10, REMOTO, False, False),
        (ENTRADA, 10, REMOTO, True, True),
        (None, 10, REMOTO, False, True),
        (ENTRADA, None, REMOTO, False, True),
        (ENTRADA, 9, REMOTO, False, True),
        (ENTRADA, 10, None, False, True),
        (ENTRADA, 10, {**REMOTO, "etag": '"v2"'}, False, True),
        (ENTRADA, 10, {**REMOTO, "last_modified": "Thu, 08 Apr 2021"}, False, True),
        (ENTRADA, 10, {"bytes": None, "etag": None, "last_modified": None}, False, True),
        (ENTRADA, 10, {**REMOTO, "etag": None}, False, False),
    ],
)
def test_precisa_baixar(entrada, tamanho_local, remoto, forcar, esperado):
    decisao, motivo = precisa_baixar(entrada, tamanho_local, remoto, forcar)
    assert decisao is esperado
    assert motivo


def test_colunas_da_linha_aceita_bom_aspas_e_crlf():
    assert colunas_da_linha(b'\xef\xbb\xbf"CO_ANO";"CO_MES"\r\n') == ("CO_ANO", "CO_MES")
    assert colunas_da_linha(b"CO_ANO;CO_MES") == ("CO_ANO", "CO_MES")
