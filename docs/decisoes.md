# Decisões do projeto

Registro das decisões que não dá para deduzir só lendo o código. As seções de reexecução e validação entram nas próximas fases. As fontes e o layout dos dados estão em [fontes.md](fontes.md).

## Seleção dos produtos (SH4)

### Escopo e restrição

**Escopo:** o produto agrícola e o complexo soja, ou seja, grão, farelo e óleo de soja, grão de milho e pluma de algodão com seus desperdícios e a fibra cardada ou penteada.

**Restrição:** a base municipal do Comex Stat só informa o **SH4**. Não existe NCM nem SH6 por município, então a decisão é tomada SH4 a SH4, e nenhuma operação recebe NCM.

Um SH4 entra só se passar nos dois critérios:

1. **Pureza:** todos os SH6 do SH4 são do produto. Se o produto divide o SH4 com outras mercadorias (SH4 "misto"), não há como separar a parte dele sem inventar dados. O SH4 inteiro fica de fora para não superestimar valores.
2. **Escopo:** o SH4 é o produto agrícola ou sua primeira transformação. Têxteis industrializados ficam de fora, mesmo quando são 100% algodão.

### Método

1. **Busca:** em `NCM_SH.csv` (6.620 SH6 e 1.274 SH4), procurei os SH4 cujo nome, ou o nome de algum SH6 filho, cita o produto.
   - A comparação é sem acento e com **limite de palavra**: `\bsoja\b`, `\bmilho\b`, `\balgod`.
   - Sem o limite, "milho" casaria com "to**milho**" e traria o SH4 0910 (especiarias), um falso positivo.
2. **Resultado:** 5 candidatos para soja, 11 para milho e 66 para algodão, ou 81 SH4 distintos (o 2306 aparece em milho e em algodão).
3. **Classificação:** cada candidato foi classificado pela lista dos seus SH6, que está nas tabelas abaixo.
   - Os testes garantem que todo candidato tem uma decisão registrada (`tests/test_produtos.py`).

O FOB das tabelas foi medido com DuckDB sobre os arquivos brutos de 2010 a 2026 (2026 só até outubro), em todos os municípios.

### Incluídos: 7 SH4 puros

| SH4 | Produto | Categoria | SH6 (todos do produto) | EXP US$ bi | IMP US$ bi |
|---|---|---|---|---:|---:|
| 1201 | soja | grão | 120100\*, 120110 (para semeadura), 120190 | 515,58 | 3,02 |
| 2304 | soja | farelo | 230400 (tortas e resíduos da extração do óleo de soja) | 120,00 | 0,04 |
| 1507 | soja | óleo | 150710 (em bruto), 150790 (refinado e frações) | 27,19 | 0,74 |
| 1005 | milho | grão | 100510 (para semeadura), 100590 | 103,52 | 4,43 |
| 5201 | algodão | pluma | 520100 (não cardado nem penteado) | 42,80 | 0,75 |
| 5202 | algodão | desperdícios | 520210, 520291, 520299 | 0,08 | 0,07 |
| 5203 | algodão | cardado/penteado | 520300 | 0,01 | 0,02 |
| **total** | | | | **809,18** | **9,07** |

\* 120100 é um código de uma versão antiga do SH que a tabela ainda lista. A descrição dele é "Soja, mesmo triturada".

### Excluídos: SH4 mistos fora do setor têxtil

| SH4 | Do produto (SH6) | Divide o SH4 com | EXP US$ bi |
|---|---|---|---:|
| 1207 | semente de algodão (120720/120721/120729) | palmiste, rícino, gergelim, mostarda e outras oleaginosas | 1,91 |
| 1515 | óleo de milho (151521/151529) | linhaça, rícino, tungue, gergelim, jojoba | 1,48 |
| 2302 | farelo de milho (230210) | farelos de arroz, trigo, outros cereais e leguminosas | 0,98 |
| 1108 | amido de milho (110812) | amidos de trigo, batata, mandioca; inulina | 0,59 |
| 1102 | farinha de milho (110220) | farinhas de centeio, arroz e outros cereais | 0,56 |
| 2005 | milho doce (200580) | batata, ervilha, feijão, aspargo, azeitona etc. | 0,48 |
| 2103 | molho de soja (210310) | ketchup, mostarda, maionese e condimentos | 0,37 |
| 1904 | flocos de milho (190410) | outros cereais expandidos, bulgur, preparações | 0,30 |
| 1404 | línteres de algodão (140420) | matérias para tinturaria e outros vegetais n.e. | 0,25 |
| 1104 | grãos de milho trabalhados (110423) | cevada, aveia, outros cereais, germes | 0,15 |
| 1512 | óleo de algodão (151221/151229) | óleos de girassol e de cártamo | 0,10 |
| 1103 | grumos e sêmolas de milho (110313) | trigo, aveia, arroz, pellets | 0,09 |
| 4706 | pasta de línteres (470610) | pastas de papel reciclado, bambu e outras celuloses | 0,03 |
| 1208 | farinha de soja (120810) | farinhas de outras sementes oleaginosas | 0,02 |
| 2306 | tortas de algodão (230610) e de germe de milho (230670) | tortas de linhaça, girassol, colza, coco, palmiste | 0,02 |
| 0710 | milho doce congelado (071040) | batata, ervilha, feijão, espinafre congelados | 0,01 |
| **total** | | | **7,34** |

