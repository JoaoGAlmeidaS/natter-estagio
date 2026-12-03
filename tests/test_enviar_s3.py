"""Testes de ponta a ponta de pipeline/02_enviar_s3.py contra um lake falso em memória."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from botocore.exceptions import ClientError

from comex import config, s3

_SCRIPT = Path(__file__).resolve().parents[1] / "pipeline" / "02_enviar_s3.py"
_spec = importlib.util.spec_from_file_location("enviar_s3", _SCRIPT)
enviar_s3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(enviar_s3)

PREFIXO = "maria_comex"
AMBIENTE = {
    "LAKE_TARGET": "local",
    "LOCAL_S3_ENDPOINT": "http://localhost:9000",
    "LOCAL_S3_ACCESS_KEY": "usuario_local_teste",
    "LOCAL_S3_SECRET_KEY": "senha_local_teste",
    "LOCAL_S3_REGION": "us-east-1",
    "AWS_ACCESS_KEY_ID": "chave_de_teste",
    "AWS_SECRET_ACCESS_KEY": "segredo_de_teste",
    "AWS_SESSION_TOKEN": "",
    "AWS_DEFAULT_REGION": "us-east-1",
    "S3_BUCKET": "natter-estagio",
    "S3_PREFIX": PREFIXO,
}
ARQUIVOS = {
    ("exportacoes", 2010, "EXP_2010_MUN.csv"): b'"CO_ANO";"CO_MES"\n"2010";"01"\n',
    ("dados_mestres", None, "PAIS.csv"): b'"CO_PAIS";"NO_PAIS"\n"105";"Brasil"\n',
}


class LakeRecusado:
    """Alvo cuja credencial é recusada (como a da Natter hoje)."""

    def get_paginator(self, nome):
        raise ClientError(
            {"Error": {"Code": "InvalidAccessKeyId"}, "ResponseMetadata": {"HTTPStatusCode": 403}},
            "ListObjectsV2",
        )


@pytest.fixture
def cenario(tmp_path, monkeypatch, lake_falso):
    for nome, valor in AMBIENTE.items():
        monkeypatch.setenv(nome, valor)
    config.s3_settings.cache_clear()
    config.s3.cache_clear()

    raw, manifest_dir = tmp_path / "raw", tmp_path / "manifest"
    entradas = []
    for (categoria, ano, nome), corpo in ARQUIVOS.items():
        (raw / categoria).mkdir(parents=True, exist_ok=True)
        (raw / categoria / nome).write_bytes(corpo)
        entradas.append(
            {
                "categoria": categoria,
                "fluxo": categoria if ano else None,
                "ano": ano,
                "nome": nome,
                "url": f"https://exemplo/{nome}",
                "arquivo_local": f"{categoria}/{nome}",
                "bytes": len(corpo),
                "sha256": hashlib.sha256(corpo).hexdigest(),
                "baixado_em": "2026-12-03T04:00:00+00:00",
            }
        )
    manifest_dir.mkdir()
    (manifest_dir / "manifest.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in entradas), encoding="utf-8"
    )
    monkeypatch.setattr(config, "RAW_DIR", raw)
    monkeypatch.setattr(config, "MANIFEST_DIR", manifest_dir)

    lakes = {"local": lake_falso(), "natter": lake_falso()}
    monkeypatch.setattr(s3, "get_client", lambda settings=None, **_: lakes[settings.alvo])
    monkeypatch.setattr(s3, "aguardar_lake", lambda *a, **k: None)
    yield lakes, raw
    config.s3_settings.cache_clear()
    config.s3.cache_clear()


def test_envio_completo_publica_manifesto_e_reexecucao_pula_tudo(cenario, capsys):
    lakes, _ = cenario
    lake = lakes["local"]
    assert enviar_s3.main([]) == 0
    assert sorted(lake.uploads) == [
        f"{PREFIXO}/_manifest/manifest.jsonl",
        f"{PREFIXO}/dados_mestres/PAIS.csv",
        f"{PREFIXO}/exportacoes/ano=2010/EXP_2010_MUN.csv",
    ]
    exp = lake.objetos[f"{PREFIXO}/exportacoes/ano=2010/EXP_2010_MUN.csv"]
    assert exp["corpo"] == ARQUIVOS[("exportacoes", 2010, "EXP_2010_MUN.csv")]
    assert set(exp["metadata"]) == {"sha256", "source_url", "downloaded_at"}
    assert lake.objetos[f"{PREFIXO}/_manifest/manifest.jsonl"]["content_type"] == (
        "application/x-ndjson"
    )
    saida = capsys.readouterr().out
    assert (
        "Destino: alvo=local  endpoint=http://localhost:9000  s3://natter-estagio/maria_comex/"
        in (saida)
    )
    assert "Conferência no lake: 2/2" in saida

    assert enviar_s3.main([]) == 0
    assert len(lake.uploads) == 3  # nada reenviado
    linha_total = next(linha for linha in capsys.readouterr().out.splitlines() if "total" in linha)
    assert linha_total.split()[1:] == ["0", "0", "3", "0"]  # enviado atualizado pulado falhou


def test_envio_parcial_nao_publica_manifesto(cenario):
    lakes, _ = cenario
    assert enviar_s3.main(["--somente", "dados_mestres"]) == 0
    assert lakes["local"].uploads == [f"{PREFIXO}/dados_mestres/PAIS.csv"]
    assert enviar_s3.main(["--somente", "exportacoes", "--anos", "2011"]) == 1  # nada selecionado


def test_arquivo_local_alterado_falha_e_nao_publica_manifesto(cenario):
    lakes, raw = cenario
    (raw / "dados_mestres" / "PAIS.csv").write_bytes(b"conteudo alterado depois do download")
    assert enviar_s3.main([]) == 1
    assert lakes["local"].uploads == [f"{PREFIXO}/exportacoes/ano=2010/EXP_2010_MUN.csv"]


def test_listar_mostra_sha256_de_cada_objeto(cenario, capsys):
    enviar_s3.main([])
    capsys.readouterr()
    assert enviar_s3.main(["--listar"]) == 0
    saida = capsys.readouterr().out
    assert "3 objeto(s)" in saida
    assert "0 sem o metadado sha256" in saida


def test_comparar_alvos(cenario, monkeypatch, capsys):
    lakes, _ = cenario
    enviar_s3.main([])
    lakes["natter"].objetos = copy.deepcopy(lakes["local"].objetos)
    assert enviar_s3.main(["--comparar-alvos"]) == 0
    assert "100% igual" in capsys.readouterr().out

    chave = next(iter(lakes["natter"].objetos))
    lakes["natter"].objetos[chave]["metadata"]["sha256"] = "outro"
    assert enviar_s3.main(["--comparar-alvos"]) == 1
    assert f"divergente: {chave.removeprefix(PREFIXO + '/')}" in capsys.readouterr().out

    lakes["natter"] = LakeRecusado()
    assert enviar_s3.main(["--comparar-alvos"]) == 1
    assert "natter: indisponível (InvalidAccessKeyId)" in capsys.readouterr().out
