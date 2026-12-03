import hashlib
import ssl

from comex.rede import SHA256_INTERMEDIARIO, contexto_tls, criar_sessao, pem_intermediario


def test_intermediario_empacotado_confere_com_sha256():
    der = ssl.PEM_cert_to_DER_cert(pem_intermediario())
    assert hashlib.sha256(der).hexdigest() == SHA256_INTERMEDIARIO


def test_contexto_mantem_verificacao_e_inclui_intermediario():
    contexto = contexto_tls()
    assert contexto.verify_mode == ssl.CERT_REQUIRED
    assert contexto.check_hostname
    assert any(
        "AC SERPRO AR46 OV TLS CA 2025" in str(c["subject"]) for c in contexto.get_ca_certs()
    )


def test_sessao_padrao_verifica_tls_e_pede_bytes_originais():
    sessao = criar_sessao()
    assert sessao.verify is True
    assert sessao.headers["Accept-Encoding"] == "identity"


def test_insecure_desliga_verificacao_com_aviso(caplog):
    sessao = criar_sessao(insecure=True)
    assert sessao.verify is False
    assert "DESLIGADA" in caplog.text
