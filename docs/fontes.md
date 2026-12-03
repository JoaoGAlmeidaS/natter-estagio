# Fontes: Comex Stat (MDIC)

Exploração feita em 03/12/2026 sobre os arquivos baixados pelo `pipeline/01_extrair.py`. A última atualização do MDIC era de 06/11/2026. Os números abaixo são **medidos** nos arquivos reais, e não presumidos.

## 1. Arquivos capturados

| Categoria | URL | Destino local (`data/raw/`) |
|---|---|---|
| Exportações por município | `https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun/EXP_{ANO}_MUN.csv` | `exportacoes/` |
| Importações por município | `.../comexstat-bd/mun/IMP_{ANO}_MUN.csv` | `importacoes/` |
| Totais de conferência | `.../comexstat-bd/mun/{EXP,IMP}_TOTAIS_CONFERENCIA_MUN.csv` | `conferencia/` |
| Tabelas auxiliares | `https://balanca.mdic.gov.br/balanca/bd/tabelas/{NCM_SH,UF_MUN,PAIS,UF}.csv` | `dados_mestres/` |

- **Domínio:** é `balanca.mdic.gov.br`. O antigo `balanca.economia.gov.br`, comum em códigos na internet, não é usado.
- **Volume de 2010 a 2026:** 34 arquivos EXP/IMP, cerca de **2,03 GB** e 40.577.362 linhas (15.416.883 de exportação e 25.160.479 de importação). Cada arquivo tem de 36,8 MB (EXP 2010) a 89,7 MB (IMP 2025).
- **Tempo de download:** o histórico completo baixa em cerca de 1 minuto (por volta de 30 MB/s na medição).
- **2026 é parcial:** os arquivos trazem os meses **01 a 10** e são atualizados mensalmente pelo MDIC.
- **Nomes e conteúdo preservados:** cada arquivo fica com o nome original e byte a byte igual ao publicado (SHA-256 no manifesto `data/manifest/manifest.jsonl`).

## 2. Comportamentos do servidor e como o pipeline lida com eles

### 2.1 TLS: o servidor não envia o certificado intermediário

O `balanca.mdic.gov.br` envia só o certificado folha (`CN=*.mdic.gov.br`, válido até 26/04/2027). O intermediário que o emitiu, `AC SERPRO AR46 OV TLS CA 2025`, não vem junto.

- **Quem funciona e quem falha:** navegadores e o Windows buscam o intermediário sozinhos, mas o Python (OpenSSL + certifi) não. Com a configuração padrão, o resultado é `CERTIFICATE_VERIFY_FAILED: unable to get local issuer certificate`.
- **Solução adotada (verificação continua ligada):**
  - o intermediário fica versionado em `src/comex/certs/ac_serpro_ar46_ov_tls_ca_2025.pem`;
  - ele foi obtido da URL que o próprio certificado indica (AIA): `http://secure.globalsign.com/cacert/acserproar46ovtlsca2025.crt`;
  - é conferido pelo SHA-256 do DER, `f27095d0b40df765599404011cf8b167da06260e81dda727f163ef08221071e4`, que fica em `src/comex/rede.py` e é testado em `tests/test_rede.py`.
- **A âncora de confiança continua sendo a do certifi:** o intermediário é emitido pela `GlobalSign Root R46` e vale até 15/10/2030.
- **`--insecure`:** existe só como último recurso explícito. Desliga a verificação, emite um aviso e grava `tls_verificado: false` no manifesto.
- **Se o MDIC trocar de intermediário,** o download falha com uma mensagem que aponta para esta seção. Para corrigir:
  1. Rode `openssl s_client -connect balanca.mdic.gov.br:443 -servername balanca.mdic.gov.br` e leia o emissor e a URL "CA Issuers".
  2. Baixe o novo `.crt`, converta para PEM e substitua o arquivo em `src/comex/certs/`.
  3. Atualize o `SHA256_INTERMEDIARIO`.

### 2.2 "Soft-404": arquivo inexistente responde HTTP 200

`EXP_2027_MUN.csv`, que ainda não existe, responde **200** com o código-fonte PHP do Joomla: 1.420 bytes, `text/plain` e o mesmo ETag de 2019 para qualquer arquivo inexistente.

