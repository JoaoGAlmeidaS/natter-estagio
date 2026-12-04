# natter-comex

Pipeline do desafio Natter **"Do dado bruto à informação"**. Ele baixa as bases de exportação e importação por município do [Comex Stat (MDIC)](https://comexstat.mdic.gov.br), guarda os arquivos originais num data lake S3, trata os dados com DuckDB, carrega o resultado num PostgreSQL local e apresenta **soja, milho e algodão** num app Streamlit.

O data lake tem dois caminhos, com o mesmo código, bucket, prefixo e layout:
- **Caminho A:** o S3 da Natter, na AWS;
- **Caminho B:** um MinIO local.

**Documentação:**
- [docs/fontes.md](docs/fontes.md): fontes e layout dos arquivos brutos;
- [docs/dicionario_dados.md](docs/dicionario_dados.md): tabelas e colunas;
- [docs/decisoes.md](docs/decisoes.md): decisões e evidências;
- [docs/analises.md](docs/analises.md): o que cada análise do painel mostra.

**Sumário:**
- **Começo:** [Fluxo](#fluxo) · [Pré-requisitos e dependências](#pré-requisitos-e-dependências) · [Instalação](#instalação) · [PostgreSQL](#postgresql)
- **Lake e execução:** [Data lake: escolha o caminho](#data-lake-escolha-o-caminho) · [Ordem de execução](#ordem-de-execução) · [Etapas em detalhe](#captura-etapa-01) · [Comportamento em reexecuções](#comportamento-em-reexecuções)
- **Resultado e decisões:** [Painel](#painel-etapa-04) · [Decisões de modelagem](#decisões-de-modelagem) · [Testes e qualidade](#testes-e-qualidade) · [Limitações e próximos passos](#limitações-e-próximos-passos)

## Fluxo

```
Comex Stat (CSV) ──► Python (download local + manifesto) ──► s3://natter-estagio/<nome>_comex/ (bruto, imutável)
                                                              ├─ caminho A: S3 da Natter (AWS)
                                                              └─ caminho B: MinIO local (docker compose)
                                                                   │
                                     DuckDB (lê direto do lake, trata e filtra soja/milho/algodão)
                                                                   │
                                     PostgreSQL local (SQLAlchemy: DDL, carga, consultas)
                                                                   │
                                                              Streamlit
```

## Pré-requisitos e dependências

- **Python 3.11 ou mais recente** (desenvolvido com 3.14) e **Git**.
- **Docker Desktop:** sobe o PostgreSQL 16 nos dois caminhos e o MinIO no caminho B, via `docker compose`.
- **Caminho A:** a credencial AWS da Natter, com as permissões listadas no [Caminho A](#caminho-a-s3-da-natter-aws).
- **AWS CLI (opcional):** só para conferir o lake à mão.
- **Disco:** cerca de 2 GB livres para os CSV brutos em `data/raw/`. No caminho B, o volume do MinIO guarda outra cópia.

As dependências Python estão no `requirements.txt` e são instaladas no passo seguinte:

| Pacotes | Para quê |
|---|---|
| `requests`, `certifi`, `tenacity` | Download do Comex Stat, com TLS verificado e novas tentativas |
| `boto3` | Envio e listagem no lake (S3 ou MinIO) |
| `duckdb`, `pandas`, `pyarrow` | Leitura dos CSV direto do lake, tratamento e tabelas em memória |
| `SQLAlchemy`, `psycopg2-binary` | Modelo, carga e consultas no PostgreSQL |
| `streamlit`, `plotly` | Painel |
| `python-dotenv` | Leitura do `.env` |
| `pytest`, `ruff` | Testes e lint |

A linha `-e .` instala o próprio pacote `src/comex` em modo editável. Assim, `pipeline/`, `app/` e `tests/` importam `comex` sem ajuste de caminho.

## Instalação

**Windows (PowerShell)**

```powershell
git clone https://github.com/JoaoGAlmeidaS/natter-estagio.git
cd natter-estagio
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt   # também instala o pacote local src/comex
Copy-Item .env.example .env       # depois preencha o .env (tabela abaixo e o caminho do lake)
```

**Linux/macOS (bash)**

```bash
git clone https://github.com/JoaoGAlmeidaS/natter-estagio.git && cd natter-estagio
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### Variáveis do `.env`

| Variável | Para quê |
|---|---|
| `LAKE_TARGET` | Para onde o lake aponta: `natter` (caminho A, AWS) ou `local` (caminho B, MinIO) |
| `S3_BUCKET`, `S3_PREFIX` | `natter-estagio` e `<seu-primeiro-nome>_comex` (sem barra), iguais nos dois caminhos |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Caminho A: credenciais fornecidas pela Natter (nunca versionar) |
| `AWS_SESSION_TOKEN` | Caminho A: só para chaves temporárias (prefixo `ASIA`). Nas outras, fica vazio |
| `AWS_DEFAULT_REGION` | Caminho A: região do bucket da Natter (`us-east-1`) |
| `LOCAL_S3_ENDPOINT`, `LOCAL_S3_ACCESS_KEY`, `LOCAL_S3_SECRET_KEY`, `LOCAL_S3_REGION` | Caminho B: os valores de desenvolvimento do `.env.example` funcionam como estão |
| `ANO_INICIAL`, `ANO_FINAL` | Intervalo de anos. Com `ANO_FINAL` vazio, o script detecta o último ano publicado |
| `PG_HOST`, `PG_PORT`, `PG_DB`, `PG_USER`, `PG_PASSWORD` | PostgreSQL local do `docker-compose.yml` |

O `.env` é ignorado pelo Git. Só o `.env.example`, com valores fictícios, é versionado.

## PostgreSQL

Os dois caminhos usam o mesmo PostgreSQL local, no Docker:

```bash
docker compose up -d postgres   # PostgreSQL 16, publicado só em 127.0.0.1
docker compose ps               # postgres "healthy"
python -m comex.config          # confere o .env sem mostrar segredos
python -m comex.db              # cria as tabelas e a view (idempotente)
```

- **Porta 5432 ocupada** (por exemplo, por um PostgreSQL instalado na máquina): use `PG_PORT=5433` no `.env` e rode `docker compose up -d` de novo.
- **`PG_HOST=127.0.0.1`, e não `localhost`:** no Windows, `localhost` tenta o IPv6 primeiro, e cada conexão nova ao container espera cerca de 2 s. Se o terminal do VS Code carregou o `.env` antigo, abra um terminal novo depois de mudar.
- **Acesso pelo `psql`:** use o usuário e o banco do `.env` (`comex` nos dois, por padrão).

  ```bash
  docker compose exec postgres psql -U comex -d comex
  # exemplo: SELECT fluxo, ano, sum(vl_fob) FROM vw_comercio GROUP BY 1, 2 ORDER BY 1, 2;
  ```

- **Tabelas e colunas:** em [docs/dicionario_dados.md](docs/dicionario_dados.md). O desenho do modelo está em [Modelo relacional](#modelo-relacional-etapa-03).

## Data lake: escolha o caminho

O código é o mesmo nos dois caminhos. Só mudam o endpoint e as credenciais, escolhidos por `LAKE_TARGET` em `config.s3_settings()`. Todo script registra no início para onde os dados vão (`alvo=natter` ou `alvo=local`).

| | Caminho A: S3 da Natter (AWS) | Caminho B: lake local (MinIO) |
|---|---|---|
| `LAKE_TARGET` | `natter` | `local` |
| Lake | Bucket `natter-estagio` na AWS (`us-east-1`) | Serviço `lake` do `docker-compose.yml` |
| Credencial | `AWS_*`, fornecida pela Natter | `LOCAL_S3_*` de desenvolvimento |
| Bucket | Já existe (é da Natter); o projeto nunca cria | Criado por `00_preparar_lake.py` |
| Situação | **Em uso**: lake da entrega desde 03/12/2026 ([migração](docs/decisoes.md#migração-para-o-s3-da-natter-fase-11-do-roteiro)) | Ambiente de desenvolvimento (usado enquanto a credencial era recusada), testado do zero num clone limpo |

Nos dois caminhos, o layout no lake é o mesmo: `s3://natter-estagio/<nome>_comex/`, como mostrado na [Ingestão](#ingestão-no-lake-etapa-02).

### Caminho A: S3 da Natter (AWS)

**1. `.env`:**

```ini
LAKE_TARGET=natter
S3_BUCKET=natter-estagio
S3_PREFIX=<seu-primeiro-nome>_comex
AWS_ACCESS_KEY_ID=<fornecida pela Natter>
AWS_SECRET_ACCESS_KEY=<fornecida pela Natter>
AWS_SESSION_TOKEN=             # só para chave temporária (ASIA)
AWS_DEFAULT_REGION=us-east-1
```

**2. Permissões necessárias.** O projeto só lê, lista e grava dentro do prefixo (o `comex.s3._key()` recusa qualquer outro caminho). Política mínima:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {"Effect": "Allow", "Action": ["s3:PutObject", "s3:GetObject"],
     "Resource": "arn:aws:s3:::natter-estagio/<nome>_comex/*"},
    {"Effect": "Allow", "Action": "s3:ListBucket",
     "Resource": "arn:aws:s3:::natter-estagio",
     "Condition": {"StringLike": {"s3:prefix": ["<nome>_comex/*"]}}}
  ]
}
```

**3. Execução** (o MinIO não é necessário):

```bash
docker compose up -d postgres
python -m comex.config                                    # mostra alvo=natter, sem as chaves
python pipeline/00_testar_credencial.py                   # termina em "resultado: OK"; nunca imprime as chaves
python -m comex.db
python pipeline/01_extrair.py --so-mestres                # tabelas auxiliares (pequenas)
python pipeline/02_enviar_s3.py --somente dados_mestres   # teste de escrita mínimo no bucket
python pipeline/run_all.py                                # baixa tudo, envia, carrega e valida
python pipeline/02_enviar_s3.py --listar                  # confere o prefixo, com tamanho e sha256
streamlit run app/streamlit_app.py                        # painel em http://localhost:8501
```

- **Bucket:** o projeto nunca cria bucket na AWS. Com `LAKE_TARGET=natter`, o `00_preparar_lake.py` não faz nada.
- **Vindo do caminho B:** o `run_all.py` reenvia os brutos de `data/raw/` e reprocessa lendo do S3. O `02_enviar_s3.py --comparar-alvos` compara os dois lakes chave a chave, só lendo. O passo a passo está em [docs/decisoes.md](docs/decisoes.md#migração-para-o-s3-da-natter-fase-11-do-roteiro).
- **O que foi testado:** a migração rodou contra o bucket real em 03/12/2026, no prefixo `joaoga_comex/`. Foram enviados 2 GB em 9 min, e a comparação com o lake local deu 100% igual nos 41 objetos. Lendo da AWS, a etapa 03 levou 3 min e a 04 levou 1,5 min, com as 11 checagens OK. O banco ficou idêntico ao carregado do lake local, linha a linha.

### Caminho B: lake local (MinIO)

**1. `.env`:** `LAKE_TARGET=local`, o seu `S3_PREFIX` e os `LOCAL_S3_*` do `.env.example`, como estão.

**2. Execução:**

```bash
docker compose up -d                  # PostgreSQL + MinIO
docker compose ps                     # postgres "healthy" e lake "Up"
python -m comex.config                # mostra alvo=local
python pipeline/00_preparar_lake.py   # espera o MinIO e cria o bucket natter-estagio
python -m comex.db
python pipeline/run_all.py            # baixa, envia ao lake, carrega e valida
streamlit run app/streamlit_app.py    # painel em http://localhost:8501
```

- **Console web:** <http://localhost:9001>, com usuário e senha `LOCAL_S3_ACCESS_KEY`/`LOCAL_S3_SECRET_KEY`.
- **API S3:** em `http://127.0.0.1:9000`. Use o IP, e não `localhost`, porque no Windows o `localhost` deixa cada conexão nova mais lenta.
- **Exposição:** as duas portas ficam publicadas só em `127.0.0.1`.
- **Imagem:** `cgr.dev/chainguard/minio`, porque o MinIO deixou de publicar imagem Docker gratuita.
- **Conferência manual com a AWS CLI:** no caminho A, é o mesmo comando sem `--endpoint-url`, com as credenciais da Natter.

  ```bash
  AWS_ACCESS_KEY_ID=minioadmin_local AWS_SECRET_ACCESS_KEY=minioadmin_local_123 \
    aws --endpoint-url http://127.0.0.1:9000 s3 ls s3://natter-estagio/<nome>_comex/ \
    --recursive --human-readable --summarize
  ```

### Contratempo da credencial AWS

A credencial fornecida inicialmente pela Natter foi recusada pela AWS (`InvalidClientTokenId` / `InvalidAccessKeyId`). As causas locais foram descartadas: região, formato da chave, tipo da chave e ambiente.

Por isso, o projeto foi desenvolvido pelo caminho B, com o mesmo bucket, prefixo e layout.

**Resolvido em 03/12/2026.** A Natter atualizou a chave, e a migração para o caminho A foi feita no mesmo dia, sem código novo de leitura ou envio: os mesmos arquivos foram reenviados e reprocessados lendo do S3. O resultado está em [docs/decisoes.md](docs/decisoes.md#migração-para-o-s3-da-natter-fase-11-do-roteiro). O MinIO continua no projeto como ambiente de desenvolvimento.

A evidência, sem segredos, e o procedimento de migração estão em [docs/decisoes.md](docs/decisoes.md#contratempo-da-credencial-aws).

## Ordem de execução

`python pipeline/run_all.py` roda as etapas 01 a 04 em sequência, nos dois caminhos. Os scripts também rodam um a um:

| Etapa | Script | O que faz | Tempo medido (2010–2026, caminho B) |
|---|---|---|---|
| 00 | `00_preparar_lake.py` (B) ou `00_testar_credencial.py` (A) | Prepara o lake local ou testa a credencial | segundos |
| 01 | `01_extrair.py` | Baixa cerca de 2 GB do Comex Stat para `data/raw/` e grava o manifesto | ~1 min (depende da rede) |
| 02 | `02_enviar_s3.py` | Envia os brutos ao lake, byte a byte, e confere cada arquivo | ~30 s se o lake já tem os arquivos; na primeira vez, o envio dos ~2 GB |
| 03 | `03_transformar_carregar.py` | O DuckDB lê do lake, trata e carrega o PostgreSQL | 1 a 6 min |
| 04 | `04_validar.py` | 11 checagens de qualidade e reconciliação | 1 a 10 min |
| | `run_all.py` | 01 → 02 → 03 → 04, parando no primeiro erro | 5 a 20 min |

- **Por que a faixa é larga:** a 03 e a 04 leem os brutos do lake. No caminho B, o MinIO fica atrás do proxy de portas do Docker Desktop, e a vazão oscila com a carga da máquina. No teste com um clone limpo, a 03 levou 6 min e a 04, 10 min. Em execuções anteriores, as duas ficaram perto de 1 min.
- **Se a 03 ou a 04 parar com `Timeout was reached` no lake local:** o DuckDB esgotou as novas tentativas de leitura. Nada fica pela metade, porque cada ano é gravado numa transação. Basta retomar sem baixar de novo: `python pipeline/run_all.py --desde 03`.

Depois, `streamlit run app/streamlit_app.py` abre o painel.

## Captura (Etapa 01)

```bash
python pipeline/01_extrair.py                    # ANO_INICIAL do .env até o último ano publicado
python pipeline/01_extrair.py --anos 2010-2011   # teste rápido
python pipeline/01_extrair.py --so-mestres       # só tabelas auxiliares e totais de conferência
python pipeline/01_extrair.py --force            # rebaixa tudo
```

- **O que baixa:** EXP e IMP por município, as tabelas `NCM_SH`, `UF_MUN`, `PAIS` e `UF`, e os totais de conferência.
- **Onde grava:** em `data/raw/<categoria>/`, com o nome original. O script registra tamanho, SHA-256, ETag e data em `data/manifest/manifest.jsonl`. O histórico de 2010 a 2026 tem cerca de 2 GB.
- **Reexecutar é seguro:** o que não mudou no servidor é pulado, e arquivos revisados pelo MDIC são rebaixados.
- **Último ano:** é detectado lendo o início do arquivo, porque o servidor responde HTTP 200 até para arquivos que não existem. Detalhes em [docs/fontes.md](docs/fontes.md).

**Certificado TLS e `--insecure`.** O servidor do MDIC não envia o certificado intermediário, e por isso o Python falha com `CERTIFICATE_VERIFY_FAILED`. O projeto inclui esse intermediário (`src/comex/certs/`, conferido por SHA-256), e a verificação TLS continua **ligada**.

`--insecure` desliga a verificação. Use só se o MDIC trocar de certificado antes de o arquivo em `src/comex/certs/` ser atualizado (passo a passo em [docs/fontes.md](docs/fontes.md), seção 2.1). Com essa flag, o script emite um aviso e o manifesto registra `tls_verificado: false`.

## Ingestão no lake (Etapa 02)

```bash
python pipeline/02_enviar_s3.py                            # envia tudo o que está no manifesto e confere
python pipeline/02_enviar_s3.py --somente dados_mestres    # envio pequeno (teste de escrita)
python pipeline/02_enviar_s3.py --somente exportacoes --anos 2025-2026
python pipeline/02_enviar_s3.py --listar                   # lista o prefixo com tamanho e sha256
python pipeline/02_enviar_s3.py --comparar-alvos           # lake local x AWS, chave a chave (só leitura)
```

O script mostra o destino antes de começar (`alvo`, endpoint e `s3://bucket/prefixo/`). Ele envia os arquivos de `data/raw/` **byte a byte, com o nome original**, neste layout:

```
s3://natter-estagio/<nome>_comex/
├── exportacoes/ano=2010/EXP_2010_MUN.csv  …  ano=2026/   (partição Hive por ano)
├── importacoes/ano=2010/IMP_2010_MUN.csv  …
├── dados_mestres/NCM_SH.csv, UF_MUN.csv, PAIS.csv, UF.csv
├── conferencia/EXP_TOTAIS_CONFERENCIA_MUN.csv, IMP_TOTAIS_CONFERENCIA_MUN.csv
└── _manifest/manifest.jsonl
```

- **Metadados:** cada objeto leva `sha256`, `source_url` e `downloaded_at`, todos tirados do manifesto, e `ContentType: text/csv`.
- **Conferência antes do envio:** o arquivo local é checado contra o SHA-256 do manifesto. Se algo mudou em `data/raw/` depois do download, o envio falha em vez de publicar bytes diferentes.
- **Manifesto:** só vai para `_manifest/` numa execução completa e sem falhas. Assim, ele sempre descreve exatamente o que está no lake.
- **Conferência no fim:** o script lista o prefixo e confere cada arquivo por tamanho e `sha256`. Ele sai com código 1 se algo divergir.
- **Trava de prefixo:** toda chave é montada por `comex.s3._key()`, que recusa qualquer caminho fora de `<S3_PREFIX>/` (`..`, `/` inicial etc.).

## Modelo relacional (Etapa 03)

Esquema em estrela no PostgreSQL, definido com SQLAlchemy em `src/comex/db/models.py`. Cada coluna está descrita em [docs/dicionario_dados.md](docs/dicionario_dados.md).

```
dim_ncm (co_sh4)        ◄──┐
dim_paises (co_pais)    ◄──┼── fato_exportacoes / fato_importacoes
dim_municipios (co_mun) ◄──┘   PK (ano, mes, co_sh4, co_pais, co_mun)
etl_execucoes (log)            vw_comercio = fatos + nomes das dimensões
```

| Tabela | Grão / chave | Destaques |
|---|---|---|
| `dim_ncm` | SH4 (`co_sh4 CHAR(4)`) | Todos os 1.274 SH4. `produto`, `categoria` e `selecionado` marcam os 7 escolhidos (CHECK de coerência) |
| `dim_municipios` | `co_mun` (código do Comex Stat) | Inclui ND (`9999999`) e EX (`9300000`) |
| `dim_paises` | `co_pais` | `co_pais_isoa3` para o mapa (`ZZZ` nos códigos especiais) |
| `fato_exportacoes`, `fato_importacoes` | ano, mês, SH4, país, município | FKs para as 3 dimensões; CHECKs de ano, mês, `kg_liquido >= 0` e `vl_fob >= 0`; índices `(co_sh4, ano)`, `(co_mun)` e `(co_pais)` |
| `etl_execucoes` | `id` | Status, anos, origem (lake local ou AWS) e linhas de cada carga |

Criar ou conferir o esquema é idempotente: na segunda vez, tudo aparece como "já existia".

```bash
docker compose up -d postgres
python -m comex.db
```

O nome `dim_ncm` foi mantido por exigência do desafio, mas o grão é SH4. Os tipos, a chave natural como PK, a view e o limite do `create_all` estão explicados em [docs/decisoes.md](docs/decisoes.md#modelo-relacional-estrela).

## Transformação (Etapa 03)

O DuckDB lê os CSV brutos **direto do lake** (`s3://natter-estagio/<nome>_comex/`, via httpfs). Ele filtra os 7 SH4 de soja, milho e algodão já na leitura, trata e confere os dados, e deixa em memória as tabelas com os mesmos nomes e colunas do PostgreSQL, prontas para a carga.

```bash
python -m comex.transform                     # 2010 até o último ano do lake; não grava nada
python -m comex.transform --anos 2024-2025 --fluxos exportacoes
```

- **Lê:** `exportacoes/ano=*/`, `importacoes/ano=*/` e `dados_mestres/` (`NCM_SH`, `UF_MUN` e `PAIS`, em latin-1).
- **Produz:** `dim_ncm` (1.274 SH4, 7 selecionados), `dim_municipios`, `dim_paises`, `fato_exportacoes` e `fato_importacoes`.
- **Confere antes da carga:** ano igual à partição, mês de 1 a 12, KG e FOB não negativos, uma UF por município e um nome por SH4. Qualquer problema vira erro com exemplos.
- **Órfãos:** código sem dimensão vira o membro `NÃO IDENTIFICADO (cód. X)`, e o FOB não se perde. Na base real, há 0 órfãos e 0 chaves duplicadas.
- **Credencial:** a do lake vai para um secret temporário do DuckDB, restrito ao prefixo do projeto e nunca logado.
- **Resultado (2010–2026):** US$ 809,18 bi exportados e US$ 9,07 bi importados, em cerca de 1 min no lake local.

Detalhes, medições e a leitura do `NCM_SH.csv`, que tem 3 linhas com aspas soltas: [docs/decisoes.md](docs/decisoes.md#transformação-no-duckdb).

## Carga (Etapa 03)

```bash
python pipeline/03_transformar_carregar.py                   # todos os anos do lake
python pipeline/03_transformar_carregar.py --anos 2025-2026  # só reprocessa esses anos
```

O script roda a transformação acima e grava o resultado no PostgreSQL. No fim, mostra linhas, KG e FOB por fluxo e ano **lidos do próprio banco**, e confere esses números com os do DuckDB. A estratégia de reexecução está em [Comportamento em reexecuções](#comportamento-em-reexecuções).

Detalhes da implementação:

- **Upsert:** linha de dimensão idêntica à do banco não é regravada. O resumo separa as linhas inseridas, atualizadas e inalteradas.
- **Dimensões nunca apagam:** um código que sumiu da tabela mestre continua no banco, porque fatos antigos dependem dele pela FK.
- **Anos fora do pedido não são tocados:** `--anos 2026` só apaga e regrava 2026.
- **Registro da execução:** a linha em `etl_execucoes` é criada como `executando` antes da carga. Por isso, até uma queda do processo deixa rastro.
- **Erro:** a mensagem gravada passa por uma máscara que troca qualquer chave do `.env` por `***`, e diz quais anos já tinham sido gravados.

**Medido (2010–2026, lake local):**
- a primeira carga gravou 1.274 + 5.570 + 281 linhas de dimensões e 221.524 + 10.236 de fatos;
- cada carga levou de 47 s a 2 min, porque a leitura do lake local oscila; a gravação no PostgreSQL ficou em cerca de 25 s;
- a segunda carga deu 0 inserções e 0 atualizações nas dimensões, e cada ano foi apagado e regravado com as mesmas linhas;
- o md5 de todas as tabelas ficou idêntico antes e depois.

## Validação

```bash
python pipeline/04_validar.py                  # todas as checagens, menos a API (1 a 10 min: lê o lake)
python pipeline/04_validar.py --conferir-api   # + 1 número contra a API pública do Comex Stat
python pipeline/04_validar.py --rapido         # só o PostgreSQL (pula 1 e 5)
```

Cada checagem imprime `OK`, `FALHA` ou `PULADA`. O script sai com código 1 se alguma falhar.

| # | Checagem | Resultado medido (2010–2026) |
|---|---|---|
| 1 | **Reconciliação lake × PostgreSQL:** linhas, KG e FOB por fluxo, ano e SH4. O lado do lake é uma agregação independente dos CSV brutos, sem o código da transformação | 238 grupos idênticos; 231.760 linhas no lake e 231.760 no banco |
| 2 | **Sem multiplicação:** linhas e FOB da `vw_comercio` = soma dos dois fatos | 231.760 = 231.760 |
| 3 | **Integridade:** 0 órfãos (cada fato × cada dimensão) | 0 |
| 4 | **Unicidade:** nenhuma chave repetida nos fatos nem nas dimensões | 0 |
| 5 | **Totais oficiais:** base **sem filtro** (todos os SH4) × `*_TOTAIS_CONFERENCIA_MUN.csv`, lido do lake | 34/34 arquivos com linhas, KG e FOB iguais |
| 6a | Soja em grão (1201) é o maior FOB exportado em todo ano | 17/17 anos |
| 6b | Preço médio da soja em grão entre 300 e 700 US$/t | de 344 (2020) a 591 (2022) |
| 6c | Último mês carregado de 1 a 4 meses antes de hoje | 10/2026, 2 meses antes de 12/2026 |
| 6d | Fatos só com os SH4 escolhidos, e a `dim_ncm` marca exatamente esses 7 | 7 SH4 |
| 7 | Última carga em `etl_execucoes` terminou com `sucesso` (a idempotência é testada em `tests/test_load.py`) | sucesso |
| 8 | **Conferência externa** (`--conferir-api`): exportação de soja em grão (1201) em 2023 no banco × API pública `api-comexstat.mdic.gov.br/cities` | US$ 53.244.619.427 e 101.869.890.463 kg nos dois |

A checagem 8 envia à API só o filtro da consulta (fluxo, período e SH4), sem nenhum dado do projeto. Detalhes em [docs/decisoes.md](docs/decisoes.md#validação).

## Comando único

```bash
python pipeline/run_all.py                            # 01 → 02 → 03 → 04, todos os anos
python pipeline/run_all.py --anos 2025-2026           # só esses anos, em todas as etapas
python pipeline/run_all.py --desde 03 --conferir-api  # lake já pronto: recarrega e valida
```

Roda os quatro scripts (01 a 04) em sequência, mostra o tempo de cada um e **para no primeiro que falhar**, com o código de saída dele. `--anos` e `--fluxos` são repassados aos scripts que os aceitam.

## Comportamento em reexecuções

Toda etapa pode rodar de novo sem duplicar nada:

| Etapa | Ao rodar de novo |
|---|---|
| 01 Captura | Pula o arquivo que não mudou no servidor e rebaixa o que o MDIC revisou |
| 02 Ingestão | Pula o objeto que já está no lake com o mesmo `sha256` e tamanho, reenvia o revisado ("atualizado") e nunca apaga nada |
| 03 Carga | Segue a estratégia abaixo |
| 04 Validação | Só lê |
| Painel | Só lê; o cache de 10 min mostra a carga nova em até 10 min, ou ao reiniciar |

Estratégia da carga:

1. `criar_schema()`: `create_all` só cria o que não existe.
2. **Dimensões**: `INSERT ... ON CONFLICT (pk) DO UPDATE SET ...` (upsert via `sqlalchemy.dialects.postgresql.insert`). Reexecutar atualiza nomes, não duplica.
3. **Fatos**: para cada fluxo e cada **ano processado**, numa **única transação** (`with engine.begin() as conn:`):
   - `DELETE FROM fato_x WHERE ano = :ano`
   - `INSERT` do ano inteiro em lotes de 10.000 (`conn.execute(insert(Fato), lote_de_dicts)`. O SQLAlchemy 2.0 usa "insertmanyvalues", que é rápido).
   - Se qualquer passo falhar, rollback: o banco nunca fica com ano pela metade.
4. Registrar a execução em `etl_execucoes` (status `sucesso`/`erro`, linhas, anos).

Resultado: rodar 1x ou 10x dá o mesmo estado; uma revisão do MDIC num ano é refletida na próxima carga desse ano.

## Painel (Etapa 04)

```bash
streamlit run app/streamlit_app.py     # abre em http://localhost:8501
```

O painel lê só o PostgreSQL, com as variáveis `PG_*` do `.env`. Ele não precisa do lake nem de credencial AWS, então é igual nos dois caminhos. Se o banco estiver fora do ar, sem tabelas ou vazio, ele mostra o comando que resolve (`docker compose up -d postgres` ou `python pipeline/run_all.py`), sem erro.

- **Filtros**, na barra lateral, valem para a página inteira:
  - fluxo (exportação, importação ou ambos);
  - produto → categoria;
  - anos e meses;
  - UF → município;
  - botão "Limpar filtros".
- **KPIs:** valor FOB, peso líquido, preço médio (US$/t), número de países e de municípios.
  - A variação é contra o **período anterior equivalente**: os mesmos meses, N anos antes (N = anos selecionados).
  - Se a seleção inclui o ano parcial, a comparação para no mesmo mês: 2026 até outubro × 2025 até outubro.
  - Com "Ambos", há uma linha por fluxo, porque somar exportação e importação não tem significado.

| Aba | Conteúdo |
|---|---|
| Evolução | FOB e peso por ano (uma linha por produto, ou por fluxo com "Ambos") e sazonalidade ano × mês |
| Países | 10 maiores destinos (ou origens) e mapa do FOB por país, em escala logarítmica |
| Municípios | 15 maiores municípios e ranking por UF |
| Exportação × Importação | Os dois fluxos por ano e o saldo por produto. Esta aba ignora o filtro de fluxo |
| Dados | Tabela anual, anual por município ou mensal detalhada, com download em CSV (`;` e vírgula decimal, abre direto no Excel) |

- **Tabelas:** cada gráfico tem "Ver tabela" com os mesmos números.
- **Tema claro/escuro:** a chave "Tema escuro", no topo da barra lateral, troca a página e os gráficos.
  - A escolha fica na URL (`?tema_escuro=true`), então sobrevive a recarregar a página e vai junto num link.
  - "Limpar filtros" não mexe no tema.
  - No escuro, os gráficos usam uma paleta própria, validada para esse fundo, e não o claro invertido.
- **Notas na tela:**
  - município = domicílio fiscal;
  - UF **ND** (não declarada) e **EX** (exterior);
  - ano parcial.
- **Rodapé:** a fonte, a última carga registrada em `etl_execucoes` e os 7 SH4.
- **Desempenho:** toda agregação roda no PostgreSQL, que devolve só o resultado. Cada consulta fica 10 min em cache.
- **Rede e privacidade** (`.streamlit/config.toml`):
  - sem telemetria (`gatherUsageStats = false`);
  - o servidor escuta só em `localhost`; para mostrar na rede, use `--server.address 0.0.0.0`;
  - o menu de desenvolvedor fica escondido.
- **Números conferidos:** sem filtro, US$ 809,2 bi exportados e US$ 9,1 bi importados. Exportação de soja em grão em 2023: US$ 53.244.619.427 e 101.869.890.463 kg. São os mesmos da validação.

O que cada análise mostra e os principais achados: [docs/analises.md](docs/analises.md). Decisões em [docs/decisoes.md](docs/decisoes.md#painel-streamlit).

## Decisões de modelagem

**Princípios:**

1. **O bruto é imutável.** O arquivo baixado vai para o lake byte a byte, com o nome original, sem nenhuma transformação antes.
2. **Toda etapa é idempotente.** Rodar duas vezes leva ao mesmo estado final, sem linhas duplicadas e sem reenviar arquivos iguais.
3. **Códigos com zero à esquerda são texto.** `SH4` (ex.: `0201`) é sempre `CHAR(4)`. Tudo é lido como texto primeiro e só depois convertido.
4. **A granularidade é honesta.** A base municipal é **SH4**, não NCM de 8 dígitos, e nenhuma operação recebe um NCM.
5. **Nenhuma credencial vai para o Git.** Tudo passa pelo `.env` (ignorado), com o `.env.example` (valores fictícios) versionado.
6. **Os números são validados contra a fonte.** As somas no PostgreSQL batem com as somas no DuckDB e com os totais de conferência oficiais.

**Modelo:**

- **`dim_ncm` no grão SH4:** a `NCM_SH.csv` tem uma linha por SH6. A dimensão fica com uma linha por SH4 (`DISTINCT`/`GROUP BY`), e a carga falha se um SH4 tiver mais de um nome, SH2 ou seção.
- **PK natural nos fatos:** `(ano, mes, co_sh4, co_pais, co_mun)`, a chave única da fonte, em vez de um id artificial. Ela é o que torna a carga idempotente.
- **Tipos:**
  - `co_sh4` em `CHAR(4)`;
  - `ano` e `mes` em `SMALLINT`;
  - `kg_liquido` e `vl_fob` em `BIGINT`, inteiros em US$ e kg, como na fonte;
  - CHECKs de faixa e de valores não negativos.
- **Órfãos:** um código sem dimensão vira `NÃO IDENTIFICADO (cód. X)`, em vez de a linha ser descartada. Na base real, há 0.
- **Município = domicílio fiscal:** `CO_MUN` é o município do **domicílio fiscal da empresa** exportadora ou importadora. Não é onde a mercadoria foi produzida nem por onde embarcou.
- **Ano corrente parcial:** o último mês é lido do banco.
  - O painel avisa ("2026 é parcial: dados até outubro").
  - A comparação dos KPIs para no mesmo mês nos dois períodos.
  - A checagem 6c confere que o dado está em dia.

### Produtos analisados (SH4)

O escopo é **o produto agrícola e o complexo soja (grão, farelo, óleo)**.
- **Critério:** um SH4 só entra se **todos** os seus SH6 forem do produto.
- **SH4 misto:** quando o produto divide o código com outras mercadorias, o SH4 fica de fora. Isso evita superestimar valores, e nenhum NCM é atribuído sem evidência.

| SH4 | Produto | Categoria |
|---|---|---|
| 1201 | soja | grão |
| 2304 | soja | farelo |
| 1507 | soja | óleo |
| 1005 | milho | grão |
| 5201 | algodão | pluma |
| 5202 | algodão | desperdícios |
| 5203 | algodão | cardado/penteado |

Ficam de fora:

- os SH4 mistos, como farinha de milho com outros cereais (1102), óleo de algodão com girassol (1512) e semente de algodão com outras oleaginosas (1207). Somam menos de 1% do valor dos incluídos;
- os 58 SH4 têxteis, por serem produto industrializado: de 5204 a 5212 (linhas, fios e tecidos de algodão) e 49 SH4 dos capítulos 54 a 63 em que o algodão é um dos componentes.

A busca dos candidatos, a lista de SH6 de cada SH4 e o FOB de cada exclusão estão em [docs/decisoes.md](docs/decisoes.md#seleção-dos-produtos-sh4). A configuração fica em `src/comex/produtos.py` e é verificada por `tests/test_produtos.py`. Para gerar de novo a evidência a partir da tabela oficial, rode `python -m comex.produtos`.

## Testes e qualidade

```bash
ruff check .            # lint
ruff format --check .   # formatação
pytest                  # 322 testes
```

- **Banco:** os testes que usam o PostgreSQL criam um schema temporário `teste_*` e o apagam no fim. Sem o banco de pé (`docker compose up -d postgres`), eles são pulados, com o aviso.
- **Lake e rede:** são simulados, com um lake falso em memória, CSVs locais e um servidor HTTP em `127.0.0.1`. Os testes não usam o MinIO, a AWS nem a internet.
- **Painel:** `tests/test_app.py` roda o app inteiro via `AppTest`: filtros, KPIs, abas, tema e banco vazio ou fora do ar.
- **Dicionário:** `tests/test_dicionario.py` confere que o [dicionário de dados](docs/dicionario_dados.md) tem todas as tabelas e colunas do modelo.

**Higiene antes da entrega.** Este comando deve voltar vazio (nenhuma chave AWS real no repositório):

```bash
git grep -nE "(AKIA|ASIA)[A-Z0-9]{16}"
```

Um grep mais largo, como `AKIA|aws_secret`, acha só falsos positivos:
- o prefixo `AKIA` citado na documentação e no diagnóstico da credencial;
- as chaves falsas dos testes (`AKIATESTE0001`, `AKIAEXEMPLO`);
- o nome do parâmetro `aws_secret_access_key` do boto3.

## Limitações e próximos passos

- **Escopo dos produtos:**
  - ficaram de fora os SH4 mistos (1102, 1512, 1207) e os 58 SH4 têxteis ([5204 a 5212 e 49 SH4 dos capítulos 54 a 63](docs/decisoes.md#excluídos-têxteis-58-sh4));
  - um próximo passo seria ratear os mistos pela base nacional, que tem NCM de 8 dígitos mas não tem município.
- **Município = domicílio fiscal:** a base não diz onde o produto foi colhido. Uma análise por região produtora precisaria de outra fonte, como a PAM do IBGE.
- **Valores nominais:** o FOB está em dólares correntes, sem correção pela inflação, então comparações longas misturam preço e volume. O peso ajuda a separar os dois.
- **Tema do painel:** a troca de tema usa uma API interna do Streamlit e vale para o processo inteiro. Com o painel só em `localhost`, para um usuário, isso é aceitável.
- **Operação:**
  - não há agendamento: a carga mensal é manual (`run_all.py`) e poderia ir para um cron ou orquestrador;
  - não há CI: um pipeline com um PostgreSQL de serviço rodaria `ruff` e `pytest` a cada push.
