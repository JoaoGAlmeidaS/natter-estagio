"""Testes de src/comex/config.py: independem do .env real (o ambiente é montado aqui)."""

import pytest
from sqlalchemy.engine import make_url

from comex import config
from comex.config import ConfigError

AMBIENTE_VALIDO = {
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
    "S3_PREFIX": "maria_comex",
    "ANO_INICIAL": "2010",
    "ANO_FINAL": "",
    "PG_HOST": "localhost",
    "PG_PORT": "5433",
    "PG_DB": "comex",
    "PG_USER": "comex",
    "PG_PASSWORD": "s3nh@:/forte",
}


def _limpar_cache() -> None:
    for grupo in (config.s3_settings, config.s3, config.anos, config.pg):
        grupo.cache_clear()


@pytest.fixture(autouse=True)
def ambiente(monkeypatch):
    for nome, valor in AMBIENTE_VALIDO.items():
        monkeypatch.setenv(nome, valor)
    _limpar_cache()
    yield monkeypatch
    _limpar_cache()


def test_ambiente_valido_expoe_constantes():
    config.validar()
    assert config.S3_BUCKET == "natter-estagio"
    assert config.S3_PREFIX == "maria_comex"
    assert config.LAKE_TARGET == "local"
    assert config.AWS_REGION == "us-east-1"
    assert config.ANO_INICIAL == 2010
    assert config.ANO_FINAL is None


def test_import_direto_da_constante():
    from comex.config import S3_PREFIX

    assert S3_PREFIX == "maria_comex"


@pytest.mark.parametrize(
    "prefixo",
    ["dados/maria_comex", "maria_comex/", "maria", "ma ria_comex", "_comex", "seunome_comex"],
)
def test_prefixo_invalido(ambiente, prefixo):
    ambiente.setenv("S3_PREFIX", prefixo)
    with pytest.raises(ConfigError, match="S3_PREFIX"):
        config.s3()


def test_ano_final_preenchido(ambiente):
    ambiente.setenv("ANO_FINAL", "2015")
    assert config.ANO_FINAL == 2015


def test_ano_final_menor_que_inicial(ambiente):
    ambiente.setenv("ANO_FINAL", "2009")
    with pytest.raises(ConfigError, match="ANO_FINAL=2009"):
        config.anos()


def test_ano_final_no_futuro(ambiente):
    ambiente.setenv("ANO_FINAL", "2999")
    with pytest.raises(ConfigError, match="futuro"):
        config.anos()


def test_ano_nao_numerico(ambiente):
    ambiente.setenv("ANO_INICIAL", "dois mil e dez")
    with pytest.raises(ConfigError, match="ANO_INICIAL=.*não é um número inteiro"):
        config.anos()


def test_pg_url_escapa_e_mascara_senha():
    url = config.PG_URL
    assert url.drivername == "postgresql+psycopg2"
    assert url.port == 5433
    assert url.database == "comex"
    assert "s3nh" not in str(url)
    assert "***" in str(url)
    # Ida e volta pela string: a senha com @ : / sobrevive ao escape.
    assert make_url(url.render_as_string(hide_password=False)).password == "s3nh@:/forte"


@pytest.mark.parametrize("porta", ["abc", "0", "70000"])
def test_porta_invalida(ambiente, porta):
    ambiente.setenv("PG_PORT", porta)
    with pytest.raises(ConfigError, match="PG_PORT"):
        config.pg()


def test_erros_sao_reunidos_numa_mensagem(ambiente):
    ambiente.setenv("LAKE_TARGET", "natter")
    ambiente.delenv("S3_BUCKET")
    ambiente.setenv("AWS_ACCESS_KEY_ID", "coloque_aqui")
    ambiente.delenv("PG_PASSWORD")
    with pytest.raises(ConfigError) as exc:
        config.validar()
    assert len(exc.value.erros) == 3
    mensagem = str(exc.value)
    for nome in ("S3_BUCKET", "AWS_ACCESS_KEY_ID", "PG_PASSWORD"):
        assert nome in mensagem


def test_postgres_nao_exige_credenciais_aws(ambiente):
    ambiente.setenv("LAKE_TARGET", "natter")
    ambiente.delenv("AWS_ACCESS_KEY_ID")
    ambiente.delenv("AWS_SECRET_ACCESS_KEY")
    assert config.PG_URL.host == "localhost"
    config.validar("pg", "anos")
    with pytest.raises(ConfigError, match="AWS_ACCESS_KEY_ID"):
        config.validar("s3")


def test_mensagem_nao_vaza_segredo(ambiente):
    ambiente.setenv("PG_PORT", "abc")
    ambiente.setenv("LOCAL_S3_ENDPOINT", "ftp://lake")
    with pytest.raises(ConfigError) as exc:
        config.validar()
    for segredo in ("segredo_de_teste", "s3nh@", "senha_local_teste", "usuario_local_teste"):
        assert segredo not in str(exc.value)


