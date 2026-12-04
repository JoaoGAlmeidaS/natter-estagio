"""Etapa 00: diagnostica a credencial AWS da Natter sem expor segredos.

Chama ``sts:GetCallerIdentity`` com as variáveis ``AWS_*`` do .env (alvo ``natter``, seja
qual for o ``LAKE_TARGET``). Em caso de falha imprime só o código do erro e metadados não
sensíveis. Nunca imprime o valor das chaves nem a mensagem devolvida pela AWS.

    python pipeline/00_testar_credencial.py     # código de saída 1 se a credencial falhar

O resultado é o texto registrado em docs/decisoes.md ("Contratempo da credencial").
"""

import re
import sys
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from comex import config
from comex.cli import configurar_log
from comex.config import S3Settings

# Os 4 primeiros caracteres do access key ID dizem o tipo da chave e não são segredo.
TIPOS_DE_CHAVE = {
    "AKIA": "chave permanente de usuário IAM",
    "ASIA": "chave temporária, exige AWS_SESSION_TOKEN",
}
TAMANHO_KEY_ID = 20
TAMANHO_SECRET = 40
_CARACTERES_SECRET = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/")
# arn:<partição>:<serviço>:<região>:<conta de 12 dígitos>:<recurso>
_CONTA_NO_ARN = re.compile(r"^(arn:[^:]*:[^:]*:[^:]*:)(\d{12})(:)")


def criar_cliente_sts(settings: S3Settings) -> Any:
    return boto3.client(
        "sts",
        aws_access_key_id=settings.access_key,
        aws_secret_access_key=settings.secret_key,
        aws_session_token=settings.session_token,
        region_name=settings.region,
        config=Config(
            connect_timeout=10, read_timeout=30, retries={"max_attempts": 2, "mode": "standard"}
        ),
    )


def _formato_key_id(valor: str) -> str:
    ok = len(valor) == TAMANHO_KEY_ID and valor.isascii() and valor.isalnum() and valor.isupper()
    return "ok" if ok else f"inesperado (o esperado são {TAMANHO_KEY_ID} letras maiúsculas/dígitos)"


def _formato_secret(valor: str) -> str:
    ok = len(valor) == TAMANHO_SECRET and set(valor) <= _CARACTERES_SECRET
    return "ok" if ok else f"inesperado (o esperado são {TAMANHO_SECRET} caracteres base64)"


def mascarar_conta(arn: str) -> str:
    """Esconde o número da conta AWS no ARN (fica só o final, para reconhecer a conta).

    O número não é uma credencial, mas identifica a conta da Natter, e esta saída vai
    para a documentação de um repositório público.
    """
    return _CONTA_NO_ARN.sub(lambda m: f"{m[1]}{'*' * 8}{m[2][-4:]}{m[3]}", arn)


def diagnosticar(
    cliente_sts: Any, settings: S3Settings, agora: datetime | None = None
) -> tuple[bool, list[str]]:
    """Testa a credencial e devolve (ok, linhas do relatório). As linhas não têm segredos."""
    agora = agora or datetime.now(UTC)
    prefixo = settings.access_key[:4]
    linhas = [
        f"horário (UTC): {agora:%Y-%m-%dT%H:%M:%SZ}",
        f"região: {settings.region}",
        f"prefixo da chave: {prefixo} ({TIPOS_DE_CHAVE.get(prefixo, 'tipo desconhecido')})",
        f"formato do access key ID: {_formato_key_id(settings.access_key)}",
        f"formato do secret: {_formato_secret(settings.secret_key)}",
        f"AWS_SESSION_TOKEN definido: {'sim' if settings.session_token else 'não'}",
    ]
    try:
        identidade = cliente_sts.get_caller_identity()
    except ClientError as erro:
        codigo = erro.response.get("Error", {}).get("Code", "desconhecido")
        meta = erro.response.get("ResponseMetadata", {})
        linhas += [
            "resultado: FALHA",
            f"código: {codigo} (HTTP {meta.get('HTTPStatusCode', '?')})",
            f"RequestId: {meta.get('RequestId', '-')}",
        ]
        return False, linhas
    except BotoCoreError as erro:
        # Sem resposta da AWS (rede, DNS, timeout). Só o tipo do erro: a mensagem pode
        # conter detalhes da requisição.
        linhas += ["resultado: FALHA", f"código: {type(erro).__name__} (sem resposta da AWS)"]
        return False, linhas
    linhas += [
        "resultado: OK (credencial aceita pela AWS)",
        f"identidade: {mascarar_conta(identidade['Arn'])}",
    ]
    return True, linhas


def main() -> int:
    configurar_log()
    try:
        settings = config.s3_settings("natter")
    except config.ConfigError as erro:
        print(erro, file=sys.stderr)
        return 1
    print("Diagnóstico da credencial AWS da Natter (sts:GetCallerIdentity)")
    ok, linhas = diagnosticar(criar_cliente_sts(settings), settings)
    print("\n".join(f"  {linha}" for linha in linhas))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