- Por isso o status HTTP não prova nada. A detecção do ano final sugerida no roteiro ("HEAD; se 404, ano anterior") concluiria que 2027 existe.
- **Como o pipeline lida:**
  - todo download valida a 1ª linha contra o cabeçalho esperado (`src/comex/fontes.py`) e falha sem repetir se ela não bater;
  - a detecção do último ano lê só o 1º KB (`Range`) do ano corrente e, depois, do anterior, e confere o cabeçalho.

### 2.3 Metadados HTTP e reexecução

O servidor envia `ETag` (no formato do Apache: tamanho e mtime em hexadecimal), `Last-Modified`, `Content-Length` e `Accept-Ranges: bytes`. Quando o MDIC revisa um arquivo, esses valores mudam.

- **Regra de reexecução:** o pipeline pula o arquivo quando o local tem o tamanho registrado no manifesto **e** o HEAD devolve os mesmos ETag, tamanho e Last-Modified. Caso contrário, rebaixa e marca como "atualizado" se o SHA-256 mudou.
- **Desvio consciente do roteiro:** o roteiro manda rebaixar sempre o ano corrente e o anterior. Aqui a comparação de metadados já detecta revisões, e com isso a reexecução não transfere cerca de 280 MB sem necessidade. `--force` rebaixa tudo.
- **Compressão desligada:** a sessão pede `Accept-Encoding: identity`, para o arquivo gravado ser idêntico ao publicado e o `Content-Length` poder ser conferido.

## 3. Layout dos arquivos

### 3.1 `EXP_{ANO}_MUN.csv` e `IMP_{ANO}_MUN.csv`

Separador `;`, cabeçalho na 1ª linha, campos de texto entre aspas e números sem aspas. Quebra de linha CRLF, sem BOM, só ASCII.

```
"CO_ANO";"CO_MES";"SH4";"CO_PAIS";"SG_UF_MUN";"CO_MUN";"KG_LIQUIDO";"VL_FOB"
"2010";"06";"0207";"198";"PR";"4118204";6750589;10963969
"2010";"06";"8708";"890";"RS";"4305108";123;6295
"2010";"06";"7318";"586";"SP";"3425904";264;8690
```

| Coluna | Formato medido (2010 a 2026, 0 exceções) | Observação |
|---|---|---|
| `CO_ANO` | texto, 4 dígitos | |
| `CO_MES` | texto, **2 dígitos** (`"06"`) | |
| `SH4` | texto, **4 dígitos com zero à esquerda** (`"0207"`) | sempre `CHAR(4)` |
| `CO_PAIS` | texto, **3 dígitos com zero à esquerda** (`"013"`) | 155.554 linhas de 2010 começam com 0 |
| `SG_UF_MUN` | 2 letras | as 27 UFs, `ND` (não declarada) e `EX` (exterior) |
| `CO_MUN` | texto, 7 dígitos | **código do Comex Stat, não do IBGE** (seção 5) |
| `KG_LIQUIDO` | inteiro ≥ 0 | 3.505.571 linhas (8,6%) têm 0 kg |
| `VL_FOB` | inteiro em US$ | 58.421 linhas têm 0; **1 linha tem -1** (seção 4) |

- **Leia tudo como texto (`all_varchar=true`).** A detecção automática do DuckDB é inconsistente entre colunas: `CO_ANO` e `CO_MUN` viram BIGINT, enquanto `CO_MES`, `SH4` e `CO_PAIS` ficam VARCHAR. Converter depois é o que garante os zeros à esquerda.
- **Os valores são inteiros.** Não há decimais nem textos em KG e FOB, então `BIGINT` basta.

### 3.2 Tabelas auxiliares (todas em **latin-1**, CRLF, `;`, com aspas)

As quatro falham ao decodificar como UTF-8 e não têm bytes de 0x80 a 0x9F, então latin-1 equivale a cp1252 aqui. No DuckDB, use `encoding='latin-1'`.

