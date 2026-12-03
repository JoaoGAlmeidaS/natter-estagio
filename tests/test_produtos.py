"""Evidência automatizada da seleção dos SH4 (Fase 4).

Os testes marcados com ``ncm`` leem o NCM_SH.csv real de data/raw/ e são pulados se ele
ainda não foi baixado (``python pipeline/01_extrair.py --so-mestres``).
"""

import pytest

from comex import config, produtos
from comex.produtos import (
    PADROES_BUSCA,
    PRODUTOS,
    PRODUTOS_SH4,
    SH4_EXCLUIDOS,
    candidatos,
    ler_ncm_sh,
    motivo_exclusao,
    normalizar,
)

CAMINHO_NCM = config.RAW_DIR / "dados_mestres" / "NCM_SH.csv"
ncm = pytest.mark.skipif(
    not CAMINHO_NCM.is_file(),
    reason="NCM_SH.csv ausente: rode python pipeline/01_extrair.py --so-mestres",
)


@pytest.fixture(scope="module")
def tabela():
    return ler_ncm_sh(CAMINHO_NCM)


# --- Exigidos pelo roteiro ---


@ncm
@pytest.mark.parametrize("sh4", sorted(PRODUTOS_SH4))
def test_sh4_escolhido_existe(tabela, sh4):
    assert sh4 in set(tabela["CO_SH4"])


@ncm
@pytest.mark.parametrize("sh4", sorted(PRODUTOS_SH4))
def test_nome_do_sh4_contem_a_palavra_chave(tabela, sh4):
    nome = tabela.loc[tabela["CO_SH4"] == sh4, "NO_SH4_POR"].iloc[0]
    assert PRODUTOS_SH4[sh4]["palavra_chave"] in normalizar(nome)


# --- Reforços: pureza e cobertura da decisão ---


@ncm
@pytest.mark.parametrize("sh4", sorted(PRODUTOS_SH4))
def test_sh4_escolhido_e_puro(tabela, sh4):
    """Todo SH6 do SH4 é do produto: incluir o SH4 não arrasta outra mercadoria."""
    padrao = PADROES_BUSCA[PRODUTOS_SH4[sh4]["produto"]]
    filhos = tabela.loc[tabela["CO_SH4"] == sh4, ["CO_SH6", "NO_SH6_POR"]]
    intrusos = [
        s for s, nome in filhos.itertuples(index=False) if not padrao.search(normalizar(nome))
    ]
    assert not intrusos, f"SH6 de outro produto em {sh4}: {intrusos}"


@ncm
def test_todo_candidato_tem_decisao(tabela):
    """Nenhum SH4 que cita soja, milho ou algodão fica de fora sem justificativa."""
    sem_decisao = [
        sh4 for sh4 in candidatos(tabela) if sh4 not in PRODUTOS_SH4 and not motivo_exclusao(sh4)
    ]
    assert not sem_decisao


@ncm
def test_excluidos_sao_candidatos_reais(tabela):
    achados = candidatos(tabela)
    assert set(SH4_EXCLUIDOS) <= set(achados)
    assert set(PRODUTOS_SH4) <= set(achados)


@ncm
def test_relatorio_sem_pendencias(tabela):
    texto = produtos.relatorio(tabela)
    assert "SEM DECISÃO" not in texto
    for sh4 in PRODUTOS_SH4:
        assert f"| {sh4} |" in texto


# --- Sem dados: regras e consistência da configuração ---


def test_normalizar():
    assert normalizar("Óleo de ALGODÃO") == "oleo de algodao"


def test_busca_respeita_limite_de_palavra():
    assert not PADROES_BUSCA["milho"].search(normalizar("Gengibre, tomilho, louro"))
    assert PADROES_BUSCA["milho"].search(normalizar("Farinha de milho"))
    assert not PADROES_BUSCA["soja"].search("sojaxyz")
    assert PADROES_BUSCA["algodão"].search(normalizar("Tecidos de algodão"))


def test_configuracao_consistente():
    assert not set(PRODUTOS_SH4) & set(SH4_EXCLUIDOS)
    assert set(PADROES_BUSCA) == set(PRODUTOS)
    for sh4, info in PRODUTOS_SH4.items():
        assert len(sh4) == 4 and sh4.isdigit()
        assert info["produto"] in PRODUTOS
        assert info["categoria"]
        assert info["palavra_chave"] == normalizar(info["palavra_chave"])
    assert {i["produto"] for i in PRODUTOS_SH4.values()} == set(PRODUTOS)


def test_regra_dos_texteis():
    assert motivo_exclusao("1201") is None  # incluído
    assert "algodão" in motivo_exclusao("5208")  # tecido de algodão: fora do escopo
    assert "componentes" in motivo_exclusao("6109")  # vestuário: algodão é só um componente
    assert motivo_exclusao("5201") is None