# --- Alvo do lake (LAKE_TARGET) ---


def test_alvo_local_usa_variaveis_local_s3(ambiente):
    ambiente.delenv("AWS_ACCESS_KEY_ID")
    ambiente.delenv("AWS_SECRET_ACCESS_KEY")
    s = config.s3_settings()
    assert s.is_local
    assert s.endpoint_url == "http://localhost:9000"
    assert (s.access_key, s.secret_key) == ("usuario_local_teste", "senha_local_teste")
    assert s.session_token is None
    config.validar("s3")  # o lake local não depende da credencial da Natter


def test_alvo_natter_usa_variaveis_aws_e_endpoint_padrao(ambiente):
    ambiente.setenv("LAKE_TARGET", "natter")
    ambiente.setenv("AWS_SESSION_TOKEN", "token_de_teste")
    s = config.s3_settings()
    assert not s.is_local
    assert s.endpoint_url is None
    assert (s.access_key, s.secret_key, s.session_token) == (
        "chave_de_teste",
        "segredo_de_teste",
        "token_de_teste",
    )
    assert config.LAKE_TARGET == "natter"


def test_natter_explicito_independe_do_lake_target():
    assert config.LAKE_TARGET == "local"
    assert config.s3_settings("natter").access_key == "chave_de_teste"


@pytest.mark.parametrize("valor", ["", "s3", "LOCAL "])
def test_lake_target_ausente_ou_invalido(ambiente, valor):
    ambiente.setenv("LAKE_TARGET", valor)
    if valor.strip().lower() == "local":
        assert config.s3_settings().is_local  # maiúsculas e espaços são tolerados
        return
    with pytest.raises(ConfigError, match="LAKE_TARGET"):
        config.validar("s3")


def test_alvo_desconhecido_no_codigo():
    with pytest.raises(ValueError, match="alvo desconhecido"):
        config.s3_settings("minio")


@pytest.mark.parametrize(
    "endpoint",
    [
        "localhost:9000",
        "ftp://localhost:9000",
        "http://",
        "http://localhost:porta",
        "http://localhost:9000/bucket",
    ],
)
def test_endpoint_local_invalido(ambiente, endpoint):
    ambiente.setenv("LOCAL_S3_ENDPOINT", endpoint)
    with pytest.raises(ConfigError, match="LOCAL_S3_ENDPOINT"):
        config.s3_settings()


def test_endpoint_local_nao_pode_ser_a_aws(ambiente):
    ambiente.setenv("LOCAL_S3_ENDPOINT", "https://s3.us-east-1.amazonaws.com")
    with pytest.raises(ConfigError, match="aponta para a AWS"):
        config.s3_settings()


def test_endpoint_local_sem_barra_final(ambiente):
    ambiente.setenv("LOCAL_S3_ENDPOINT", "http://127.0.0.1:9000/")
    assert config.s3_settings().endpoint_url == "http://127.0.0.1:9000"


def test_senha_local_curta_demais_para_o_minio(ambiente):
    ambiente.setenv("LOCAL_S3_SECRET_KEY", "curta")
    with pytest.raises(ConfigError, match="pelo menos 8"):
        config.s3_settings()


def test_chave_temporaria_exige_session_token(ambiente):
    ambiente.setenv("LAKE_TARGET", "natter")
    ambiente.setenv("AWS_ACCESS_KEY_ID", "ASIATESTE")
    with pytest.raises(ConfigError, match="AWS_SESSION_TOKEN"):
        config.s3_settings()
    config.s3_settings.cache_clear()
    ambiente.setenv("AWS_SESSION_TOKEN", "token_de_teste")
    assert config.s3_settings().session_token == "token_de_teste"


@pytest.mark.parametrize("alvo", ["local", "natter"])
def test_repr_nao_mostra_segredos(ambiente, alvo):
    ambiente.setenv("AWS_SESSION_TOKEN", "token_de_teste")
    texto = repr(config.s3_settings(alvo)) + str(config.s3_settings(alvo))
    for segredo in (
        "chave_de_teste",
        "segredo_de_teste",
        "token_de_teste",
        "usuario_local_teste",
        "senha_local_teste",
    ):
        assert segredo not in texto
    assert "****" in texto


def test_resumo_do_config_nao_mostra_segredos(capsys):
    assert config.main() == 0
    saida = capsys.readouterr().out
    assert "alvo=local" in saida
    assert "endpoint=http://localhost:9000" in saida
    for segredo in ("usuario_local_teste", "senha_local_teste", "chave_de_teste", "s3nh@"):
        assert segredo not in saida


def test_grupo_desconhecido():
    with pytest.raises(ValueError, match="desconhecido"):
        config.validar("redshift")


def test_atributo_inexistente():
    with pytest.raises(AttributeError):
        config.NAO_EXISTE  # noqa: B018
