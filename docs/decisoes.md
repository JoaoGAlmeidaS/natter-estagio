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

## Transformação no DuckDB

`src/comex/transform.py` lê os CSV brutos **direto do lake** e deixa, numa conexão DuckDB em memória, as tabelas com o mesmo nome e as mesmas colunas do PostgreSQL (`dim_ncm`, `dim_municipios`, `dim_paises`, `fato_exportacoes`, `fato_importacoes`). A carga é a Fase 7. Para conferir sem gravar nada: `python -m comex.transform`.

### Leitura do lake (httpfs)

- **Acesso:** o DuckDB acessa `s3://natter-estagio/<nome>_comex/...` pela extensão httpfs, com um **secret temporário**: só em memória e nunca persistido.
  - Endpoint e credenciais vêm de `config.s3_settings()`, então o mesmo código serve ao lake local e à AWS.
- **Escopo:** o secret tem `SCOPE 's3://<bucket>/<prefixo>/'` e por isso não é usado para nenhum caminho fora do prefixo do projeto. Um teste confere isso offline, com `which_secret`, sem requisição ao lake.
- **Sem vazar credenciais:** o comando `CREATE SECRET` contém a chave e nunca é logado. Se ele falhar, o erro é relançado **sem a mensagem original**, que poderia repetir o comando.
- **Arquivos lidos:** são escolhidos pelo layout `<fluxo>/ano=AAAA/<SIGLA>_AAAA_MUN.csv`. Os anos disponíveis vêm do `glob()` do DuckDB, que funciona igual no lake e em disco.
  - Um ano pedido que não está no lake é erro, nunca é pulado.

### Filtro na leitura, sem staging completo

O roteiro sugeria materializar tudo em `stg_exp`/`stg_imp`. São 1,9 GB de CSV, que em texto ocupariam vários GB de RAM numa máquina de 11,8 GB. Em vez disso, o filtro dos 7 SH4 é aplicado na própria leitura: o DuckDB processa os arquivos em streaming e só as **231.760 linhas** dos produtos (de 2010 a 2026) ficam em memória.

### Limpeza e validações (antes da carga)

- **Limpeza:** SH4 com `lpad(trim(...), 4, '0')`, UF com `upper(trim(...))` e casts para os tipos do banco.
- **Agrupamento:** `GROUP BY` na chave natural, com contagem das linhas de origem.
  - **Medido na base real:** 0 chaves duplicadas nos dois fluxos, então a soma do `GROUP BY` não mudou nenhum valor.
- **Viram erro com exemplos, e não carga parcial:**
  - linha cujo `CO_ANO` difere da partição `ano=` do arquivo;
  - mês fora de 1–12;
  - KG ou FOB negativo;
  - município com duas UFs na mesma chave.
  - São as mesmas regras dos CHECKs do PostgreSQL, só que com mensagem clara.

### Tabelas auxiliares e o `NCM_SH.csv`

- `UF_MUN.csv` e `PAIS.csv` são lidos com `encoding='latin-1'`, que o DuckDB suporta nativamente.
- **`NCM_SH.csv`:** 3 linhas (SH6 441012, 870895 e 950300) têm aspas soltas na descrição do SH6 e derrubam o modo estrito. A leitura usa `strict_mode=false, quote='"', escape='"'`.
  - Comparada célula a célula com a leitura validada do pandas, só **4 células** diferem, todas descrições de SH6.
  - As colunas usadas (SH4, nome do SH4, SH2 e seção) saem idênticas, e um teste refaz essa comparação sobre o arquivo real.
- **`dim_ncm`:** agrupada por SH4, com estas exigências:
  - um único nome, SH2 e seção por SH4;
  - SH4 com 4 dígitos;
  - SH2 igual ao prefixo do SH4;
  - os 7 SH4 de `produtos.py` presentes.

### Órfãos (integridade referencial)

