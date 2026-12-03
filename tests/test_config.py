"""Testes de src/comex/config.py: independem do .env real (o ambiente é montado aqui)."""

import pytest
from sqlalchemy.engine import make_url

from comex import config
from comex.config import ConfigError

AMBIENTE_VALIDO = {
    "AWS_ACCESS_KEY_ID": "chave_de_teste",
    "AWS_SECRET_ACCESS_KEY": "segredo_de_teste",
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
    for grupo in (config.s3, config.anos, config.pg):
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
    ambiente.delenv("AWS_ACCESS_KEY_ID")
    ambiente.delenv("AWS_SECRET_ACCESS_KEY")
    assert config.PG_URL.host == "localhost"
    config.validar("pg", "anos")
    with pytest.raises(ConfigError, match="AWS_ACCESS_KEY_ID"):
        config.validar("s3")


def test_mensagem_nao_vaza_segredo(ambiente):
    ambiente.setenv("PG_PORT", "abc")
    with pytest.raises(ConfigError) as exc:
        config.validar()
    assert "segredo_de_teste" not in str(exc.value)
    assert "s3nh@" not in str(exc.value)


def test_grupo_desconhecido():
    with pytest.raises(ValueError, match="desconhecido"):
        config.validar("redshift")


def test_atributo_inexistente():
    with pytest.raises(AttributeError):
        config.NAO_EXISTE  # noqa: B018