| Arquivo | Cabeçalho exato | Registros | Chave candidata |
|---|---|---|---|
| `NCM_SH.csv` | `CO_SH6;NO_SH6_POR;NO_SH6_ESP;NO_SH6_ING;CO_SH4;NO_SH4_POR;NO_SH4_ESP;NO_SH4_ING;CO_SH2;NO_SH2_POR;NO_SH2_ESP;NO_SH2_ING;CO_NCM_SECROM;NO_SEC_POR;NO_SEC_ESP;NO_SEC_ING` | 6.620 | `CO_SH6` (único) |
| `UF_MUN.csv` | `CO_MUN_GEO;NO_MUN;NO_MUN_MIN;SG_UF` | 5.570 | `CO_MUN_GEO` (único) |
| `PAIS.csv` | `CO_PAIS;CO_PAIS_ISON3;CO_PAIS_ISOA3;NO_PAIS;NO_PAIS_ING;NO_PAIS_ESP` | 281 | `CO_PAIS` (único, 3 dígitos) |
| `UF.csv` | `CO_UF;SG_UF;NO_UF;NO_REGIAO` | 34 | `SG_UF` |

**`NCM_SH.csv`: a armadilha que multiplica valores.** O arquivo tem uma linha por **SH6**, e o mesmo SH4 se repete. Há 1.274 SH4 distintos, com até 63 SH6 por SH4 (o 0303) e média de 5,2. Fazer JOIN dos fatos com o arquivo cru multiplica o FOB. A `dim_ncm` precisa ser `DISTINCT` em SH4.
- **A deduplicação é segura:** nenhum SH4 tem mais de um `NO_SH4_POR`.
- **Contagens de referência:** 97 SH2 e 22 seções (`CO_NCM_SECROM`, em romano).
- **SH6 por SH4 dos candidatos da Fase 4:**

  | SH4 | 1201 | 1507 | 2304 | 1005 | 5201 | 5202 | 5203 |
  |---|---|---|---|---|---|---|---|
  | SH6 | 3 | 2 | 1 | 2 | 1 | 3 | 1 |

**`NCM_SH.csv`: aspas internas.** Em geral as aspas dentro de descrições vêm escapadas como no padrão RFC (`""gallipavos""`), e 1.356 linhas usam isso. Mas **3 linhas** violam o padrão com aspas sem escape: SH6 `441012` (`"Painéis denominados "oriented strand board" (OSB)"`), `870895` e `950300`.
- **Consequência para a leitura:** o DuckDB em modo estrito (padrão) **recusa o arquivo** (`Value with unterminated quote`).
- **Leitura validada:** pandas (`sep=';', encoding='latin-1', dtype=str, keep_default_na=False`) lê as 6.620 linhas com 16 colunas, e os códigos saem intactos. Nas 3 linhas, uma aspa da descrição fica fora do lugar. Nenhuma das 3 é de soja, milho ou algodão.
- **Para a Fase 6:** ler as tabelas auxiliares com pandas e registrar no DuckDB, como o fallback já previsto no roteiro.

**`PAIS.csv`:**
- `CO_PAIS` tem 3 dígitos (`"000"` = Não Definido).
- `CO_PAIS_ISOA3` nunca vem vazio, mas 12 códigos especiais usam `ZZZ`, entre eles 000 Não Definido, 990 Provisão de Navios e Aeronaves, 994 A Designar, 999 Não Declarados e a antiga URSS (840). No mapa coroplético da Fase 9, `ZZZ` não tem geometria.

**`UF.csv`:** usa uma codificação **própria** de UF, diferente do IBGE e do prefixo dos municípios.
- Exemplos: SP=41, PR=42, MT=52, GO=53, DF=54, MS=55.
- Inclui códigos não geográficos: ZN, EX, CB (consumo de bordo), MN, RE, ED e ND.
- **Relacione sempre pela sigla (`SG_UF`), nunca pelo código numérico.**

### 3.3 `{EXP,IMP}_TOTAIS_CONFERENCIA_MUN.csv`

Colunas `ARQUIVO;CO_ANO;KG_LIQUIDO;VL_FOB;NUMERO_LINHAS`, com uma linha por arquivo anual de 1997 a 2026. `NUMERO_LINHAS` conta só os registros, **sem o cabeçalho**.

## 4. Respostas às perguntas da exploração (roteiro, 2.1)