Somados, os mistos fora do setor têxtil exportaram US$ 7,3 bi no período, **menos de 1% dos US$ 809 bi dos incluídos**. E esse valor ainda inclui as outras mercadorias de cada SH4. A exclusão quase não muda os totais e evita atribuir ao produto o que é de outra mercadoria.

### Excluídos: têxteis (58 SH4)

- **Capítulo 52, puros de algodão mas industrializados (9 SH4):** 5204 a 5212, ou seja, linhas, fios e tecidos. Exportaram cerca de US$ 2,5 bi no período. Ficam fora por escopo (produto têxtil, não agrícola). Podem virar uma opção futura.
- **Capítulos 54 a 63 (49 SH4):** tecidos de fibras sintéticas, malhas, vestuário e roupa de casa, nos quais o algodão aparece só como um dos componentes. Ficam fora por escopo e por serem mistos.

### Como reproduzir

```bash
python -m comex.produtos            # classificação de todos os candidatos e os SH6 de cada um (Markdown)
pytest tests/test_produtos.py       # existência, palavra-chave, pureza e cobertura da decisão
```

Consulta usada para o FOB (DuckDB sobre `data/raw/`):

```sql
SELECT SH4,
       sum(CAST(VL_FOB AS BIGINT)) FILTER (WHERE fluxo = 'EXP') / 1e9 AS exp_bi,
       sum(CAST(VL_FOB AS BIGINT)) FILTER (WHERE fluxo = 'IMP') / 1e9 AS imp_bi
FROM (
  SELECT 'EXP' AS fluxo, * FROM read_csv('data/raw/exportacoes/*.csv', delim=';', header=true, all_varchar=true)
  UNION ALL
  SELECT 'IMP', * FROM read_csv('data/raw/importacoes/*.csv', delim=';', header=true, all_varchar=true)
)
WHERE SH4 IN ('1201', '2304', '1507', '1005', '5201', '5202', '5203')  -- ou a lista de candidatos
GROUP BY SH4
ORDER BY exp_bi DESC;
```

## Modelo relacional (estrela)

```
dim_ncm (co_sh4)        ◄──┐
dim_paises (co_pais)    ◄──┼── fato_exportacoes / fato_importacoes
dim_municipios (co_mun) ◄──┘   PK (ano, mes, co_sh4, co_pais, co_mun)
etl_execucoes (log)            vw_comercio = fatos + nomes das dimensões
```

O esquema é criado pelo SQLAlchemy (`src/comex/db/models.py`) com `python -m comex.db`, e todas as constraints têm nome previsível (`pk_`, `fk_`, `ck_`, `ix_` + tabela).

### Grão e chaves

- **Fatos:** uma linha por ano, mês, SH4, país e município, exatamente o grão da fonte.
  - A PK é a chave natural, porque a Fase 2 mediu 0 duplicatas nos dois fluxos de 2010 a 2026 ([fontes.md](fontes.md), seção 4).
  - `sg_uf_mun` fica fora da PK porque nunca varia para o mesmo `co_mun`. Ela é mantida no fato por vir na fonte.
  - Exportação e importação têm a mesma estrutura, definida uma vez só (`_FatoMixin`). Um teste garante que as duas tabelas continuem idênticas.
- **`dim_ncm` tem grão SH4.** O nome foi mantido por exigência do desafio, mas a base municipal não tem NCM, e nenhuma operação recebe um NCM.
  - A dimensão recebe **todos** os 1.274 SH4 do `NCM_SH.csv`, não só os 7 escolhidos. Com isso ela fica completa, e a escolha da Fase 4 vira atributo (`produto`, `categoria`, `selecionado`) em vez de filtro escondido.
  - Os CHECKs impedem incoerência:
    - `selecionado = (produto IS NOT NULL)`;
    - produto e categoria são preenchidos juntos;
    - `produto` aceita só os valores de `comex.produtos.PRODUTOS`.
