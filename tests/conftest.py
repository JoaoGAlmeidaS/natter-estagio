"""Fixtures compartilhadas pelos testes."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import ClientError
from pg_temporario import MOTIVO_PULO, pg_disponivel
from sqlalchemy import create_engine

from comex import config


def _erro(codigo: str, status: int, operacao: str) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": codigo, "Message": codigo},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        operacao,
    )


class _Paginador:
    def __init__(self, lake: "LakeFalso") -> None:
        self.lake = lake

    def paginate(self, Bucket: str, Prefix: str = ""):  # noqa: N803 (nomes da API do boto3)
        self.lake._checar_bucket(Bucket, "ListObjectsV2")
        chaves = sorted(k for k in self.lake.objetos if k.startswith(Prefix))
        if not chaves:
            yield {"KeyCount": 0}
            return
        for i in range(0, len(chaves), self.lake.tamanho_pagina):
            lote = chaves[i : i + self.lake.tamanho_pagina]
            yield {
                "KeyCount": len(lote),
                "Contents": [{"Key": k, "Size": self.lake.objetos[k]["bytes"]} for k in lote],
            }


class LakeFalso:
    """Cliente S3 em memória com só o que ``comex.s3`` usa. Registra cada upload."""

    def __init__(self, bucket: str = "natter-estagio", tamanho_pagina: int = 1000) -> None:
        self.bucket = bucket
        self.tamanho_pagina = tamanho_pagina
        self.objetos: dict[str, dict] = {}
        self.uploads: list[str] = []
        self.meta = SimpleNamespace(endpoint_url="http://localhost:9000")

    def _checar_bucket(self, bucket: str, operacao: str) -> None:
        if bucket != self.bucket:
            raise _erro("NoSuchBucket", 404, operacao)

    def colocar(self, chave: str, corpo: bytes, sha256: str | None = None) -> None:
        metadata = {"sha256": sha256} if sha256 else {}
        self.objetos[chave] = {
            "bytes": len(corpo),
            "metadata": metadata,
            "content_type": "text/csv",
            "corpo": corpo,
        }

    def head_object(self, Bucket: str, Key: str) -> dict:  # noqa: N803
        self._checar_bucket(Bucket, "HeadObject")
        if Key not in self.objetos:
            raise _erro("404", 404, "HeadObject")
        objeto = self.objetos[Key]
        return {
            "ContentLength": objeto["bytes"],
            "Metadata": dict(objeto["metadata"]),
            "ContentType": objeto["content_type"],
        }

    def upload_file(self, Filename, Bucket, Key, ExtraArgs=None, Config=None) -> None:  # noqa: N803
        self._checar_bucket(Bucket, "PutObject")
        extras = ExtraArgs or {}
        corpo = Path(Filename).read_bytes()
        self.objetos[Key] = {
            "bytes": len(corpo),
            "metadata": dict(extras.get("Metadata", {})),
            "content_type": extras.get("ContentType"),
            "corpo": corpo,
        }
        self.uploads.append(Key)

    def list_objects_v2(self, Bucket: str, Prefix: str = "", MaxKeys: int = 1000) -> dict:  # noqa: N803
        self._checar_bucket(Bucket, "ListObjectsV2")
        chaves = sorted(k for k in self.objetos if k.startswith(Prefix))[:MaxKeys]
        return {
            "KeyCount": len(chaves),
            "Contents": [{"Key": k, "Size": self.objetos[k]["bytes"]} for k in chaves],
        }

    def get_paginator(self, nome: str) -> _Paginador:
        assert nome == "list_objects_v2"
        return _Paginador(self)


@pytest.fixture
def lake_falso():
    return LakeFalso


@pytest.fixture(scope="session")
def pg_admin():
    """Engine do banco do .env para criar e apagar os schemas ``teste_*`` (ver pg_temporario)."""
    if not pg_disponivel():
        pytest.skip(MOTIVO_PULO)
    eng = create_engine(config.PG_URL)
    yield eng
    eng.dispose()
