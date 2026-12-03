"""Mini-lake em disco com o layout do lake real, para os testes da transformação, da carga e
das checagens de qualidade (``conectar(lake=False)`` e ``base`` = diretório local)."""

from comex import fontes

COLUNAS_NCM = fontes.COLUNAS_TABELAS["NCM_SH.csv"]

# SH6, nome do SH6, SH4, nome do SH4, SH2, seção
NCM_BASE = [
    ("120110", "Soja para semeadura", "1201", "Soja, mesmo triturada", "12", "II"),
    ("120190", "Soja, exceto para semeadura", "1201", "Soja, mesmo triturada", "12", "II"),
    ("150710", "Óleo de soja em bruto", "1507", "Óleo de soja", "15", "III"),
    ("230400", "Tortas de soja", "2304", "Tortas de soja", "23", "IV"),
    ("100590", "Milho, exceto para semeadura", "1005", "Milho", "10", "II"),
    ("520100", "Algodão não cardado", "5201", "Algodão, não cardado nem penteado", "52", "XI"),
    ("520210", "Desperdícios de fios", "5202", "Desperdícios de algodão", "52", "XI"),
    ("520300", "Algodão cardado", "5203", "Algodão cardado ou penteado", "52", "XI"),
    ("020110", "Carcaças de bovino", "0201", "Carnes de bovino, frescas", "02", "I"),
]
# Linha real do NCM_SH.csv com aspas soltas na descrição do SH6 (quebra o modo estrito).
NCM_MALFORMADA = (
    '"441012";"Painéis denominados "oriented strand board" (OSB)";"Tableros OSB";"OSB";'
    '"4410";"Painéis de partículas";"Tableros";"Particle board";"44";"Madeira";"Madera";'
    '"Wood";"IX";"Madeira e obras de madeira";"Madera";"Wood"'
)
UF_MUN = [
    ("5107925", "SORRISO", "Sorriso", "MT"),
    ("3550308", "SAO PAULO", "São Paulo", "SP"),
    ("9999999", "NAO DECLARADO", "Município Não Declarado", "ND"),
    ("9300000", "EXTERIOR", "Exterior", "EX"),
]
PAIS = [
    ("000", "898", "ZZZ", "Não Definido", "Not defined", "No definido"),
    ("160", "156", "CHN", "China", "China", "China"),
    ("249", "840", "USA", "Estados Unidos", "United States", "Estados Unidos"),
]
# CO_ANO, CO_MES, SH4, CO_PAIS, SG_UF_MUN, CO_MUN, KG_LIQUIDO, VL_FOB
EXP_2023 = [
    ("2023", "01", "1201", "160", "MT", "5107925", "1000", "500"),
    ("2023", "01", "1201", "160", "MT", "5107925", "10", "5"),  # mesma chave: soma
    ("2023", "02", "0201", "160", "SP", "3550308", "99", "99"),  # SH4 não escolhido
    ("2023", "03", "1005", "249", "ND", "9999999", "300", "120"),
    ("2023", "04", "5201", "999", "MT", "5107925", "70", "40"),  # país órfão
    ("2023", "04", "2304", "160", "MT", "1234567", "20", "8"),  # município órfão
]
IMP_2023 = [("2023", "05", "1507", "249", "SP", "3550308", "50", "30")]
# Painel (test_consultas e test_app): dois anos e um país de código especial (ISO "ZZZ").
EXP_PAINEL = [
    ("2022", "07", "1201", "160", "MT", "5107925", "2000", "900"),
    *EXP_2023,
    ("2023", "06", "1201", "000", "MT", "5107925", "10", "3"),
]
IMP_PAINEL = [("2022", "08", "1507", "249", "SP", "3550308", "40", "25"), *IMP_2023]


def csv(caminho, cabecalho, linhas, *, encoding="utf-8", extra=()):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    texto = [";".join(f'"{v}"' for v in linha) for linha in [cabecalho, *linhas]]
    caminho.write_bytes(("\r\n".join([*texto, *extra]) + "\r\n").encode(encoding))


def _linha_ncm(sh6, nome6, sh4, nome4, sh2, secao):
    capitulo = (sh2, f"Cap {sh2}", f"Cap {sh2}", f"Ch {sh2}")
    return (sh6, nome6, nome6, nome6, sh4, nome4, nome4, nome4, *capitulo,
            secao, f"Seção {secao}", "-", "-")  # fmt: skip


def escrever_conferencia(raiz, fluxo, totais):
    """``conferencia/<SIGLA>_TOTAIS_CONFERENCIA_MUN.csv`` com ``{ano: (linhas, kg, fob)}``."""
    sigla = fontes.FLUXOS[fluxo]
    linhas = [
        (f"{sigla}_{ano}_MUN.csv", str(ano), str(kg), str(fob), str(n))
        for ano, (n, kg, fob) in sorted(totais.items())
    ]
    nome = f"{sigla}_TOTAIS_CONFERENCIA_MUN.csv"
    csv(raiz / fontes.chave_lake("conferencia", nome), fontes.COLUNAS_CONFERENCIA, linhas)


def montar_lake(
    raiz, *, exp=None, imp=None, ncm=None, pais=None, anos_exp=(2023,), anos_imp=(2023,)
):
    """Mini-lake com o layout real: <fluxo>/ano=AAAA/<SIGLA>_AAAA_MUN.csv, dados_mestres/ e
    conferencia/ (totais de cada ano calculados das linhas, como os oficiais)."""
    mestres = raiz / "dados_mestres"
    linhas_ncm = [_linha_ncm(*n) for n in (ncm if ncm is not None else NCM_BASE)]
    csv(mestres / "NCM_SH.csv", COLUNAS_NCM, linhas_ncm, encoding="latin-1",
        extra=[NCM_MALFORMADA])  # fmt: skip
    csv(mestres / "UF_MUN.csv", fontes.COLUNAS_TABELAS["UF_MUN.csv"], UF_MUN, encoding="latin-1")
    csv(mestres / "PAIS.csv", fontes.COLUNAS_TABELAS["PAIS.csv"], PAIS if pais is None else pais,
        encoding="latin-1")  # fmt: skip
    for fluxo, linhas, anos in (
        ("exportacoes", EXP_2023 if exp is None else exp, anos_exp),
        ("importacoes", IMP_2023 if imp is None else imp, anos_imp),
    ):
        totais = {}
        for ano in anos:
            do_ano = (
                [linha for linha in linhas if linha[0] == str(ano)] if len(anos) > 1 else linhas
            )
            arquivo = fontes.arquivo_mun(fluxo, ano)
            csv(raiz / arquivo.chave_lake, fontes.COLUNAS_MUN, do_ano)
            totais[ano] = (
                len(do_ano),
                sum(int(linha[6]) for linha in do_ano),
                sum(int(linha[7]) for linha in do_ano),
            )
        escrever_conferencia(raiz, fluxo, totais)
    return raiz.as_posix()
