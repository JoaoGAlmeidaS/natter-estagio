"""Testes de src/comex/s3.py sem rede: Stubber do botocore e um lake falso em memória."""

import hashlib
import inspect
import re
import socket
from dataclasses import replace

import pytest
from botocore.exceptions import ClientError
from botocore.stub import Stubber

from comex import s3
from comex.config import S3Settings

LOCAL = S3Settings(
    alvo="local",
    endpoint_url="http://localhost:9000",
    access_key="usuario_local_teste",
    secret_key="senha_local_teste",
    session_token=None,
    region="us-east-1",
)
NATTER = S3Settings(
    alvo="natter",
    endpoint_url=None,
    access_key="chave_natter_teste",
    secret_key="segredo_natter_teste",
    session_token=None,
    region="us-east-1",
)
BUCKET = "natter-estagio"


def _porta_fechada() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_cliente_local_usa_endpoint_e_path_style():
    cliente = s3.get_client(LOCAL)
    assert cliente.meta.endpoint_url == "http://localhost:9000"
    assert cliente.meta.config.s3["addressing_style"] == "path"
    assert cliente.meta.region_name == "us-east-1"


def test_cliente_natter_usa_endpoint_padrao_da_aws():
    cliente = s3.get_client(NATTER)
    assert "amazonaws.com" in cliente.meta.endpoint_url
    assert not (cliente.meta.config.s3 or {}).get("addressing_style")


def test_credenciais_explicitas_ignoram_o_ambiente(monkeypatch):
    # O VS Code injeta o .env (com as AWS_*) no terminal: o alvo local não pode usá-las.
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "chave_do_ambiente")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "segredo_do_ambiente")
    credenciais = s3.get_client(LOCAL)._request_signer._credentials.get_frozen_credentials()
    assert credenciais.access_key == "usuario_local_teste"


def test_garantir_bucket_recusa_a_aws_sem_fazer_chamada():
    cliente = s3.get_client(NATTER)
    with Stubber(cliente), pytest.raises(s3.OperacaoProibida):
        # Sem respostas enfileiradas: qualquer chamada real quebraria com outro erro.
        s3.garantir_bucket(cliente, NATTER, BUCKET)


def test_garantir_bucket_recusa_cliente_da_aws_mesmo_com_settings_local():
    cliente = s3.get_client(NATTER)
    with Stubber(cliente), pytest.raises(s3.OperacaoProibida):
        s3.garantir_bucket(cliente, LOCAL, BUCKET)


def test_garantir_bucket_cria_quando_nao_existe():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error(
            "head_bucket", service_error_code="404", http_status_code=404,
            expected_params={"Bucket": BUCKET},
        )  # fmt: skip
        stub.add_response("create_bucket", {}, {"Bucket": BUCKET})
        assert s3.garantir_bucket(cliente, LOCAL, BUCKET) == "criado"
        stub.assert_no_pending_responses()


def test_garantir_bucket_existente_e_mantido():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_response("head_bucket", {}, {"Bucket": BUCKET})
        assert s3.garantir_bucket(cliente, LOCAL, BUCKET) == "ja_existia"
        stub.assert_no_pending_responses()


def test_garantir_bucket_fora_de_us_east_1_informa_a_regiao():
    settings = replace(LOCAL, region="sa-east-1")
    cliente = s3.get_client(settings)
    with Stubber(cliente) as stub:
        stub.add_client_error("head_bucket", service_error_code="404", http_status_code=404)
        stub.add_response(
            "create_bucket",
            {},
            {"Bucket": BUCKET, "CreateBucketConfiguration": {"LocationConstraint": "sa-east-1"}},
        )
        assert s3.garantir_bucket(cliente, settings, BUCKET) == "criado"


def test_garantir_bucket_propaga_erro_de_permissao():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error("head_bucket", service_error_code="403", http_status_code=403)
        with pytest.raises(ClientError):
            s3.garantir_bucket(cliente, LOCAL, BUCKET)


DESTINO = s3.Destino(bucket=BUCKET, prefixo="maria_comex")
# A sonda de "lake no ar" lista no máximo 1 objeto dentro do prefixo, nunca a conta inteira.
SONDA = {"Bucket": BUCKET, "Prefix": "maria_comex/", "MaxKeys": 1}


def _aguardar(settings, cliente):
    s3.aguardar_lake(settings, timeout=5, intervalo=0, cliente=cliente, destino=DESTINO)