- **`dim_municipios` inclui ND (`9999999`) e EX (`9300000`)**, que vêm no próprio `UF_MUN.csv`. Eles são membros normais da dimensão, então o FOB "não declarado" não se perde nos JOINs.

### Tipos

| Coluna | Tipo | Por quê |
|---|---|---|
| `co_sh4` | `CHAR(4)` | O código é a identidade do produto, tem zero à esquerda (`0201`) e casa com as chaves de `produtos.py`. |
| `co_pais`, `co_mun` | `INTEGER` | Seguem o roteiro. São sempre numéricos, de tamanho fixo (3 e 7 dígitos, medido), não são exibidos como código, e os dois lados do JOIN são inteiros. O formato da fonte volta com `lpad(co_pais::text, 3, '0')`. Os CHECKs limitam as faixas: `co_mun` entre 1000000 e 9999999, `co_pais` entre 0 e 999. |
| `kg_liquido`, `vl_fob` | `BIGINT` | A fonte só tem inteiros (medido na Fase 2), e a soma de anos passa do limite de `INTEGER`. |
| `ano`, `mes` | `SMALLINT` | Com `CHECK ano >= 1997` (primeiro ano do Comex Stat) e `CHECK mes BETWEEN 1 AND 12`. |

**`CHECK (vl_fob >= 0)`:** a fonte tem uma única linha com `VL_FOB = -1` (importação, 2026, SH4 8308). Esse SH4 não é selecionado, então a linha não chega aos fatos e o CHECK vale. A reconciliação com os totais oficiais (Fase 8) usa a base sem filtro e precisa considerar esse -1.

Os dados reais das tabelas mestres foram conferidos contra os CHECKs das dimensões antes da carga:
- SH4 com 4 dígitos e SH2 sempre igual ao prefixo do SH4;
- municípios com 7 dígitos;
- UF com 2 letras maiúsculas;
- países entre 0 e 999.

### View `vw_comercio`

Une exportação e importação (coluna `fluxo`) com os nomes das dimensões, para o Streamlit.

- **Sem multiplicar valores:** todos os JOINs usam a PK da dimensão (relação 1:N).
- **Sem perder linhas:** a Fase 6 garante que não há órfãos, inserindo um membro "NÃO IDENTIFICADO" quando preciso, e a FK impede que eles apareçam depois.
- **Colunas explícitas, e não `f.*`:** com `f.*` a lista de colunas fica congelada no momento da criação, e o `CREATE OR REPLACE VIEW` do PostgreSQL não consegue remover colunas.

### Recriação do esquema

`criar_schema()` roda numa única transação, já que o DDL do PostgreSQL é transacional:

1. `create_all` cria só o que falta;
2. a view é recriada com `CREATE OR REPLACE`.

**Limite do `create_all`:** ele não altera tabelas que já existem. Por isso, antes de tudo, as colunas de cada tabela existente são comparadas com as do modelo. Se divergirem, a execução para com `SchemaDivergente` e nada é criado, em vez de seguir com um esquema antigo sem avisar.

**`etl_execucoes`:** além das colunas do roteiro, tem `origem` (alvo e URI do lake lido). Depois da Fase 11, essa coluna mostra se cada carga veio do lake local ou do S3 da Natter.

### Conexão: `127.0.0.1`, e não `localhost`

No Windows, `localhost` tenta o IPv6 (`::1`) primeiro. Como o container só publica a porta em `127.0.0.1`, cada conexão nova esperava cerca de 2 s antes de cair no IPv4: 2,07 s medidos, contra 0,02 s com `127.0.0.1`. O `.env.example` passou a usar `PG_HOST=127.0.0.1`.

## Contratempo da credencial AWS

### O que aconteceu

A credencial fornecida pela Natter para o bucket `natter-estagio` é **recusada pela AWS como inexistente**. Toda chamada autenticada falha antes de chegar às permissões do bucket, tanto pelo `boto3` quanto pela AWS CLI.

Diagnóstico registrado por `python pipeline/00_testar_credencial.py`, que não imprime valores de chaves:

```
Diagnóstico da credencial AWS da Natter (sts:GetCallerIdentity)
  horário (UTC): 2026-12-03T04:48:22Z
  região: us-east-1
  prefixo da chave: AKIA (chave permanente de usuário IAM)
  formato do access key ID: ok
  formato do secret: ok
  AWS_SESSION_TOKEN definido: não
  resultado: FALHA
  código: InvalidClientTokenId (HTTP 403)
  RequestId: f7605b4f-1c87-42a4-afed-913b866607c6
```

