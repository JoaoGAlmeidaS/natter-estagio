"""Seleção dos códigos SH4 de soja, milho e algodão (Fase 4).

A base municipal do Comex Stat só tem SH4, então um SH4 só entra se **todos** os seus SH6
forem do produto (SH4 "puro") e se ele estiver no escopo: produto agrícola e complexo soja
(grão, farelo e óleo). SH4 "misto" (o produto divide o código com outros) fica de fora para
não superestimar valores, já que não há como separar a parte do produto sem inventar NCM.

Evidência reproduzível (lê data/raw/dados_mestres/NCM_SH.csv)::

    python -m comex.produtos

Justificativa completa: docs/decisoes.md, seção "Seleção dos produtos (SH4)".
"""

import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd

from comex import config, fontes

PRODUTOS_SH4 = {
    "1201": {"produto": "soja", "categoria": "grão", "palavra_chave": "soja"},
    "1507": {"produto": "soja", "categoria": "óleo", "palavra_chave": "soja"},
    "2304": {"produto": "soja", "categoria": "farelo", "palavra_chave": "soja"},
    "1005": {"produto": "milho", "categoria": "grão", "palavra_chave": "milho"},
    "5201": {"produto": "algodão", "categoria": "pluma", "palavra_chave": "algod"},
    "5202": {"produto": "algodão", "categoria": "desperdícios", "palavra_chave": "algod"},
    "5203": {"produto": "algodão", "categoria": "cardado/penteado", "palavra_chave": "algod"},
}
PRODUTOS = ("soja", "milho", "algodão")

# Busca dos candidatos nos nomes (sem acento, minúsculas). O limite de palavra evita falsos
# positivos: "milho" sem \b casa com "tomilho" (SH4 0910, especiarias).
PADROES_BUSCA = {
    "soja": re.compile(r"\bsoja\b"),
    "milho": re.compile(r"\bmilho\b"),
    "algodão": re.compile(r"\balgod"),
}

# Candidatos encontrados pela busca e excluídos por serem mistos (fora os têxteis, que
# seguem a regra de capítulo em ``motivo_exclusao``).
SH4_EXCLUIDOS = {
    "1208": "misto: farinhas de sementes oleaginosas; só o SH6 120810 é de soja",
    "2103": "misto: molhos e condimentos; só o SH6 210310 (molho de soja) é de soja",
    "0710": "misto: hortícolas congelados; só o SH6 071040 (milho doce) é de milho",
    "1102": "misto: farinhas de cereais; só o SH6 110220 é de milho",
    "1103": "misto: grumos, sêmolas e pellets de cereais; só o SH6 110313 é de milho",
    "1104": "misto: grãos de cereais trabalhados; só o SH6 110423 é de milho",
    "1108": "misto: amidos e féculas; só o SH6 110812 (amido de milho) é de milho",
    "1515": "misto: outros óleos vegetais; só os SH6 151521/151529 são de milho",
    "1904": "misto: produtos à base de cereais; flocos de milho (190410) junto com outros",
    "2005": "misto: hortícolas preparados; só o SH6 200580 (milho doce) é de milho",
    "2302": "misto: farelos de cereais e leguminosas; só o SH6 230210 é de milho",
    "2306": "misto: tortas de outras oleaginosas; 230610 (algodão) e 230670 (milho) entre outras",
    "1207": "misto: outras sementes oleaginosas; só 120720/120721/120729 são de algodão",
    "1404": "misto: produtos vegetais n.e.; só o SH6 140420 (línteres) é de algodão",
    "1512": "misto: óleos de girassol, cártamo ou algodão; só 151221/151229 são de algodão",
    "4706": "misto: pastas celulósicas; só o SH6 470610 (pasta de línteres) é de algodão",
}
# Seção XI do SH (matérias têxteis): capítulos 50 a 63.
CAPITULO_FIBRA_ALGODAO = "52"
CAPITULOS_TEXTEIS = {f"{c:02d}" for c in range(50, 64)}


def normalizar(texto: object) -> str:
    """Minúsculas e sem acento: 'Algodão' -> 'algodao'."""
    decomposto = unicodedata.normalize("NFKD", str(texto).lower())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def _padrao(produto: str) -> re.Pattern[str]:
    # Os padrões já estão sem acento; o nome do produto (com acento) é só a chave.
    return PADROES_BUSCA[produto]


def ler_ncm_sh(caminho: Path | None = None) -> pd.DataFrame:
    """Tabela NCM_SH como texto (uma linha por SH6), com os códigos e zeros à esquerda."""
    caminho = caminho or config.RAW_DIR / "dados_mestres" / "NCM_SH.csv"
    if not caminho.is_file():
        raise FileNotFoundError(
            f"{caminho} não existe; rode python pipeline/01_extrair.py --so-mestres"
        )
    return pd.read_csv(caminho, sep=";", encoding=fontes.ENCODING_TABELAS, dtype=str)