Antes da carga, cada fato passa por `ANTI JOIN` com cada dimensão. Um código ausente **não descarta a linha**, porque isso perderia FOB. Ele vira um membro `NÃO IDENTIFICADO (cód. X)` da dimensão (no caso de município, com a UF vinda do fato), e a quantidade e o FOB afetado são logados.
- **Medido na base real:** 0 órfãos, como na Fase 2. O caminho é coberto por teste com dados sintéticos.
- **SH4 órfão é impossível:** os fatos são filtrados pelos SH4 conferidos. Se aparecer, é erro.

### Desempenho no lake local

| Situação | Tempo (2010–2026, os dois fluxos) |
|---|---|
| 24 threads (padrão), `localhost` | 216 a 315 s |
| 4 threads, `127.0.0.1` | **55 s** |

- **Threads:** com as 24 threads padrão, as conexões simultâneas ao MinIO, que fica atrás do proxy de portas do Docker Desktop, derrubam a vazão. Lendo 5 arquivos:
  - 24 threads: 18,7 s;
  - 8 threads: 3,0 s;
  - 4 threads: 2,3 s;
  - 2 threads: 3,6 s.
  - Por isso o alvo local usa `SET threads = 4`; na AWS fica o padrão.
- **Endpoint:** `localhost` em vez de `127.0.0.1` deixou a leitura de um ano 2,4 vezes mais lenta (5,0 s × 2,1 s). O `.env.example` passou a usar `LOCAL_S3_ENDPOINT=http://127.0.0.1:9000`, pelo mesmo motivo do `PG_HOST`.

**Resultado conferido:** US$ 809,18 bi exportados e US$ 9,07 bi importados (2010–2026), os mesmos totais medidos direto dos arquivos brutos na seleção dos produtos. As dimensões ficaram com 1.274 SH4 (7 selecionados), 5.570 municípios e 281 países.

## Carga no PostgreSQL

`src/comex/load.py` grava no banco as tabelas da transformação, com a estratégia de reexecução do README: upsert nas dimensões, DELETE + INSERT por ano numa transação nos fatos, e registro em `etl_execucoes`. O comando é `pipeline/03_transformar_carregar.py`.

### Atomicidade por ano

Cada fluxo e ano é uma transação: um erro no meio desfaz **só aquele ano**, e os anos já gravados ficam. A alternativa, uma transação única para os 34 arquivos, deixaria o banco intacto em qualquer erro, mas perderia o trabalho dos anos que deram certo.

Com transação por ano, reprocessar `--anos 2026` (o caso comum, quando o MDIC publica um mês novo) não toca 2010–2025. Os testes provam três coisas:
- **Revisão de um ano:** o FOB muda no lake, só aquele ano é recarregado, e os outros ficam até com o mesmo `carregado_em`.
- **Falha no meio:** um erro depois do DELETE e do primeiro lote devolve o ano ao estado anterior, linha a linha.
- **Erro registrado:** a execução aparece em `etl_execucoes` como `erro`, com a mensagem.

### Upsert sem regravar linha igual

O `ON CONFLICT DO UPDATE` tem `WHERE (dim.*) IS DISTINCT FROM (excluded.*)`. Uma linha idêntica à do banco não é regravada, o que evita versões novas da linha à toa no PostgreSQL.

O `RETURNING (xmax = 0)` separa inseridas de atualizadas; as inalteradas são as que não voltam no `RETURNING`. Na segunda carga real, as três dimensões deram 0 inserções e 0 atualizações.

### Dimensões nunca apagam

Se um país ou município sumir da tabela mestre, ele continua no banco: fatos de anos anteriores dependem dele pela FK, e apagá-lo quebraria a carga ou exigiria cascata. O nome fica o último publicado.

### Efeito de mudar `produtos.py`

A carga substitui os anos processados. Para incluir ou tirar um SH4, é preciso **recarregar todos os anos** com `python pipeline/03_transformar_carregar.py`, sem `--anos`, porque anos não reprocessados ficariam com a seleção antiga. A checagem 6d da validação detecta essa mistura: ela exige que os SH4 dos fatos sejam exatamente os marcados.