| Data (UTC) | Chamada | Ferramenta | Código | RequestId |
|---|---|---|---|---|
| 2026-12-03 03:31 | `sts:GetCallerIdentity` | boto3 | `InvalidClientTokenId` | `5e8745bb-76a8-47fc-8d00-8f12d8ca2cdb` |
| 2026-12-03 03:31 | `s3:ListObjectsV2` no prefixo | boto3 | `InvalidAccessKeyId` | `3EFKATQ3W0E6GPJA` |
| 2026-12-03 | `sts get-caller-identity`, `s3 ls` | AWS CLI v2 | mesmos códigos | — |
| 2026-12-03 04:48 | `sts:GetCallerIdentity` | `00_testar_credencial.py` | `InvalidClientTokenId` | `f7605b4f-1c87-42a4-afed-913b866607c6` |

### Causas locais descartadas

- **Região:** o bucket fica em `us-east-1`, confirmado pelo header `x-amz-bucket-region`, que a AWS devolve mesmo sem credencial. Além disso, `InvalidAccessKeyId` não depende de região.
- **Formato:** o access key ID tem 20 caracteres no padrão da AWS, e o secret tem 40. Não há espaços nem aspas sobrando.
- **Tipo de chave:** o prefixo `AKIA` indica uma chave permanente, que não usa `AWS_SESSION_TOKEN`.
- **Ambiente:** a falha é a mesma no `boto3` e na AWS CLI. A chave presente nas variáveis de ambiente é idêntica à do `.env`, o que foi conferido sem exibir valores. Não há `~/.aws/credentials`, `~/.aws/config` nem `AWS_PROFILE` que pudessem sobrepô-la.
- **Relógio:** um relógio errado daria `SignatureDoesNotMatch` ou `RequestTimeTooSkewed`. `InvalidAccessKeyId` significa que a AWS não encontrou a chave.

**Conclusão:** a chave não existe ou foi desativada na conta da Natter. Só a Natter consegue resolver isso, emitindo ou reativando a chave. O projeto não tenta contornar a credencial.

### Decisão: lake local compatível com S3

Para não parar o projeto, as fases seguintes rodam contra um **lake local compatível com S3**. A troca de destino depende só de configuração:

- **Mesmo endereço lógico nos dois alvos:** bucket `natter-estagio`, prefixo `joao_comex/` e o mesmo layout de chaves. As leituras `s3://natter-estagio/joao_comex/...` não mudam.
- **Um único ponto de troca:** `LAKE_TARGET=local|natter` no `.env`. Quem resolve a escolha é `config.s3_settings()`, que fornece endpoint e credenciais. Todo acesso passa por `comex.s3.get_client()` (boto3) e, na Fase 6, pelo secret do DuckDB montado a partir do mesmo `s3_settings()`.
- **Serviço:** MinIO no `docker-compose.yml` (serviço `lake`), publicado só em `127.0.0.1:9000` (API) e `127.0.0.1:9001` (console).
  - O MinIO deixou de publicar imagem Docker gratuita, por isso foi usada `cgr.dev/chainguard/minio:latest`.
  - Versão testada: `RELEASE.2026-11-23T00-10-37Z`, digest `sha256:482c1279e6609a7e874c2e95f9de0968b33573c26cd12cf966fd343be0b83589`.
- **Travas de segurança:**
  - `garantir_bucket()` só cria bucket no alvo local e se recusa antes de qualquer chamada quando o alvo é a AWS;
  - o alvo local recusa endpoint `*.amazonaws.com`;
  - as credenciais vão explícitas para o boto3, então as `AWS_*` do ambiente nunca são usadas no alvo local;
  - os loggers do botocore ficam em WARNING, porque no DEBUG eles registrariam o access key ID.
- **Plano B:** pasta local com o mesmo layout (`LAKE_TARGET=pasta`). Não foi necessário, porque o container subiu na primeira tentativa.

### Migração quando a credencial funcionar (Fase 11 do roteiro)

1. Atualizar o `.env` com a credencial nova e conferir com `python pipeline/00_testar_credencial.py`, que deve terminar em `resultado: OK`.
2. Trocar para `LAKE_TARGET=natter`.
3. Enviar primeiro um subconjunto pequeno (teste de escrita) e depois tudo.
   - Os bytes enviados são os de `data/raw/`, conferidos pelo SHA-256 do manifesto.
4. Comparar os dois alvos chave a chave, por tamanho e pelo metadado `sha256`.
5. Reprocessar lendo do S3 real e validar. As somas devem ser idênticas às da execução com o lake local.

Se a credencial não for resolvida até o prazo, a entrega segue com `LAKE_TARGET=local`, esta evidência e o procedimento acima pronto para execução.