def test_aguardar_lake_repete_enquanto_o_servico_inicializa():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error(
            "list_objects_v2",
            service_error_code="XMinioServerNotInitialized",
            http_status_code=503,
            expected_params=SONDA,
        )
        stub.add_response("list_objects_v2", {"KeyCount": 0}, SONDA)
        _aguardar(LOCAL, cliente)
        stub.assert_no_pending_responses()


def test_aguardar_lake_aceita_acesso_negado_como_servico_no_ar():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error(
            "list_objects_v2",
            service_error_code="AccessDenied",
            http_status_code=403,
            expected_params=SONDA,
        )
        _aguardar(LOCAL, cliente)


def test_aguardar_lake_aceita_bucket_ainda_inexistente_no_minio():
    # 00_preparar_lake.py espera o MinIO antes de criar o bucket.
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error(
            "list_objects_v2",
            service_error_code="NoSuchBucket",
            http_status_code=404,
            expected_params=SONDA,
        )
        _aguardar(LOCAL, cliente)


def test_aguardar_lake_desiste_na_hora_com_credencial_invalida():
    cliente = s3.get_client(LOCAL)
    with Stubber(cliente) as stub:
        stub.add_client_error(
            "list_objects_v2",
            service_error_code="InvalidAccessKeyId",
            http_status_code=403,
            expected_params=SONDA,
        )
        with pytest.raises(ClientError, match="InvalidAccessKeyId"):
            _aguardar(LOCAL, cliente)


def test_aguardar_lake_na_aws_so_consulta_dentro_do_prefixo():
    # Com o Stubber, qualquer outra chamada (ex.: list_buckets, que listaria a conta inteira
    # da Natter) ou outros parâmetros fazem o teste falhar.
    cliente = s3.get_client(NATTER)
    with Stubber(cliente) as stub:
        stub.add_response("list_objects_v2", {"KeyCount": 0}, SONDA)
        _aguardar(NATTER, cliente)
        stub.assert_no_pending_responses()


def test_modulo_s3_nao_lista_buckets():
    assert ".list_buckets(" not in inspect.getsource(s3)


def test_aguardar_lake_estoura_o_prazo_sem_servico():
    settings = replace(LOCAL, endpoint_url=f"http://127.0.0.1:{_porta_fechada()}")
    with pytest.raises(s3.LakeIndisponivel, match="docker compose up -d lake"):
        s3.aguardar_lake(settings, timeout=0.5, intervalo=0.1, destino=DESTINO)


# --- Ingestão (Fase 3): trava de prefixo, envio idempotente, listagem e comparação ---

CSV = b'"CO_ANO";"CO_MES"\n"2010";"01"\n'
SHA_CSV = hashlib.sha256(CSV).hexdigest()
REL = "exportacoes/ano=2010/EXP_2010_MUN.csv"
METADADOS = {"source_url": "https://exemplo/EXP_2010_MUN.csv", "downloaded_at": "2026-12-03"}


TAMANHO_CSV = len(CSV)


def _enviar(lake, caminho, sha=SHA_CSV, tamanho=TAMANHO_CSV):
    return s3.enviar_arquivo(
        lake, DESTINO, caminho, REL,
        sha256=sha, tamanho=tamanho, metadados=METADADOS, content_type="text/csv",
    )  # fmt: skip


@pytest.fixture
def csv_local(tmp_path):
    caminho = tmp_path / "EXP_2010_MUN.csv"
    caminho.write_bytes(CSV)
    return caminho


def test_key_monta_chave_dentro_do_prefixo():
    assert s3._key(REL, "maria_comex") == f"maria_comex/{REL}"


@pytest.mark.parametrize(
    "relativa",
    ["", "/exportacoes/x.csv", "../outro_comex/x.csv", "a/../../x", "a//b", "a/./b", r"a\b", "a/"],
)
def test_key_recusa_chave_que_escaparia_do_prefixo(relativa):
    with pytest.raises(s3.OperacaoProibida):
        s3._key(relativa, "maria_comex")


@pytest.mark.parametrize("prefixo", ["", "a/b"])
def test_key_recusa_prefixo_invalido(prefixo):
    with pytest.raises(s3.OperacaoProibida):
        s3._key(REL, prefixo)


def test_primeiro_envio_grava_bytes_e_metadados(lake_falso, csv_local):
    lake = lake_falso()
    assert _enviar(lake, csv_local) == "enviado"
    objeto = lake.objetos[f"maria_comex/{REL}"]
    assert objeto["corpo"] == CSV  # byte a byte
    assert objeto["metadata"] == {**METADADOS, "sha256": SHA_CSV}
    assert objeto["content_type"] == "text/csv"


