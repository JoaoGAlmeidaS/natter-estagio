"""Sessão HTTP para o servidor do MDIC, com verificação TLS ligada.

O servidor ``balanca.mdic.gov.br`` envia só o certificado folha (``*.mdic.gov.br``),
sem o intermediário "AC SERPRO AR46 OV TLS CA 2025". Navegadores e o Windows buscam
o intermediário sozinhos, mas o OpenSSL usado pelo Python não, e a verificação falha
com ``CERTIFICATE_VERIFY_FAILED``.

Em vez de desligar a verificação, a sessão confia no bundle do certifi **mais** esse
intermediário (``src/comex/certs/``), obtido da GlobalSign
(http://secure.globalsign.com/cacert/acserproar46ovtlsca2025.crt) e conferido pelo
SHA-256 abaixo. A âncora de confiança continua sendo a raiz do certifi (GlobalSign
Root R46). ``insecure=True`` existe só como último recurso explícito (``--insecure``).
"""

import logging
import ssl
from importlib.resources import files

import certifi
import requests
import urllib3
from requests.adapters import HTTPAdapter

log = logging.getLogger(__name__)

USER_AGENT = "natter-comex/0.1 (pipeline Comex Stat; python-requests)"
CERT_INTERMEDIARIO = "ac_serpro_ar46_ov_tls_ca_2025.pem"
# SHA-256 do certificado em DER, como publicado pela GlobalSign.
SHA256_INTERMEDIARIO = "f27095d0b40df765599404011cf8b167da06260e81dda727f163ef08221071e4"


def pem_intermediario() -> str:
    return files("comex").joinpath("certs", CERT_INTERMEDIARIO).read_text(encoding="ascii")


def contexto_tls() -> ssl.SSLContext:
    """Contexto com verificação completa: certifi + intermediário do MDIC."""
    contexto = ssl.create_default_context(cafile=certifi.where())
    contexto.load_verify_locations(cadata=pem_intermediario())
    return contexto


class _AdaptadorTLS(HTTPAdapter):
    def __init__(self, contexto: ssl.SSLContext, **kwargs) -> None:
        self._contexto = contexto
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._contexto
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **kwargs):
        kwargs["ssl_context"] = self._contexto
        return super().proxy_manager_for(proxy, **kwargs)


def criar_sessao(insecure: bool = False) -> requests.Session:
    sessao = requests.Session()
    sessao.headers["User-Agent"] = USER_AGENT
    # Sem compressão no transporte: o arquivo gravado é byte a byte o publicado e o
    # Content-Length pode ser conferido contra o que foi recebido.
    sessao.headers["Accept-Encoding"] = "identity"
    if insecure:
        log.warning(
            "--insecure: verificação TLS DESLIGADA. Use só se o certificado do MDIC mudar "
            "e o intermediário em src/comex/certs/ ainda não tiver sido atualizado."
        )
        sessao.verify = False
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
    else:
        sessao.mount("https://", _AdaptadorTLS(contexto_tls()))
    return sessao
