"""Etapa 00: prepara o lake local (MinIO) para receber os arquivos brutos.

Pré-requisito: ``docker compose up -d lake``.

Espera o serviço responder, cria o bucket (só no alvo local) e mostra endpoint, bucket e
prefixo. Reexecutar é seguro: um bucket existente é mantido como está.

    python pipeline/00_preparar_lake.py
    python pipeline/00_preparar_lake.py --timeout 60   # máquina lenta para subir o container

Com ``LAKE_TARGET=natter`` não faz nada: o bucket da AWS é da Natter (ver
pipeline/00_testar_credencial.py).
"""

import argparse
import logging
import sys

from botocore.exceptions import ClientError

from comex import config, s3
from comex.cli import configurar_log

log = logging.getLogger("00_preparar_lake")

CONSOLE_LOCAL = "http://localhost:9001"  # porta publicada no docker-compose.yml


def _argumentos(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sobe o bucket do lake local e confere o acesso.")
    parser.add_argument(
        "--timeout", type=float, default=30, help="segundos de espera pelo lake (padrão: 30)"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _argumentos(argv)
    configurar_log()
    try:
        cfg = config.s3()
        settings = config.s3_settings()
    except config.ConfigError as erro:
        log.error("%s", erro)
        return 1
    log.info("%s", s3.descrever_alvo(settings))

    if not settings.is_local:
        print(
            "LAKE_TARGET=natter: nada a preparar, porque o bucket da AWS é administrado pela "
            "Natter.\nPara testar a credencial: python pipeline/00_testar_credencial.py"
        )
        return 0

    try:
        s3.aguardar_lake(settings, timeout=args.timeout)
        cliente = s3.get_client(settings)
        situacao = s3.garantir_bucket(cliente, settings, cfg.bucket)
        paginas = cliente.get_paginator("list_objects_v2").paginate(
            Bucket=cfg.bucket, Prefix=f"{cfg.prefixo}/"
        )
        objetos = sum(pagina.get("KeyCount", 0) for pagina in paginas)
    except s3.LakeIndisponivel as erro:
        log.error("%s", erro)
        return 1
    except ClientError as erro:
        # Só o código: a mensagem do servidor não acrescenta nada e pode citar a chave.
        log.error("o lake recusou a operação: %s", erro.response.get("Error", {}).get("Code"))
        return 1

    print(
        f"\nLake local pronto\n"
        f"  endpoint: {settings.endpoint_url}\n"
        f"  bucket:   {cfg.bucket} ({'criado agora' if situacao == 'criado' else 'já existia'})\n"
        f"  prefixo:  s3://{cfg.bucket}/{cfg.prefixo}/ ({objetos} objeto(s))\n"
        f"  console:  {CONSOLE_LOCAL} (usuário e senha: LOCAL_S3_ACCESS_KEY/LOCAL_S3_SECRET_KEY)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