def test_segundo_envio_e_pulado_sem_upload(lake_falso, csv_local):
    lake = lake_falso()
    _enviar(lake, csv_local)
    csv_local.unlink()  # pular não pode depender nem de ler o arquivo local
    assert _enviar(lake, csv_local) == "pulado"
    assert lake.uploads == [f"maria_comex/{REL}"]


def test_sha256_remoto_diferente_e_atualizado(lake_falso, csv_local):
    lake = lake_falso()
    lake.colocar(f"maria_comex/{REL}", CSV, sha256="versao-anterior")
    assert _enviar(lake, csv_local) == "atualizado"
    assert lake.objetos[f"maria_comex/{REL}"]["metadata"]["sha256"] == SHA_CSV


def test_objeto_sem_metadado_ou_com_tamanho_diferente_e_reenviado(lake_falso, csv_local):
    lake = lake_falso()
    lake.colocar(f"maria_comex/{REL}", CSV)  # sem sha256
    assert _enviar(lake, csv_local) == "atualizado"
    lake.colocar(f"maria_comex/{REL}", CSV[:-1], sha256=SHA_CSV)  # truncado
    assert _enviar(lake, csv_local) == "atualizado"


def test_arquivo_local_divergente_nao_vai_para_o_lake(lake_falso, csv_local):
    lake = lake_falso()
    csv_local.write_bytes(CSV.replace(b"2010", b"2011"))  # mesmo tamanho, outro conteúdo
    with pytest.raises(s3.ArquivoLocalDivergente, match="--force"):
        _enviar(lake, csv_local)
    with pytest.raises(s3.ArquivoLocalDivergente, match="não existe"):
        _enviar(lake, csv_local.with_name("sumiu.csv"))
    assert lake.uploads == []


def test_listar_pagina_e_fica_dentro_do_prefixo(lake_falso):
    lake = lake_falso(tamanho_pagina=2)
    for ano in (2010, 2011, 2012):
        lake.colocar(f"maria_comex/exportacoes/ano={ano}/EXP_{ano}_MUN.csv", b"x" * ano)
    lake.colocar("maria_comex_outro/exportacoes/x.csv", b"y")  # prefixo parecido, de outra pessoa
    lake.colocar("joao_comex/exportacoes/x.csv", b"z")
    assert s3.listar(lake, DESTINO) == [
        ("exportacoes/ano=2010/EXP_2010_MUN.csv", 2010),
        ("exportacoes/ano=2011/EXP_2011_MUN.csv", 2011),
        ("exportacoes/ano=2012/EXP_2012_MUN.csv", 2012),
    ]
    assert s3.listar(lake, DESTINO, "exportacoes/ano=2011/") == [
        ("exportacoes/ano=2011/EXP_2011_MUN.csv", 2011)
    ]
    assert s3.listar(lake, DESTINO, "importacoes/") == []


def test_inventario_traz_sha256_ou_none(lake_falso):
    lake = lake_falso()
    lake.colocar("maria_comex/a.csv", b"abc", sha256="sha-a")
    lake.colocar("maria_comex/b.csv", b"de")
    assert s3.inventario(lake, DESTINO) == {
        "a.csv": s3.ObjetoRemoto(3, "sha-a"),
        "b.csv": s3.ObjetoRemoto(2, None),
    }


def test_comparar_inventarios():
    o = s3.ObjetoRemoto
    a = {"igual": o(1, "s1"), "so_a": o(1, "s"), "tam": o(1, "s3"), "sem_sha": o(1, None)}
    b = {"igual": o(1, "s1"), "so_b": o(1, "s"), "tam": o(2, "s3"), "sem_sha": o(1, None)}
    comparacao = s3.comparar_inventarios(a, b)
    assert comparacao.iguais == ["igual"]
    assert comparacao.so_em_a == ["so_a"]
    assert comparacao.so_em_b == ["so_b"]
    assert comparacao.divergentes == ["sem_sha", "tam"]
    assert not comparacao.identicos
    assert s3.comparar_inventarios({"x": o(1, "s")}, {"x": o(1, "s")}).identicos


def test_modulo_nao_tem_operacao_de_exclusao():
    # O bruto é imutável e o roteiro proíbe delete: nenhuma chamada delete_* no módulo.
    assert not re.search(r"\.delete_\w+\(", inspect.getsource(s3))