def candidatos(df: pd.DataFrame) -> dict[str, set[str]]:
    """SH4 cujo nome (ou o nome de algum SH6 filho) cita soja, milho ou algodão."""
    nomes_sh4 = df["NO_SH4_POR"].map(normalizar)
    nomes_sh6 = df["NO_SH6_POR"].map(normalizar)
    encontrados: dict[str, set[str]] = {}
    for produto in PRODUTOS:
        padrao = _padrao(produto)
        mascara = nomes_sh4.str.contains(padrao) | nomes_sh6.str.contains(padrao)
        for sh4 in df.loc[mascara, "CO_SH4"].unique():
            encontrados.setdefault(sh4, set()).add(produto)
    return dict(sorted(encontrados.items()))


def motivo_exclusao(sh4: str) -> str | None:
    """Por que um SH4 candidato ficou de fora; None se ele está em ``PRODUTOS_SH4``."""
    if sh4 in PRODUTOS_SH4:
        return None
    if sh4 in SH4_EXCLUIDOS:
        return SH4_EXCLUIDOS[sh4]
    if sh4[:2] == CAPITULO_FIBRA_ALGODAO:
        return "fora do escopo: têxtil industrializado de algodão (linhas, fios, tecidos)"
    if sh4[:2] in CAPITULOS_TEXTEIS:
        return "fora do escopo e misto: têxtil/vestuário em que o algodão é um dos componentes"
    return None


def _sh6_do_produto(grupo: pd.DataFrame, produtos: set[str]) -> int:
    nomes = grupo["NO_SH6_POR"].map(normalizar)
    return int(sum(nomes.str.contains(_padrao(p)).sum() for p in produtos))


def _curto(texto: str, limite: int = 70) -> str:
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def relatorio(df: pd.DataFrame) -> str:
    """Tabelas Markdown com a classificação de todos os candidatos e os SH6 de cada um."""
    achados = candidatos(df)
    por_sh4 = dict(tuple(df.groupby("CO_SH4")))
    linhas = ["## Candidatos encontrados", ""]
    for produto in PRODUTOS:
        total = sum(1 for p in achados.values() if produto in p)
        linhas.append(f"- {produto}: {total} SH4 (padrão `{_padrao(produto).pattern}`)")

    textil = {s for s in achados if s[:2] in CAPITULOS_TEXTEIS and s not in PRODUTOS_SH4}
    linhas += [
        "",
        "## Classificação (exceto têxteis)",
        "",
        "| SH4 | Produto | Descrição do SH4 | SH6 do produto / total | Decisão | Motivo |",
        "|---|---|---|---|---|---|",
    ]
    sem_decisao = []
    for sh4, produtos in achados.items():
        if sh4 in textil:
            continue
        grupo = por_sh4[sh4]
        motivo = motivo_exclusao(sh4)
        if sh4 in PRODUTOS_SH4:
            decisao, motivo = "**incluir**", f"puro ({PRODUTOS_SH4[sh4]['categoria']})"
        elif motivo:
            decisao = "excluir"
        else:
            decisao, motivo = "SEM DECISÃO", "-"
            sem_decisao.append(sh4)
        linhas.append(
            f"| {sh4} | {', '.join(sorted(produtos))} | {_curto(grupo['NO_SH4_POR'].iloc[0])} | "
            f"{_sh6_do_produto(grupo, produtos)}/{len(grupo)} | {decisao} | {motivo} |"
        )

    linhas += [
        "",
        f"## Têxteis ({len(textil)} SH4, todos excluídos)",
        "",
        f"- capítulo 52, puros de algodão mas industrializados: "
        f"{', '.join(sorted(s for s in textil if s[:2] == CAPITULO_FIBRA_ALGODAO))}",
        f"- capítulos 54 a 63, algodão como componente: "
        f"{', '.join(sorted(s for s in textil if s[:2] != CAPITULO_FIBRA_ALGODAO))}",
        "",
        "## SH6 de cada SH4 incluído ou misto (exceto têxteis)",
        "",
        "| SH4 | SH6 | Descrição do SH6 | Do produto? |",
        "|---|---|---|---|",
    ]
    for sh4, produtos in achados.items():
        if sh4 in textil:
            continue
        for _, linha in por_sh4[sh4].sort_values("CO_SH6").iterrows():
            nome = normalizar(linha["NO_SH6_POR"])
            do_produto = any(_padrao(p).search(nome) for p in produtos)
            linhas.append(
                f"| {sh4} | {linha['CO_SH6']} | {_curto(linha['NO_SH6_POR'], 90)} | "
                f"{'sim' if do_produto else 'não'} |"
            )
    if sem_decisao:
        linhas += ["", f"**ATENÇÃO: candidatos sem decisão: {', '.join(sem_decisao)}**"]
    return "\n".join(linhas)


def main() -> int:
    try:
        df = ler_ncm_sh()
    except FileNotFoundError as erro:
        print(erro, file=sys.stderr)
        return 1
    texto = relatorio(df)
    print(texto)
    return 1 if "SEM DECISÃO" in texto else 0


if __name__ == "__main__":
    sys.exit(main())
