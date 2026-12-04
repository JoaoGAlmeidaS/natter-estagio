"""Testes de pipeline/00_testar_credencial.py: o diagnóstico nunca pode mostrar segredos.

As chaves abaixo são falsas e de propósito não têm o formato de uma chave real.
"""

import importlib.util
from datetime import UTC, datetime
from pathlib import Path

import pytest
from botocore.stub import Stubber

from comex.config import S3Settings

_SCRIPT = Path(__file__).resolve().parents[1] / "pipeline" / "00_testar_credencial.py"
_spec = importlib.util.spec_from_file_location("testar_credencial", _SCRIPT)
testar_credencial = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(testar_credencial)

CHAVE_FALSA = "AKIATESTE0001"
SEGREDO_FALSO = "segredo-falso-de-teste"
SETTINGS = S3Settings(
    alvo="natter",
    endpoint_url=None,
    access_key=CHAVE_FALSA,
    secret_key=SEGREDO_FALSO,
    session_token=None,
    region="us-east-1",
)
AGORA = datetime(2026, 12, 3, 3, 31, tzinfo=UTC)


def _diagnosticar_com(stub_configurar):
    cliente = testar_credencial.criar_cliente_sts(SETTINGS)
    with Stubber(cliente) as stub:
        stub_configurar(stub)
        ok, linhas = testar_credencial.diagnosticar(cliente, SETTINGS, agora=AGORA)
    return ok, "\n".join(linhas)


def test_falha_mostra_so_o_codigo_e_metadados():
    ok, texto = _diagnosticar_com(
        lambda stub: stub.add_client_error(
            "get_caller_identity",
            service_error_code="InvalidClientTokenId",
            service_message="The security token included in the request is invalid.",
            http_status_code=403,
            response_meta={"RequestId": "req-teste-123"},
        )
    )
    assert not ok
    assert "código: InvalidClientTokenId (HTTP 403)" in texto
    assert "RequestId: req-teste-123" in texto
    assert "prefixo da chave: AKIA (chave permanente" in texto
    assert "AWS_SESSION_TOKEN definido: não" in texto
    assert "horário (UTC): 2026-12-03T03:31:00Z" in texto
    # Nada além dos 4 primeiros caracteres da chave, nada do secret, nem a mensagem da AWS.
    assert CHAVE_FALSA[:5] not in texto
    assert SEGREDO_FALSO not in texto
    assert "security token" not in texto


def test_formato_inesperado_e_apontado_sem_mostrar_o_valor():
    _, texto = _diagnosticar_com(
        lambda stub: stub.add_client_error("get_caller_identity", "InvalidClientTokenId", "", 403)
    )
    assert "formato do access key ID: inesperado" in texto
    assert "formato do secret: inesperado" in texto


def test_sucesso_mostra_a_identidade_com_a_conta_mascarada():
    arn = "arn:aws:iam::123456789012:user/estagio-teste"
    ok, texto = _diagnosticar_com(
        lambda stub: stub.add_response(
            "get_caller_identity", {"UserId": "ID", "Account": "123456789012", "Arn": arn}
        )
    )
    assert ok
    assert "resultado: OK" in texto
    assert "identidade: arn:aws:iam::********9012:user/estagio-teste" in texto
    assert "123456789012" not in texto
    assert SEGREDO_FALSO not in texto


@pytest.mark.parametrize(
    ("arn", "esperado"),
    [
        (
            "arn:aws:sts::123456789012:assumed-role/papel/sessao",
            "arn:aws:sts::********9012:assumed-role/papel/sessao",
        ),
        ("arn:aws:iam::123456789012:root", "arn:aws:iam::********9012:root"),
        ("sem-formato-de-arn", "sem-formato-de-arn"),
    ],
)
def test_mascarar_conta(arn, esperado):
    assert testar_credencial.mascarar_conta(arn) == esperado