Medido nos 40.577.362 registros de 2010 a 2026, salvo indicação.

1. **Layout e tipos:** seção 3.1.
2. **Aspas e zeros à esquerda:** os códigos vêm entre aspas e com zeros (`"0207"`, `"013"`, `"06"`).
3. **A chave natural `(CO_ANO, CO_MES, SH4, CO_PAIS, CO_MUN)` é única?** **Sim.** Há 0 duplicatas em cada fluxo, no histórico inteiro, então ela pode ser a PK dos fatos.
4. **Um `CO_MUN` tem mais de uma `SG_UF_MUN`?** **Não**, 0 casos. `sg_uf_mun` fica fora da PK.
5. **Os códigos têm tamanho fixo?** Sempre: SH4 com 4, CO_PAIS com 3, CO_MUN com 7 e CO_MES com 2. Zero exceções.
6. **Há nulos ou negativos?** Não há nulos nem valores não inteiros. Há **1 negativo**:
   - a linha é `IMP_2026_MUN.csv`, mês 10, SH4 `8308`, país `249`, Curitiba/PR (`4106902`), `KG_LIQUIDO=0`, `VL_FOB=-1`;
   - ela entra nos totais oficiais, que batem com ela incluída.
   - **Implicação para a Fase 5:** o `CHECK (vl_fob >= 0)` continua válido para os SH4 selecionados (8308 não é um deles). Já a reconciliação com os totais oficiais na Fase 8 usa a base sem filtro e precisa somar o -1.

## 5. Relacionamentos (órfãos medidos de 2010 a 2026)

| Fatos → tabela auxiliar | Códigos órfãos | Linhas | FOB afetado |
|---|---|---|---|
| `CO_MUN` → `UF_MUN.CO_MUN_GEO` | 0 | 0 | 0 |
| `CO_PAIS` → `PAIS.CO_PAIS` (como texto e como inteiro) | 0 | 0 | 0 |
| `SH4` → `NCM_SH.CO_SH4` | 0 | 0 | 0 |

**O código de município não é o do IBGE.** Os fatos e o `UF_MUN.csv` usam a mesma codificação do Comex Stat, então os JOINs fecham 100%. Apesar do nome `CO_MUN_GEO`, porém, o código **não** é o do IBGE em quatro UFs:

| UF | Prefixo no Comex Stat | Prefixo no IBGE | Exemplo |
|---|---|---|---|
| SP | 34 | 35 | São Paulo = `3450308` |
| MS | 52 | 50 | |
| GO | 53 | 52 | |
| DF | 54 | 53 | Brasília = `5400108` |

Cruzar com qualquer base do IBGE (malhas para mapa, população) exige conversão. O roteiro pedia para medir em vez de presumir, e a medição mostrou essa diferença.

**Municípios especiais:**

| `CO_MUN` | `SG_UF` | Significado |
|---|---|---|
| `9999999` | `ND` | não declarado |
| `9300000` | `EX` | exterior |

O `ND` pesa: na importação são 446 linhas e **US$ 18,23 bilhões**; na exportação, 548 linhas e US$ 0,03 bi. `EX` soma 722 linhas e US$ 0,04 bi. O Streamlit precisa tratar `ND` e `EX` como categorias próprias, não como UFs.

## 6. Conferência com os totais oficiais

Para os **34/34** arquivos de 2010 a 2026, três valores calculados batem **exatamente** com `*_TOTAIS_CONFERENCIA_MUN.csv`:
- **as linhas:** tanto a contagem do DuckDB quanto `linhas_dados` do manifesto batem com `NUMERO_LINHAS`;
- **a soma de `KG_LIQUIDO`;**
- **a soma de `VL_FOB`.**

Exemplo, EXP 2010: 729.644 linhas, 519.741.427.910 kg e US$ 200.434.134.826.

## 7. Semântica

- **`CO_MUN` é o município do domicílio fiscal da empresa** exportadora ou importadora. Não é onde a mercadoria foi produzida nem por onde embarcou. É por isso que municípios-sede de trading companies aparecem como grandes "exportadores de soja".
- **A base municipal está em SH4.** Não existe NCM de 8 dígitos nesse nível, e nenhuma operação recebe um NCM.
