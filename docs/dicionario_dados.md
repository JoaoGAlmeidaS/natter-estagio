# Dicionário de dados

Tabelas e colunas do PostgreSQL do projeto, definidas em `src/comex/db/models.py`.

- **Como são criadas e preenchidas:** `python -m comex.db` cria tudo. A carga (`pipeline/03_transformar_carregar.py`) preenche, a partir dos CSV brutos lidos do lake pelo DuckDB (`src/comex/transform.py`).
- **Arquivos brutos:** o layout dos CSV, as URLs e o manifesto estão em [fontes.md](fontes.md).
- **As decisões por trás do modelo:** em [decisoes.md](decisoes.md#modelo-relacional-estrela).
- **`tests/test_dicionario.py`** confere que toda tabela e coluna do modelo aparece aqui, e nada além delas.

```
dim_ncm (co_sh4)        ◄──┐
dim_paises (co_pais)    ◄──┼── fato_exportacoes / fato_importacoes
dim_municipios (co_mun) ◄──┘   PK (ano, mes, co_sh4, co_pais, co_mun)
etl_execucoes (log)            vw_comercio = os dois fatos + nomes das dimensões
```

| Tabela | Uma linha por | Linhas (carga 2010–2026) |
|---|---|---|
| `dim_ncm` | SH4 | 1.274 |
| `dim_municipios` | município do Comex Stat | 5.570 |
| `dim_paises` | país do Comex Stat | 281 |
| `fato_exportacoes` | ano, mês, SH4, país e município | 221.524 |
| `fato_importacoes` | ano, mês, SH4, país e município | 10.236 |
| `etl_execucoes` | execução da carga | 1 por carga |
| `vw_comercio` (view) | linha de fato, com fluxo | 231.760 |

**Convenções:**
- **Códigos com zero à esquerda são texto:** `co_sh4` é `CHAR(4)`, e 0201 continua 0201.
- **Valores:** `vl_fob` está em dólares correntes, inteiros como na fonte. `kg_liquido` está em quilogramas.
- **Coluna de origem:** é o nome no CSV do Comex Stat. Os textos passam por `trim`, e os vazios viram `NULL`.

## `dim_ncm`

Uma linha por SH4. São todos os 1.274 SH4 da tabela `NCM_SH.csv`, não só os escolhidos.
- **Da NCM para o SH4:** a tabela da fonte tem uma linha por NCM de 8 dígitos, e a dimensão fica com uma linha por SH4. A carga falha se um SH4 tiver mais de um nome, SH2 ou seção.
- **Por que o nome `dim_ncm`:** foi mantido por exigência do desafio. A base municipal não tem NCM, então o grão é SH4.

| Coluna | Tipo | Chave | Descrição | Origem |
|---|---|---|---|---|
| `co_sh4` | `CHAR(4)` | PK | Código SH4, com zero à esquerda (ex.: `1201`) | `NCM_SH.CO_SH4` |
| `no_sh4_por` | `TEXT` | | Nome do SH4 em português | `NO_SH4_POR` |
| `no_sh4_ing` | `TEXT` | | Nome do SH4 em inglês | `NO_SH4_ING` |
| `co_sh2` | `CHAR(2)` | | Capítulo: os 2 primeiros dígitos do SH4 (CHECK) | `CO_SH2` |
| `no_sh2_por` | `TEXT` | | Nome do capítulo | `NO_SH2_POR` |
| `co_secao` | `VARCHAR(5)` | | Seção, em algarismos romanos (ex.: `II`) | `CO_NCM_SECROM` |
| `no_secao_por` | `TEXT` | | Nome da seção (ex.: "Produtos do reino vegetal") | `NO_SEC_POR` |
| `produto` | `VARCHAR(20)` | | `soja`, `milho`, `algodão` ou `NULL` | `src/comex/produtos.py` |
| `categoria` | `VARCHAR(30)` | | `grão`, `farelo`, `óleo`, `pluma`, `desperdícios`, `cardado/penteado` ou `NULL` | `src/comex/produtos.py` |
| `selecionado` | `BOOLEAN` | | `true` nos 7 SH4 analisados. Um CHECK exige que seja igual a "produto não nulo" | `src/comex/produtos.py` |

## `dim_municipios`

Uma linha por município, no código do Comex Stat, que não é o do IBGE.

| Coluna | Tipo | Chave | Descrição | Origem |
|---|---|---|---|---|
| `co_mun` | `INTEGER` | PK | Código do município, com 7 dígitos (CHECK) | `UF_MUN.CO_MUN_GEO` |
| `no_mun` | `TEXT` | | Nome em maiúsculas, sem acento (ex.: `PARANAGUA`) | `NO_MUN` |
| `no_mun_min` | `TEXT` | | Nome com acentos e caixa normal (ex.: `Paranaguá`), usado no painel | `NO_MUN_MIN` |
| `sg_uf` | `CHAR(2)` | | Sigla da UF, inclusive `ND` e `EX` | `SG_UF` |

**Códigos especiais:**
- **`9999999`:** município não declarado, UF `ND`.
- **`9300000`:** exterior, UF `EX`.
- **Órfão:** um código do fato sem linha na dimensão vira o membro `NÃO IDENTIFICADO (cód. X)`, e o FOB não se perde. Na carga atual, não há nenhum.

## `dim_paises`

Uma linha por país, no código do Comex Stat.

| Coluna | Tipo | Chave | Descrição | Origem |
|---|---|---|---|---|
| `co_pais` | `INTEGER` | PK | Código do país, de 0 a 999 (CHECK) | `PAIS.CO_PAIS` |
| `co_pais_isoa3` | `CHAR(3)` | | Código ISO de 3 letras, usado no mapa | `CO_PAIS_ISOA3` |
| `co_pais_ison3` | `VARCHAR(3)` | | Código ISO numérico | `CO_PAIS_ISON3` |
| `no_pais` | `TEXT` | | Nome em português | `NO_PAIS` |
| `no_pais_ing` | `TEXT` | | Nome em inglês | `NO_PAIS_ING` |

**`ZZZ` no ISO:** a fonte usa esse código para os especiais, como "Provisão de Navios e Aeronaves" e "Não Definido", e para alguns territórios sem ISO na tabela, como Jersey e Mayotte. O mapa do painel deixa esses de fora, mas o FOB deles entra nos totais. Os órfãos seguem a mesma regra da `dim_municipios`.

## `fato_exportacoes` e `fato_importacoes`

As duas tabelas têm a mesma estrutura, uma por fluxo. Cada linha é um ano, mês, SH4, país e município, e essa chave é única na fonte.
- **Só os 7 SH4 escolhidos:** o filtro é aplicado já na leitura.
- **Soma por chave:** a carga soma por chave e conta as repetidas, por segurança. Na base real, são 0.
- **Índices:** `(co_sh4, ano)`, `(co_mun)` e `(co_pais)`.

| Coluna | Tipo | Chave | Descrição | Origem |
|---|---|---|---|---|
| `ano` | `SMALLINT` | PK | Ano. O CHECK exige ≥ 1997, o primeiro ano publicado. Precisa bater com a partição `ano=` do arquivo | `CO_ANO` |
| `mes` | `SMALLINT` | PK | Mês, de 1 a 12 (CHECK) | `CO_MES` |
| `co_sh4` | `CHAR(4)` | PK, FK `dim_ncm` | SH4 da mercadoria | `SH4` |
| `co_pais` | `INTEGER` | PK, FK `dim_paises` | País de destino (exportação) ou de origem (importação) | `CO_PAIS` |
| `co_mun` | `INTEGER` | PK, FK `dim_municipios` | Município do **domicílio fiscal** da empresa. Não é onde o produto foi produzido nem por onde embarcou | `CO_MUN` |
| `sg_uf_mun` | `CHAR(2)` | | UF do município, como vem na fonte (repete `dim_municipios.sg_uf`) | `SG_UF_MUN` |
| `kg_liquido` | `BIGINT` | | Peso líquido em kg, ≥ 0 (CHECK) | `KG_LIQUIDO` |
| `vl_fob` | `BIGINT` | | Valor FOB em US$ correntes, ≥ 0 (CHECK) | `VL_FOB` |
| `carregado_em` | `TIMESTAMPTZ` | | Quando a linha foi gravada | padrão `now()` |

## `etl_execucoes`

Uma linha por carga (`pipeline/03_transformar_carregar.py`). A linha é criada como `executando` antes de gravar os dados, então até uma queda do processo deixa rastro.

| Coluna | Tipo | Chave | Descrição |
|---|---|---|---|
| `id` | `INTEGER` | PK | Sequencial |
| `iniciado_em` | `TIMESTAMPTZ` | | Início da carga (padrão `now()`) |
| `finalizado_em` | `TIMESTAMPTZ` | | Fim da carga. O CHECK exige que seja ≥ `iniciado_em` |
| `status` | `VARCHAR(10)` | | `executando`, `sucesso` ou `erro` |
| `anos` | `TEXT` | | Anos e fluxos processados (ex.: `2010-2026 (exportacoes, importacoes)`) |
| `origem` | `TEXT` | | Alvo e URI do lake lido (ex.: `local: s3://natter-estagio/<nome>_comex/`) |
| `linhas_exp` | `INTEGER` | | Linhas de exportação gravadas |
| `linhas_imp` | `INTEGER` | | Linhas de importação gravadas |
| `mensagem` | `TEXT` | | Erro, se houver: qualquer valor do `.env` aparece como `***`. Também diz quais anos já tinham sido gravados |

## `vw_comercio` (view)

Os dois fatos empilhados (`UNION ALL`), com os nomes das dimensões. O painel lê só essa view.
- **Não multiplica linhas:** todo JOIN usa a PK da dimensão, e a checagem 2 da validação confere isso.

| Coluna | Tipo | Descrição | Vem de |
|---|---|---|---|
| `fluxo` | `TEXT` | `Exportação` ou `Importação` | Fato de origem |
| `ano` | `SMALLINT` | Ano | Fato |
| `mes` | `SMALLINT` | Mês | Fato |
| `co_sh4` | `CHAR(4)` | SH4 | Fato |
| `co_pais` | `INTEGER` | País | Fato |
| `co_mun` | `INTEGER` | Município (domicílio fiscal) | Fato |
| `sg_uf_mun` | `CHAR(2)` | UF do município, como na fonte | Fato |
| `kg_liquido` | `BIGINT` | Peso líquido em kg | Fato |
| `vl_fob` | `BIGINT` | Valor FOB em US$ | Fato |
| `produto` | `VARCHAR(20)` | soja, milho ou algodão | `dim_ncm` |
| `categoria` | `VARCHAR(30)` | Categoria do produto | `dim_ncm` |
| `no_sh4_por` | `TEXT` | Nome do SH4 | `dim_ncm` |
| `no_mun` | `TEXT` | Nome do município, em maiúsculas | `dim_municipios` |
| `sg_uf` | `CHAR(2)` | UF do município | `dim_municipios` |
| `no_pais` | `TEXT` | Nome do país | `dim_paises` |
| `co_pais_isoa3` | `CHAR(3)` | ISO de 3 letras, para o mapa | `dim_paises` |