### Registro em `etl_execucoes`

- **Início:** a linha é criada como `executando` e commitada **antes** da transformação. Se o processo morrer, ela fica como evidência (a checagem 7 falha nesse caso).
- **Fim:** a linha recebe `sucesso` ou `erro`, `finalizado_em`, os anos de fato carregados por fluxo (ex.: `2010-2026 (exportacoes, importacoes)`) e as linhas inseridas.
- **Origem:** `alvo: s3://bucket/prefixo/`, para saber se o dado veio do lake local ou da AWS.
- **Mensagem de erro:**
  - passa por `load.sem_segredos()`, que troca qualquer chave ou senha do `.env` por `***`;
  - é truncada em 2.000 caracteres;
  - diz quais anos já tinham sido gravados antes do erro.

### Tempo

Na carga completa (2010–2026), a gravação no PostgreSQL ficou estável em cerca de 25 s, com lotes de 10.000 e o `insertmanyvalues` do SQLAlchemy.

O total variou de **47 s a 126 s** em quatro execuções iguais. A diferença está na leitura do lake local:
- **as importações** levaram de 17 a 69 s;
- **pausas avulsas** de 8 a 40 s apareceram em pontos diferentes a cada vez.

Nada disso se reproduz com um ano isolado, que leva cerca de 5 s de ponta a ponta. É a vazão do MinIO atrás do proxy de portas do Docker Desktop, a mesma causa das 4 threads da seção anterior.

## Validação

`src/comex/quality.py` e `pipeline/04_validar.py`. As checagens e o resultado medido estão na tabela do README. Aqui ficam as decisões por trás delas.

- **Reconciliação independente:** o lado do lake na checagem 1 **não usa o código de `transform`**. Uma única leitura por fluxo agrupa todos os SH4 por ano e conta, para os 7 escolhidos, as chaves `(mês, país, município)` distintas, que é o número de linhas que o banco deve ter depois do `GROUP BY`.
  - Assim, um erro na transformação (filtro, cast ou soma) aparece como divergência em vez de se repetir dos dois lados.
  - A mesma leitura serve à checagem 5, então o lake é lido uma vez só (cerca de 20 s).
- **Totais oficiais com a base sem filtro:** compara todos os SH4, inclusive a única linha com `VL_FOB = -1` (SH4 8308, fora da seleção), que entra na soma oficial.
  - Os 34 arquivos batem em linhas, KG e FOB, como já tinha sido medido na exploração ([fontes.md](fontes.md), seção 6), mas agora lendo do lake.
- **Faixas de sanidade:**
  - **Preço da soja:** a faixa de 300 a 700 US$/t vem da medição de 2010–2026 (de 344 a 591), com folga para os dois lados.
  - **Defasagem:** de 1 a 4 meses, porque o MDIC publica o mês M no início de M+1. Ela só é conferida se o último ano carregado for o corrente ou o anterior; numa carga só de anos antigos, a checagem aparece como `PULADA`.
- **Idempotência:** coberta por teste automatizado (`tests/test_load.py`, a mesma carga duas vezes dá o mesmo estado).
  - Na base real, a segunda carga deixou o md5 de todas as tabelas idêntico.
  - O `04` confere que a última execução registrada terminou com sucesso.
- **Uma falha não esconde as outras:** um erro inesperado numa checagem, como o lake fora do ar, vira `FALHA` dela, e as demais continuam.

### Conferência externa (item 8 do roteiro)

Em vez de copiar um número do site à mão, o `04_validar.py --conferir-api` consulta a **API pública do Comex Stat** (`POST https://api-comexstat.mdic.gov.br/cities`), que serve a mesma base por município.

**Pedido**, sem nenhum dado do projeto ou do usuário, com o User-Agent genérico do pipeline:

```json
{"flow": "export", "monthDetail": false, "period": {"from": "2023-01", "to": "2023-12"},
 "filters": [{"filter": "heading", "values": ["1201"]}], "details": ["heading"],
 "metrics": ["metricFOB", "metricKG"]}
```

**Resultado em 03/12/2026:** exportação de soja em grão (SH4 1201) em 2023.

| Fonte | FOB (US$) | KG líquido |
|---|---|---|
| API do Comex Stat | 53.244.619.427 | 101.869.890.463 |
| PostgreSQL (`fato_exportacoes`) | 53.244.619.427 | 101.869.890.463 |

O mesmo número pode ser conferido no site [comexstat.mdic.gov.br](https://comexstat.mdic.gov.br): Exportação, municípios, 2023, SH4 1201.

## Painel Streamlit

`app/streamlit_app.py` cuida da tela e do cache. Todo o SQL fica em `src/comex/consultas.py`, que não importa o Streamlit e é testado sozinho contra o PostgreSQL; os gráficos ficam em `src/comex/graficos.py`.

### Consultas: agregação no banco e parâmetros vinculados

- **Só o resultado sai do banco.** Cada consulta agrega na `vw_comercio` (somas com `::bigint`, porque `sum(bigint)` vira `numeric`) e devolve dezenas de linhas, nunca os 230 mil fatos.
- **Nenhum valor de filtro entra no texto do SQL.**
  - Cada filtro vira `coluna = ANY(:parametro)`, com a coluna tirada de um dicionário fixo.
  - O nível da aba Dados também vem de uma lista fixa; um nível fora dela dá `KeyError`.
  - O teste com `"soja'; DROP TABLE dim_ncm;--"` como produto só devolve vazio, e as tabelas continuam lá.
- **Cache de 10 min** (`st.cache_data(ttl=600)`), chaveado pelo nome da consulta e pelos filtros (`Filtros` é uma dataclass congelada).
  - Uma carga nova aparece em até 10 min, ou ao reiniciar o app.
  - O engine fica em `st.cache_resource`, com `pool_pre_ping` e `connect_timeout` de 5 s.

### Período anterior equivalente

A variação dos KPIs compara a seleção com os **mesmos meses, N anos antes**, sendo N o número de anos selecionados. Exemplo: 2023–2025 contra 2020–2022.

- **Ano parcial:** se a seleção termina no último ano carregado e ele é parcial, a comparação também para no último mês publicado. Assim, 2026 (jan–out) é comparado com 2025 (jan–out), e não com 2025 inteiro, o que daria uma queda falsa.
- **Sem comparação:** se o período anterior começaria antes do primeiro ano carregado, ou não tem dados, o KPI aparece sem variação e a legenda explica o motivo.
- **Contagens:** o número de países e de municípios mostra a diferença absoluta (`+64`), não percentual.

### "Ambos" não soma fluxos

Com "Ambos", os KPIs aparecem em duas linhas, uma por fluxo, e cada gráfico de ranking, mapa ou sazonalidade aparece duas vezes, lado a lado. Somar exportação e importação daria um "comércio total" sem uso para a pergunta do desafio.

A aba Exportação × Importação é a exceção: ela sempre mostra os dois fluxos e ignora esse filtro, porque o assunto dela é a comparação.

### Códigos especiais na tela

- **UF ND e EX:** os fatos têm 27 UFs mais **ND** (não declarada, 10 linhas) e **EX** (exterior, 4 linhas). Elas aparecem no filtro e no ranking com rótulo por extenso, no fim da lista.
- **País ZZZ:** "Provisão de Navios e Aeronaves" tem ISO `ZZZ` e FOB praticamente zero. Ele entra nos KPIs e nas tabelas, mas fica fora do mapa, que não tem onde desenhá-lo.
- **Brasil como destino ou origem:** o país 105 (Brasil) aparece na fonte em 65 linhas de exportação (US$ 8 mil no total) e 14 de importação (US$ 5 mi). Os valores são irrisórios e ficam como vieram.
- **Nome do município:** o painel usa `no_mun_min` da dimensão ("Paranaguá (PR)"), com acentos, em vez do `NO_MUN` em caixa alta ("PARANAGUA"). A `vw_comercio` e a aba Dados continuam com o nome da fonte.

### Gráficos e cores

As cores foram escolhidas por função e validadas com um script de contraste e daltonismo (protanopia, deuteranopia, tritanopia) sobre o fundo de cada tema: branco no claro, `#171614` no escuro (o fundo do tema escuro do Streamlit 1.68).

| Função | Claro | Escuro | Resultado |
|---|---|---|---|
| Produto | soja `#257de0`, milho `#f47230`, algodão `#00b894` | `#338ced`, `#e76624`, `#00a888` | todos os pares distinguíveis em daltonismo (ΔE mínimo 12,6 no claro e 12,8 no escuro, alvo ≥ 8) |
| Fluxo | exportação `#6a4ce2`, importação `#ec4647` | `#9887ef`, `#eb6263` | ΔE ≥ 20 em daltonismo; contraste ≥ 3:1 nos dois temas |
| Intensidade (heatmap e mapa) | uma só matiz, azul claro → escuro | a mesma matiz, escuro → claro | o valor baixo se funde com o fundo; sem arco-íris |

- **Contraste baixo compensado:** laranja e verde-água ficam abaixo de 3:1 contra o branco. Por isso as linhas levam o nome da série na ponta, e todo gráfico tem "Ver tabela" com os mesmos números.
- **A cor segue a entidade:** a soja é azul em qualquer filtro, e tirar o milho não repinta o algodão.
- **Saldo:** usa a cor do fluxo que domina (superávit violeta, déficit vermelho).
- **Um eixo por gráfico:** FOB e peso ficam em gráficos separados, nunca em dois eixos.
- **Mapa em escala logarítmica:** a China (US$ 400 bi em 2010–2026) compra cerca de 10 vezes o segundo destino. Numa escala linear, o resto do mundo ficaria todo no tom mais claro. O valor exato aparece no tooltip e na tabela.
- **KPIs com a unidade no rótulo:** "Valor FOB (US$)" e o valor "809,2 bi", com uma casa decimal só abaixo de 1.000 ("2.014 mi"). Com a unidade no valor, "US$ 809,18 bi" era cortado nas cinco colunas.
- **Tema escuro selecionado, não invertido:** cada cor do escuro é o passo da mesma matiz escolhido para o fundo escuro. O claro e o escuro têm as mesmas entidades, com tons diferentes.
  - **No escuro, todas as cores passam com contraste ≥ 3:1.** O passo mais baixo da rampa tem 2,1:1 contra o fundo, acima do mínimo de 2:1.
  - **Ressalva:** na tritanopia, que é rara, verde-água × laranja fica com ΔE 3,9. O validador trata isso só como informação, e a compensação é a mesma do claro: rótulo direto e tabela.
  - **Fundo, texto e terra do mapa** são os do próprio tema do Streamlit (`#171614`, `#edebe8`, `#2d2b27`), para o gráfico não virar uma caixa de outro tom.

A conferência visual foi feita com capturas de tela do app rodando. Ela mostrou dois problemas que os testes não pegam, ambos corrigidos:
- os números dos eixos saíam cortados, porque o tema do Streamlit não liga o `automargin` do Plotly;
- dois rótulos de série se sobrepunham quando as linhas terminavam perto uma da outra. Agora eles são afastados.

### Troca de tema claro/escuro

A chave "Tema escuro" fica no topo da barra lateral e aparece até com o banco fora do ar.

**O mecanismo:**
- O Streamlit não tem API pública para trocar o tema pelo código. O `st.set_option` público só aceita opções `client.*`.
- O que existe, lido no pacote instalado: o servidor manda o tema da configuração ao navegador no início de **todo** rerun, e o navegador aplica quando ele muda.
- Então a chave muda `theme.base` com `streamlit.config.set_option` e pede um rerun, que já sai com o tema novo.
- Os gráficos recebem o `Tema` correspondente de `graficos.TEMAS`.

**A escolha fica na URL:** `st.toggle(..., bind="query-params")` grava `?tema_escuro=true`. Recarregar a página ou abrir um link com o parâmetro já começa no escuro.

**Limitações, aceitas e cobertas por teste:**
- **API interna:** `streamlit.config.set_option` pode mudar numa atualização do Streamlit. `tests/test_app.py` liga e desliga a chave e confere `theme.base` e as cores dos gráficos, então uma quebra aparece nos testes.
- **Efeito global no processo:** a configuração vale para o servidor inteiro. Com duas abas abertas em temas diferentes, cada uma reaplica o próprio tema na sua próxima interação. Com o painel só em `localhost`, para um usuário, isso é aceitável.

**Alternativas descartadas:**
- CSS injetado: frágil, e não alcança popovers nem menus;
- `?embed_options=dark_theme`: exige recarregar a página e perde os filtros;
- o menu nativo ⋮ → Settings: não é um botão no app e não muda os gráficos.

**Hover da chave:** com o ponteiro em cima, o Streamlit 1.68 clareia a trilha da chave desligada. Ela passa de 20% do texto do tema para um cinza mais claro e mais transparente.
- **O ajuste:** um CSS curto faz a trilha escurecer um pouco (30%), como se espera de um hover. Ligada, a trilha fica na cor de destaque e não muda.
- **Por que aqui o CSS é aceitável:** diferente do tema inteiro, ele alcança um único elemento, pela classe `st-key-tema_escuro` que o Streamlit põe nos widgets com `key`.
- **Se uma versão nova mudar a estrutura da chave,** o pior caso é o hover voltar ao padrão do Streamlit.

### Rede e telemetria

- `gatherUsageStats = false`: o Streamlit não envia estatísticas de uso.
- `server.address = "localhost"`: sem isso, o servidor escuta em todas as interfaces, fica acessível na rede local e consulta um serviço externo para descobrir o IP público. Para mostrar o painel a outra máquina: `--server.address 0.0.0.0`.
- `toolbarMode = "viewer"`: esconde do cabeçalho "Deploy" e as opções de desenvolvedor.

### Estados do banco

Antes de qualquer consulta, `estado_do_banco` classifica o banco e o app mostra uma mensagem com o comando certo, sem traceback:

| Estado | Como é detectado | Mensagem |
|---|---|---|
| `sem_conexao` | erro do SQLAlchemy ao conectar (URL mascarada na mensagem) | `docker compose up -d postgres` |
| `sem_schema` | `to_regclass('vw_comercio')` nulo | `python pipeline/run_all.py` |
| `vazio` | a view existe, mas não tem linhas | `python pipeline/run_all.py` |
| `ok` | — | painel |

Se o banco cair no meio do uso, o erro do SQLAlchemy vira uma mensagem amigável. Com o `.env` incompleto, o app lista **os nomes** das variáveis que faltam, nunca valores.

## Contratempo da credencial AWS

> **Resolvido em 03/12/2026:** a Natter atualizou a chave, e a migração foi feita no mesmo dia ([resultado](#migração-para-o-s3-da-natter-fase-11-do-roteiro)). O registro abaixo fica como histórico.

### O que aconteceu

A credencial fornecida inicialmente pela Natter para o bucket `natter-estagio` foi **recusada pela AWS como inexistente**. Toda chamada autenticada falhava antes de chegar às permissões do bucket, tanto pelo `boto3` quanto pela AWS CLI.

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

- **Mesmo endereço lógico nos dois alvos:** bucket `natter-estagio`, o mesmo prefixo e o mesmo layout de chaves. As leituras `s3://natter-estagio/<prefixo>/...` não mudam. No desenvolvimento o prefixo era `joao_comex/`; na migração passou a `joaoga_comex/` ([motivo](#migração-para-o-s3-da-natter-fase-11-do-roteiro)).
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

### Migração para o S3 da Natter (Fase 11 do roteiro)

Executada em 03/12/2026, no mesmo dia em que a Natter atualizou a chave. O código de leitura e envio não mudou: só a configuração (`LAKE_TARGET=natter`) e o prefixo.

**Procedimento:**

1. Conferir a credencial com `python pipeline/00_testar_credencial.py`, que deve terminar em `resultado: OK`.
2. Trocar para `LAKE_TARGET=natter` e listar o prefixo antes de gravar (`02_enviar_s3.py --listar`, só leitura).
3. Enviar primeiro um subconjunto pequeno (teste de escrita) e depois tudo.
   - Os bytes enviados são os de `data/raw/`, conferidos pelo SHA-256 do manifesto.
4. Comparar os dois alvos chave a chave, por tamanho e pelo metadado `sha256` (`02_enviar_s3.py --comparar-alvos`).
5. Reprocessar lendo do S3 real e validar (`python pipeline/run_all.py --desde 03 --conferir-api`). As somas devem ser idênticas às da execução com o lake local.

**Diagnóstico da credencial nova** (o número da conta sai mascarado):

```
Diagnóstico da credencial AWS da Natter (sts:GetCallerIdentity)
  horário (UTC): 2026-12-03T23:46:36Z
  região: us-east-1
  prefixo da chave: AKIA (chave permanente de usuário IAM)
  formato do access key ID: ok
  formato do secret: ok
  AWS_SESSION_TOKEN definido: não
  resultado: OK (credencial aceita pela AWS)
  identidade: arn:aws:iam::********1478:user/natter.estagio
```

**Prefixo: `joao_comex/` → `joaoga_comex/`.** A listagem de antes do envio mostrou que `joao_comex/` já estava ocupado no bucket. Eram 37 objetos gravados em 28/11/2026, num layout sem as pastas `ano=AAAA/` e sem o metadado `sha256`, que não pertencem a este projeto. Nada foi gravado nem apagado ali. O projeto passou a usar `joaoga_comex/` nos dois alvos: o MinIO local também recebeu os arquivos no prefixo novo, para a comparação ser chave a chave.

**Resultado:**

| Passo | Resultado |
|---|---|
| Teste de escrita (`--somente dados_mestres`) | 4 arquivos, 7,9 MB em 4 s; tamanho e `sha256` conferidos |
| Envio completo | 37 arquivos enviados e 4 pulados (já enviados no teste), 2.028 MB em 548 s; conferência 40/40 |
| `--comparar-alvos` | 41 objetos nos dois alvos (40 de dados + manifesto): **100% igual** |
| Etapa 03 lendo da AWS | 186 s; 221.524 linhas de exportação e 10.236 de importação |
| Etapa 04 lendo da AWS | 90 s; **11/11 checagens OK**, inclusive a conferência na API do Comex Stat |
| Banco antes × depois | **Idêntico**: os 238 grupos fluxo × ano × SH4 (linhas, KG e FOB), as dimensões e o MD5 de todas as linhas dos dois fatos |

A carga ficou registrada em `etl_execucoes` com `origem = natter: s3://natter-estagio/joaoga_comex/`.

**Ajuste de segurança feito na migração.** A espera pelo lake (`s3.aguardar_lake`) testava o serviço com `list_buckets`. No MinIO isso não importa, mas na AWS essa chamada listaria a conta inteira da Natter, fora do prefixo do projeto. Ela passou a sondar só o prefixo, com `list_objects_v2(Prefix="<prefixo>/", MaxKeys=1)`. Um teste com o `Stubber` do botocore garante que, no alvo `natter`, essa é a única chamada feita.

**Depois da migração:**
- `LAKE_TARGET=natter` virou o padrão do `.env.example`;
- o MinIO (`LAKE_TARGET=local`) continua no `docker-compose.yml` como ambiente de desenvolvimento, para rodar o projeto sem credencial AWS;
- os dois lakes têm cópias idênticas em `joaoga_comex/`.
