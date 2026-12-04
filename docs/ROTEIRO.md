# Roteiro de execução: Desafio Natter "Do dado bruto à informação"

> **Sobre este arquivo:** plano inicial que usei para guiar o desenvolvimento
> com o Claude Code, fase por fase. Não é a documentação do projeto: as decisões
> finais e os desvios deste plano (com o motivo de cada um) estão em
> docs/decisoes.md e docs/fontes.md.
> O "STATUS ATUAL" abaixo é de 03/12/2026, quando a credencial ainda era
> recusada; a migração para o S3 da Natter foi feita no mesmo dia.

---

## ⚠️ STATUS ATUAL (leia primeiro)

| Fase | Status |
|---|---|
| Fase 1: Setup | ✅ concluída |
| Fase 2: Descoberta e captura (Etapa 01) | ✅ concluída (`data/raw/` + manifesto + `docs/fontes.md`) |
| **Fase 2-B: Lake local compatível com S3** | ⏭️ **próxima** |
| Fase 3 em diante | pendente |

### Bloqueio: credencial AWS da Natter retorna *Invalid*
A chave de acesso fornecida pela Natter para o bucket `natter-estagio` **está sendo recusada como inválida**. Até a Natter resolver:

1. **Não tente "consertar" a credencial**, gerar outra ou mexer em `~/.aws`. Isso depende da Natter.
2. **Nunca imprima, logue ou commite** valores de `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` ou `AWS_SESSION_TOKEN`, nem mesmo em mensagens de erro ou testes.
3. **Desenvolva tudo contra um lake local compatível com S3** (Fase 2-B): mesmo nome de bucket (`natter-estagio`), mesmo prefixo (`<nome>_comex/`), mesmo layout de chaves. O código de `boto3` e de leitura `s3://` do DuckDB é **o mesmo**. Só muda o destino, escolhido por uma variável (`LAKE_TARGET=local|natter`).
4. Quando a credencial funcionar, executar a **Fase 11** (migração): trocar `LAKE_TARGET=natter`, reenviar os arquivos brutos e reprocessar lendo do S3 real. Nenhum código novo deve ser necessário.
5. Registrar o contratempo e o contorno no README (seção "Contratempo da credencial AWS").

---

## 0. Visão geral e decisões que guiam tudo

### Fluxo
```
Comex Stat (CSV) ──► Python (download local + manifesto) ──► S3 natter-estagio/<nome>_comex/ (bruto, imutável)
                                                              (agora: lake local compatível com S3; depois: AWS da Natter)
                                                                   │
                                     DuckDB (lê direto do S3, trata e filtra soja/milho/algodão)
                                                                   │
                                     PostgreSQL local (SQLAlchemy: DDL, carga, consultas)
                                                                   │
                                                              Streamlit
```

### Princípios (escreva-os também no README, seção "Decisões")
1. **Bruto é imutável.** O arquivo baixado vai para o S3 byte a byte, com o nome original. Nenhuma transformação antes do S3.
2. **Toda etapa é idempotente.** Rodar duas vezes gera o mesmo estado final (sem duplicar linhas, sem reenviar arquivo igual).
3. **Códigos são texto quando têm zero à esquerda.** `SH4` (ex.: `0201`) sempre `CHAR(4)`. Leia tudo como `VARCHAR` primeiro e só depois converta.
4. **Granularidade honesta.** A base municipal é **SH4**, não NCM de 8 dígitos. Nunca atribuir NCM a uma operação. `dim_ncm` fica na granularidade SH4.
5. **Nada de credencial no Git.** Tudo via `.env` (ignorado) + `.env.example` (versionado, com valores fictícios).
6. **Validar números contra a fonte.** Somas no Postgres = somas no DuckDB = totais de conferência oficiais.

### Fatos verificados sobre a fonte (dez/2026)
| Item | Valor |
|---|---|
| Exportação municipal por ano | `https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun/EXP_{ANO}_MUN.csv` |
| Importação municipal por ano | `https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun/IMP_{ANO}_MUN.csv` |
| Totais de conferência | `.../comexstat-bd/mun/EXP_TOTAIS_CONFERENCIA_MUN.csv` e `IMP_TOTAIS_CONFERENCIA_MUN.csv` |
| Arquivo completo (alternativa) | `.../comexstat-bd/mun/EXP_COMPLETA_MUN.zip` / `IMP_COMPLETA_MUN.zip` |
| Tabela SH | `https://balanca.mdic.gov.br/balanca/bd/tabelas/NCM_SH.csv` |
| Municípios | `https://balanca.mdic.gov.br/balanca/bd/tabelas/UF_MUN.csv` |
| Países | `https://balanca.mdic.gov.br/balanca/bd/tabelas/PAIS.csv` |
| UFs (opcional) | `https://balanca.mdic.gov.br/balanca/bd/tabelas/UF.csv` |
| Colunas EXP/IMP MUN | `CO_ANO;CO_MES;SH4;CO_PAIS;SG_UF_MUN;CO_MUN;KG_LIQUIDO;VL_FOB` |
| Separador | `;` com cabeçalho na 1ª linha |
| Encoding das tabelas auxiliares | Historicamente **ISO-8859-1 (latin-1)**. Confirme na exploração |
| Anos disponíveis | 1997 a 2026 (2026 é **parcial** e atualizado mensalmente) |

> O domínio antigo `balanca.economia.gov.br` aparece em muitos códigos na internet. Use `balanca.mdic.gov.br`.

**Atenção à semântica:** `CO_MUN` é o município do **domicílio fiscal da empresa** exportadora/importadora, não onde a mercadoria foi produzida nem por onde embarcou. Isso precisa aparecer no README e no Streamlit, porque explica, por exemplo, municípios com trading companies aparecendo como grandes "exportadores de soja".

---

## Fase 1: Setup do projeto ✅ CONCLUÍDA
> Os ajustes de `.env.example`, `docker-compose.yml` e `config.py` necessários para o lake local estão na **Fase 2-B**. Não refazer esta fase.

### 1.1 Pré-requisitos na máquina
- Python 3.11 ou 3.12
- Git + conta no GitHub (opcional: GitHub CLI `gh`)
- Docker Desktop (para o PostgreSQL). Alternativa: PostgreSQL instalado nativamente
- AWS CLI v2 (para testar credenciais; o código usará `boto3`)
- Credenciais AWS fornecidas pela Natter para o bucket `natter-estagio`

### 1.2 Estrutura do repositório
```
natter-comex/
├── README.md
├── .gitignore
├── .env.example
├── docker-compose.yml
├── requirements.txt
├── pyproject.toml              # opcional (ruff/pytest config)
├── src/
│   └── comex/
│       ├── __init__.py
│       ├── config.py           # lê .env, define constantes e caminhos
│       ├── fontes.py           # URLs e nomes de arquivos do Comex Stat
│       ├── produtos.py         # mapeamento SH4 -> produto (soja/milho/algodão)
│       ├── extract.py          # download com retry, manifesto e hash
│       ├── s3.py               # upload/listagem no S3 com trava de prefixo
│       ├── transform.py        # SQL DuckDB (leitura do S3, limpeza, filtro)
│       ├── db/
│       │   ├── __init__.py
│       │   ├── engine.py       # create_engine a partir do .env
│       │   └── models.py       # tabelas SQLAlchemy (dims, fatos, log)
│       ├── load.py             # carga idempotente no Postgres
│       └── quality.py          # checagens de consistência
├── pipeline/
│   ├── 01_extrair.py
│   ├── 02_enviar_s3.py
│   ├── 03_transformar_carregar.py
│   ├── 04_validar.py
│   └── run_all.py              # orquestra 01→04 com argumentos
├── app/
│   └── streamlit_app.py
├── docs/
│   ├── ROTEIRO.md              # este arquivo
│   ├── fontes.md               # o que foi descoberto na Etapa 01
│   ├── decisoes.md             # modelagem, códigos SH4, reexecução
│   └── dicionario_dados.md     # colunas e tipos de cada tabela
├── tests/
│   ├── test_produtos.py
│   └── test_quality.py
└── data/                       # IGNORADO no git
    ├── raw/
    └── manifest/
```

### 1.3 Arquivos-base
**`requirements.txt`**
```
requests>=2.32
tenacity>=8.2
boto3>=1.34
python-dotenv>=1.0
duckdb>=1.1
pandas>=2.2
pyarrow>=15
SQLAlchemy>=2.0
psycopg2-binary>=2.9
streamlit>=1.38
plotly>=5.22
pytest>=8
ruff>=0.5
```

**`.gitignore`** (mínimo)
```
.env
.venv/
__pycache__/
data/
*.duckdb
*.duckdb.wal
.streamlit/secrets.toml
.ipynb_checkpoints/
```

**`.env.example`**
```
# AWS (fornecidas pela Natter, NUNCA commitar o .env real)
AWS_ACCESS_KEY_ID=coloque_aqui
AWS_SECRET_ACCESS_KEY=coloque_aqui
AWS_DEFAULT_REGION=us-east-1        # confirmar com a Natter
S3_BUCKET=natter-estagio
S3_PREFIX=seunome_comex             # <seu-primeiro-nome>_comex, sem barra final

# Comex Stat
ANO_INICIAL=2010
ANO_FINAL=                           # vazio = detectar automaticamente

# PostgreSQL local
PG_HOST=localhost
PG_PORT=5432
PG_DB=comex
PG_USER=comex
PG_PASSWORD=comex_local
```

**`docker-compose.yml`**
```yaml
services:
  postgres:
    image: postgres:16
    container_name: comex_postgres
    environment:
      POSTGRES_DB: ${PG_DB}
      POSTGRES_USER: ${PG_USER}
      POSTGRES_PASSWORD: ${PG_PASSWORD}
    ports:
      - "${PG_PORT}:5432"
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${PG_USER} -d ${PG_DB}"]
      interval: 5s
      retries: 10
volumes:
  pgdata:
```
> Se a porta 5432 já estiver ocupada, use `PG_PORT=5433` no `.env`.

### 1.4 Comandos
```bash
git init && git branch -M main
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env    # e preencha
docker compose up -d
docker compose ps       # deve mostrar "healthy"
aws sts get-caller-identity   # testa credenciais
aws s3 ls s3://natter-estagio/ # pode falhar se só houver permissão no prefixo; tudo bem
```

### 1.5 `src/comex/config.py`
- Carrega `.env` com `python-dotenv`.
- Expõe `S3_BUCKET`, `S3_PREFIX` (valida: termina em `_comex`, sem `/`), `ANO_INICIAL`, `ANO_FINAL`, `PG_URL = f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"`, `DATA_DIR = Path("data")`.
- Falha cedo com mensagem clara se faltar variável obrigatória.

**Critério de pronto:** venv ok, Postgres "healthy", credencial AWS respondendo, primeiro commit feito.
**Commit:** `chore: estrutura inicial do projeto, docker-compose e configuração`

### 1.6 Repositório no GitHub (já agora, para o histórico ser incremental)
```bash
gh repo create natter-comex --private --source=. --push
# ou crie pelo site e: git remote add origin <url> && git push -u origin main
```
Antes de qualquer push: `git status` e confirme que `.env` **não** aparece.

---

## Fase 2 (Etapa 01): Descoberta e captura ✅ CONCLUÍDA
> Mantida aqui como referência. Antes da Fase 2-B, apenas confira que `data/raw/` e `data/manifest/manifest.jsonl` existem e estão completos.

### 2.1 Exploração manual (documentar em `docs/fontes.md`)
Baixe para `data/explore/` **um** ano pequeno (ex.: `EXP_2010_MUN.csv`) e as 3 tabelas auxiliares. Com DuckDB no Python ou CLI, responda e anote em `docs/fontes.md`:

```sql
-- 1. Layout real e tipos detectados
DESCRIBE SELECT * FROM read_csv('data/explore/EXP_2010_MUN.csv', delim=';', header=true);
-- 2. Amostra (repare se há aspas e zeros à esquerda)
SELECT * FROM read_csv('data/explore/EXP_2010_MUN.csv', delim=';', header=true, all_varchar=true) LIMIT 10;
-- 3. A chave natural é única?
SELECT CO_ANO, CO_MES, SH4, CO_PAIS, CO_MUN, count(*) c
FROM read_csv('data/explore/EXP_2010_MUN.csv', delim=';', header=true, all_varchar=true)
GROUP BY ALL HAVING c > 1 LIMIT 10;
-- 4. Um CO_MUN pode ter mais de uma SG_UF_MUN?
SELECT CO_MUN, count(DISTINCT SG_UF_MUN) FROM read_csv(...) GROUP BY 1 HAVING count(DISTINCT SG_UF_MUN) > 1;
-- 5. Tamanho dos códigos (SH4 tem sempre 4 chars? CO_PAIS tem zeros à esquerda?)
SELECT length(SH4), count(*) FROM read_csv(..., all_varchar=true) GROUP BY 1;
-- 6. Valores negativos/nulos?
SELECT count(*) FILTER (WHERE TRY_CAST(VL_FOB AS BIGINT) IS NULL OR TRY_CAST(VL_FOB AS BIGINT) < 0) FROM read_csv(...);
```
Para as tabelas auxiliares, registre: **cabeçalho exato**, encoding (tente `utf-8`; se aparecer `�` em nomes como "São Paulo", é `latin-1`), número de linhas e chave primária candidata.

Cabeçalhos esperados (confirmar):
- `NCM_SH.csv`: `CO_SH6, NO_SH6_POR, NO_SH6_ESP, NO_SH6_ING, CO_SH4, NO_SH4_POR, NO_SH4_ESP, NO_SH4_ING, CO_SH2, NO_SH2_POR, ..., CO_NCM_SECROM, NO_SEC_POR, ...`
  → **uma linha por SH6**, ou seja, o mesmo SH4 se repete várias vezes. **Esta é a armadilha que multiplica valores**: fazer `JOIN` dos fatos com o `NCM_SH.csv` cru duplica o FOB. A `dim_ncm` deve ser `DISTINCT` em SH4.
- `UF_MUN.csv`: `CO_MUN_GEO, NO_MUN, NO_MUN_MIN, SG_UF`.
- `PAIS.csv`: `CO_PAIS, CO_PAIS_ISON3, CO_PAIS_ISOA3, NO_PAIS, NO_PAIS_ING, NO_PAIS_ESP`.

Checagens de relacionamento a registrar:
- Todo `CO_MUN` dos fatos existe em `UF_MUN.CO_MUN_GEO`? (Não presuma que é idêntico ao código IBGE; **meça**. Liste os órfãos, se houver.)
- Todo `CO_PAIS` dos fatos existe em `PAIS.CO_PAIS`?
- Todo `SH4` dos fatos existe em `NCM_SH.CO_SH4`?

### 2.2 `src/comex/fontes.py`
```python
BASE_MUN = "https://balanca.mdic.gov.br/balanca/bd/comexstat-bd/mun"
BASE_TAB = "https://balanca.mdic.gov.br/balanca/bd/tabelas"
FLUXOS = {"exportacoes": "EXP", "importacoes": "IMP"}
def url_mun(fluxo: str, ano: int) -> str: return f"{BASE_MUN}/{FLUXOS[fluxo]}_{ano}_MUN.csv"
TABELAS_MESTRES = ["NCM_SH.csv", "UF_MUN.csv", "PAIS.csv", "UF.csv"]
CONFERENCIA = ["EXP_TOTAIS_CONFERENCIA_MUN.csv", "IMP_TOTAIS_CONFERENCIA_MUN.csv"]
```

### 2.3 `src/comex/extract.py`: requisitos do download
- `requests.Session` com `User-Agent` identificável e `timeout=(10, 300)`.
- **Streaming** (`stream=True`, `iter_content(1024*1024)`) para não carregar o arquivo em memória.
- Escrever em `arquivo.part` e só renomear para o nome final quando terminar (evita arquivo corrompido em queda de rede).
- **Retry com backoff** (`tenacity`: 5 tentativas, exponencial) para erros de rede e HTTP 5xx; **não** repetir em 404.
- SSL: manter `verify=True`. Se o servidor der erro de certificado, **não** desligar silenciosamente; criar flag explícita `--insecure` documentada no README e logar um aviso.
- Calcular **SHA-256** e tamanho de cada arquivo.
- **Manifesto** em `data/manifest/manifest.jsonl` (uma linha por arquivo): `fluxo, ano, url, arquivo_local, bytes, sha256, http_last_modified, baixado_em`.
- **Detecção do ano final**: se `ANO_FINAL` vazio, tentar `HEAD` do ano corrente; se 404, ano anterior. Logar "último ano disponível: 2026 (parcial)".
- **Política de reexecução**:
  - Arquivo local existe e o `HEAD` retorna mesmo `Content-Length`/`Last-Modified` → pula.
  - Ano corrente e ano anterior → **sempre rebaixar** (o MDIC revisa dados recentes).
  - `--force` rebaixa tudo.
- Destino local: `data/raw/exportacoes/EXP_2010_MUN.csv`, `data/raw/importacoes/...`, `data/raw/dados_mestres/NCM_SH.csv`, `data/raw/conferencia/...`.

### 2.4 `pipeline/01_extrair.py`
CLI com `argparse`: `--anos 2010-2026`, `--fluxos exportacoes importacoes`, `--force`, `--so-mestres`. Ao final imprime resumo (arquivos baixados/pulados/falhos, total em MB).

### 2.5 Testes rápidos
- `pytest` para `url_mun()` e para o parser de `--anos`.
- Rodar `python pipeline/01_extrair.py --anos 2010-2011` antes do histórico completo.

**Critério de pronto:** `data/raw` com EXP e IMP de 2010 até o último ano, 4 tabelas mestres, 2 arquivos de conferência, manifesto preenchido, `docs/fontes.md` escrito.
**Commits:** `docs: documenta fontes e layout do Comex Stat` → `feat(extract): download idempotente com retry, hash e manifesto`

---

## Fase 2-B: Lake local compatível com S3 (contorno da credencial inválida) ⏭️ PRÓXIMA

**Objetivo:** ter um endpoint S3 rodando na máquina para que as Fases 3 a 10 sejam feitas com o código definitivo, e a troca para a AWS da Natter seja só configuração.

### 2B.1 Diagnóstico da credencial (registro, não conserto)
Criar `pipeline/00_testar_credencial.py`:
- Usa `boto3.client("sts").get_caller_identity()` com as credenciais do alvo `natter`.
- Em caso de erro, imprime **apenas** o código (`InvalidClientTokenId`, `InvalidAccessKeyId`, `SignatureDoesNotMatch`, `ExpiredToken` etc.), a região usada, se `AWS_SESSION_TOKEN` está definido (sim/não) e os **4 primeiros caracteres** do access key ID (`AKIA` = chave permanente, `ASIA` = temporária, que exige session token). **Nunca** o valor completo.
- Sai com código 1 em caso de falha.
- Rodar uma vez e anotar o resultado em `docs/decisoes.md` (seção "Contratempo da credencial"). É esse texto que vai para a Natter.

### 2B.2 Serviço S3 local no `docker-compose.yml`
O MinIO oficial deixou de publicar imagem Docker gratuita (out/2025) e o repositório comunitário foi arquivado (fev/2026). Usar a imagem gratuita mantida pela Chainguard:

```yaml
  lake:
    image: cgr.dev/chainguard/minio:latest
    container_name: comex_lake
    command: ["server", "/data", "--console-address", ":9001"]
    environment:
      MINIO_ROOT_USER: ${LOCAL_S3_ACCESS_KEY}
      MINIO_ROOT_PASSWORD: ${LOCAL_S3_SECRET_KEY}
    ports:
      - "9000:9000"   # API S3
      - "9001:9001"   # console web
    volumes:
      - lakedata:/data
```
E adicionar `lakedata:` em `volumes:`.

Notas para a implementação:
- Antes, confirmar o entrypoint da imagem: `docker run --rm cgr.dev/chainguard/minio:latest --help`. Se o entrypoint já for `minio`, o `command` acima está certo. Se não, ajustar para `["minio", "server", ...]`.
- Imagens Chainguard costumam não ter shell/curl. **Não** colocar healthcheck com `curl`; a espera pelo serviço é feita em Python (2B.4).
- Se a imagem não puder ser baixada, plano B: pasta local com o mesmo layout (ver 2B.7).

### 2B.3 Variáveis novas no `.env.example` (e no `.env`)
```
# Para onde o lake aponta: local (MinIO na máquina) | natter (AWS real)
LAKE_TARGET=local

# Lake local (valores de desenvolvimento, podem ficar no .env.example)
LOCAL_S3_ENDPOINT=http://localhost:9000
LOCAL_S3_ACCESS_KEY=minioadmin_local
LOCAL_S3_SECRET_KEY=minioadmin_local_123
LOCAL_S3_REGION=us-east-1

# AWS da Natter (credencial atualmente INVÁLIDA; manter preenchida no .env, nunca commitar)
AWS_ACCESS_KEY_ID=coloque_aqui
AWS_SECRET_ACCESS_KEY=coloque_aqui
AWS_SESSION_TOKEN=                  # só se a chave começar com ASIA
AWS_DEFAULT_REGION=us-east-1        # confirmar com a Natter

S3_BUCKET=natter-estagio            # mesmo nome nos dois alvos
S3_PREFIX=seunome_comex
```

### 2B.4 `src/comex/config.py` e `src/comex/s3.py`: um único ponto de troca
Em `config.py`, uma função `s3_settings()` que devolve um dataclass `S3Settings(endpoint_url, access_key, secret_key, session_token, region, is_local)`:
- `LAKE_TARGET=local` → valores `LOCAL_S3_*`, `endpoint_url` preenchido.
- `LAKE_TARGET=natter` → valores `AWS_*`, `endpoint_url=None` (AWS padrão).
- Qualquer outro valor → erro claro.
- `__repr__` do dataclass **mascara** chaves (`****`).

Em `s3.py`:
- `get_client()` cria `boto3.client("s3", endpoint_url=..., aws_access_key_id=..., aws_secret_access_key=..., aws_session_token=..., region_name=...)` a partir de `s3_settings()`. Para o alvo local, usar `config=botocore.config.Config(s3={"addressing_style": "path"})`.
- `garantir_bucket()`: **só quando `is_local`**, cria `natter-estagio` se não existir. **Nunca** chamar `create_bucket` contra a AWS real (lançar exceção se tentado).
- `aguardar_lake(timeout=30)`: tenta `list_buckets` com retry até o MinIO responder.
- A trava de prefixo da Fase 3 continua valendo nos dois alvos.
- Todo log do pipeline mostra `alvo=local` ou `alvo=natter` no início, para nunca haver dúvida de onde os dados estão.

### 2B.5 Script de preparação
`pipeline/00_preparar_lake.py`: `docker compose up -d lake` deve ter sido rodado antes. O script aguarda o lake, cria o bucket (local) e imprime `endpoint`, `bucket`, `prefixo`.

### 2B.6 Critério de pronto
- `docker compose ps` mostra `comex_lake` rodando.
- Console em `http://localhost:9001` abre com o usuário local e mostra o bucket `natter-estagio`.
- `00_testar_credencial.py` documentou o erro da chave da Natter sem expor segredos.

**Commits:** `chore(infra): lake local compatível com S3 via docker-compose` → `feat(s3): seleção de alvo local/natter por LAKE_TARGET` → `docs: registra contratempo da credencial AWS`

### 2B.7 Plano B (só se o container não funcionar)
`LAKE_TARGET=pasta`: escrever em `lake/natter-estagio/<prefixo>/...` (gitignored) com o mesmo layout; o DuckDB lê caminhos locais. A migração final passa a ser `aws s3 sync lake/natter-estagio/<prefixo>/ s3://natter-estagio/<prefixo>/`. Desvantagem: o caminho `boto3`/`s3://` só é exercitado no final. Por isso é o plano B.

---

## Fase 3 (Etapa 02): Ingestão no Data Lake (S3)
> Executar com `LAKE_TARGET=local`. Todo o código deve usar `get_client()` da Fase 2-B. Nada de `boto3.client("s3")` direto em outros arquivos.

### 3.1 Layout no bucket
```
s3://natter-estagio/<nome>_comex/
├── exportacoes/ano=2010/EXP_2010_MUN.csv
├── exportacoes/ano=2011/EXP_2011_MUN.csv
├── ...
├── importacoes/ano=2010/IMP_2010_MUN.csv
├── dados_mestres/NCM_SH.csv
├── dados_mestres/UF_MUN.csv
├── dados_mestres/PAIS.csv
├── dados_mestres/UF.csv
├── conferencia/EXP_TOTAIS_CONFERENCIA_MUN.csv
├── conferencia/IMP_TOTAIS_CONFERENCIA_MUN.csv
└── _manifest/manifest.jsonl
```
Partição `ano=YYYY/` (estilo Hive) facilita leitura seletiva no DuckDB e deixa claro o conteúdo, mantendo o nome original do arquivo.

### 3.2 `src/comex/s3.py`: requisitos
- `boto3.client("s3")` usando a cadeia padrão de credenciais (variáveis do `.env`).
- **Trava de segurança**: função `_key(rel_path)` que monta `f"{S3_PREFIX}/{rel_path}"` e faz `assert key.startswith(f"{S3_PREFIX}/")`. Nenhuma operação fora do prefixo, nem `delete`.
- Upload com `upload_file` + `TransferConfig(multipart_threshold=64MB)`.
- **Metadados no objeto**: `sha256`, `source_url`, `downloaded_at` (via `ExtraArgs={"Metadata": {...}, "ContentType": "text/csv"}`).
- **Idempotência**: antes de enviar, `head_object`; se o `Metadata["sha256"]` for igual ao local, pula. Se diferente (dado revisado), sobrescreve e loga "atualizado".
- Ao final, enviar o `manifest.jsonl` para `_manifest/`.
- Função `listar(prefixo_relativo)` com paginação (`list_objects_v2` paginator) para conferência.

### 3.3 `pipeline/02_enviar_s3.py`
Lê o manifesto local, envia tudo, imprime tabela "enviado / pulado / atualizado" e depois lista o S3 para confirmar contagem e tamanhos.

### 3.4 Verificação manual
Lake local (o AWS CLI funciona com o MinIO passando o endpoint e as credenciais locais):
```bash
AWS_ACCESS_KEY_ID=<LOCAL_S3_ACCESS_KEY> AWS_SECRET_ACCESS_KEY=<LOCAL_S3_SECRET_KEY> \
aws --endpoint-url http://localhost:9000 s3 ls s3://natter-estagio/<nome>_comex/ --recursive --human-readable --summarize
```
Ou pelo console em `http://localhost:9001`. Na AWS real (Fase 11), o mesmo comando sem `--endpoint-url`.

Melhor ainda: `pipeline/02_enviar_s3.py --listar` imprime a listagem usando `get_client()`, igual nos dois alvos.

**Critério de pronto (no lake local):** contagem de objetos = contagem do manifesto; metadado `sha256` presente em cada objeto; rodar o script de novo resulta em 100% "pulado".
**Commit:** `feat(s3): ingestão idempotente no data lake com metadados e trava de prefixo`

---

## Fase 4 (Etapa 03, parte A): Seleção dos produtos (SH4)

Esta é a parte que o avaliador mais vai olhar. Faça antes de escrever o ETL.

### 4.1 Como escolher
1. No `NCM_SH.csv`, liste todos os SH6 e SH4 cujos nomes contêm `soja`, `milho` ou `algod`.
2. Para cada SH4 candidato, liste **todos os SH6 filhos**. Classifique:
   - **Puro**: todos os SH6 do SH4 são do produto → **incluir**.
   - **Misto**: o SH4 agrega outros produtos (ex.: "outros óleos vegetais") → **excluir**, porque não há como separar a parte do produto na base municipal sem inventar NCM.
3. Registre tudo em `docs/decisoes.md` com a tabela de SH6 como evidência.

### 4.2 Proposta inicial (confirmar descrições contra o `NCM_SH.csv`)
| SH4 | Descrição resumida | Produto | Categoria | Decisão |
|---|---|---|---|---|
| 1201 | Soja, mesmo triturada | soja | grão | **incluir** |
| 1507 | Óleo de soja e suas frações | soja | óleo | **incluir** |
| 2304 | Tortas/resíduos da extração do óleo de soja (farelo) | soja | farelo | **incluir** |
| 1005 | Milho | milho | grão | **incluir** |
| 5201 | Algodão não cardado nem penteado (pluma) | algodão | pluma | **incluir** |
| 5202 | Desperdícios de algodão | algodão | desperdícios | **incluir** |
| 5203 | Algodão cardado ou penteado | algodão | cardado/penteado | **incluir** |
| 1208 | Farinhas de sementes oleaginosas (inclui 1208.10 de soja) | – | – | excluir (misto) |
| 1102 / 1103 / 1104 | Farinhas, grumos, grãos trabalhados de cereais (inclui milho) | – | – | excluir (misto) |
| 1108 | Amidos (inclui amido de milho) | – | – | excluir (misto) |
| 1515 | Outros óleos vegetais (inclui óleo de milho) | – | – | excluir (misto) |
| 2302 / 2306 | Farelos e tortas diversos (inclui milho e algodão) | – | – | excluir (misto) |
| 1207 | Outras sementes oleaginosas (inclui semente de algodão) | – | – | excluir (misto) |
| 1404 | Produtos vegetais n.e. (inclui línteres de algodão) | – | – | excluir (misto) |
| 5204–5212 | Linhas, fios e tecidos de algodão | – | – | excluir (produto têxtil industrializado, fora do foco agro). Pode virar opção futura |

> Decisão a explicitar no README: o escopo é **o produto agrícola e o complexo soja (grão, farelo, óleo)**. Tudo que é SH4 misto fica fora para não superestimar valores. Isso atende "não atribua NCM específico sem evidência".

### 4.3 `src/comex/produtos.py`
```python
PRODUTOS_SH4 = {
    "1201": {"produto": "soja",    "categoria": "grão",        "palavra_chave": "soja"},
    "1507": {"produto": "soja",    "categoria": "óleo",        "palavra_chave": "soja"},
    "2304": {"produto": "soja",    "categoria": "farelo",      "palavra_chave": "soja"},
    "1005": {"produto": "milho",   "categoria": "grão",        "palavra_chave": "milho"},
    "5201": {"produto": "algodão", "categoria": "pluma",       "palavra_chave": "algod"},
    "5202": {"produto": "algodão", "categoria": "desperdícios","palavra_chave": "algod"},
    "5203": {"produto": "algodão", "categoria": "cardado/penteado", "palavra_chave": "algod"},
}
```
**Teste obrigatório** (`tests/test_produtos.py`): ler o `NCM_SH.csv` e afirmar que (a) cada SH4 existe e (b) `NO_SH4_POR` contém a `palavra_chave` (case-insensitive, sem acento). Assim a escolha tem evidência automatizada.

**Commit:** `docs: seleção e justificativa dos códigos SH4 de soja, milho e algodão`

---

## Fase 5 (Etapa 03, parte B): Modelo relacional no PostgreSQL via SQLAlchemy

### 5.1 Modelo (estrela simples)
```
dim_ncm (co_sh4 PK) ◄──┐
dim_paises (co_pais PK) ◄──┼── fato_exportacoes (PK: ano, mes, co_sh4, co_pais, co_mun)
dim_municipios (co_mun PK) ◄──┘   fato_importacoes (mesma estrutura)
etl_execucoes (log)
```

### 5.2 `src/comex/db/models.py` (SQLAlchemy 2.0, `DeclarativeBase`)

**dim_ncm**: granularidade SH4, fonte `NCM_SH.csv` deduplicado
| coluna | tipo | obs |
|---|---|---|
| co_sh4 | CHAR(4) PK | com zero à esquerda |
| no_sh4_por | TEXT NOT NULL | |
| no_sh4_ing | TEXT | |
| co_sh2 | CHAR(2) | |
| no_sh2_por | TEXT | |
| co_secao | VARCHAR(5) | `CO_NCM_SECROM` (romano) |
| no_secao_por | TEXT | |
| produto | VARCHAR(20) NULL | soja/milho/algodão ou NULL |
| categoria | VARCHAR(30) NULL | grão/óleo/farelo/pluma... |
| selecionado | BOOLEAN NOT NULL DEFAULT false | |

Carregar **todos** os SH4 (~1.200 linhas), não só os 7 escolhidos: a dimensão fica completa e o filtro do desafio vira atributo (`selecionado`). Documentar que o nome `dim_ncm` foi mantido por exigência do desafio, mas o grão é SH4.

**dim_municipios**: fonte `UF_MUN.csv`
| coluna | tipo |
|---|---|
| co_mun | INTEGER PK (`CO_MUN_GEO`) |
| no_mun | TEXT NOT NULL |
| no_mun_min | TEXT |
| sg_uf | CHAR(2) NOT NULL |

**dim_paises**: fonte `PAIS.csv`
| coluna | tipo |
|---|---|
| co_pais | INTEGER PK |
| co_pais_isoa3 | CHAR(3) (útil para mapa) |
| co_pais_ison3 | VARCHAR(3) |
| no_pais | TEXT NOT NULL |
| no_pais_ing | TEXT |

**fato_exportacoes / fato_importacoes** (mesma estrutura; usar um mixin/função fábrica)
| coluna | tipo | regra |
|---|---|---|
| ano | SMALLINT NOT NULL | CHECK ano >= 1997 |
| mes | SMALLINT NOT NULL | CHECK mes BETWEEN 1 AND 12 |
| co_sh4 | CHAR(4) NOT NULL FK → dim_ncm | |
| co_pais | INTEGER NOT NULL FK → dim_paises | |
| co_mun | INTEGER NOT NULL FK → dim_municipios | |
| sg_uf_mun | CHAR(2) NOT NULL | redundante, mas é o que vem na fonte |
| kg_liquido | BIGINT NOT NULL | CHECK >= 0 |
| vl_fob | BIGINT NOT NULL | CHECK >= 0, US$ (valores inteiros na fonte; se a exploração mostrar decimais, trocar para NUMERIC(18,2)) |
| carregado_em | TIMESTAMPTZ NOT NULL DEFAULT now() | |
| **PK** | (ano, mes, co_sh4, co_pais, co_mun) | garante o grão; se a exploração 2.1 mostrar que `sg_uf_mun` varia para o mesmo `co_mun`, incluí-lo na PK |

Índices: `(co_sh4, ano)`, `(co_mun)`, `(co_pais)`.

**etl_execucoes**: `id SERIAL PK, iniciado_em, finalizado_em, status, anos TEXT, linhas_exp INT, linhas_imp INT, mensagem TEXT`.

**View** (criar via `sqlalchemy.text` no mesmo script de DDL) para facilitar o Streamlit:
```sql
CREATE OR REPLACE VIEW vw_comercio AS
SELECT 'Exportação' AS fluxo, f.*, n.produto, n.categoria, n.no_sh4_por,
       m.no_mun, m.sg_uf, p.no_pais, p.co_pais_isoa3
FROM fato_exportacoes f
JOIN dim_ncm n USING (co_sh4) JOIN dim_municipios m USING (co_mun) JOIN dim_paises p USING (co_pais)
UNION ALL
SELECT 'Importação', f.*, n.produto, n.categoria, n.no_sh4_por,
       m.no_mun, m.sg_uf, p.no_pais, p.co_pais_isoa3
FROM fato_importacoes f
JOIN dim_ncm n USING (co_sh4) JOIN dim_municipios m USING (co_mun) JOIN dim_paises p USING (co_pais);
```
(Todos os JOINs são 1:N com dimensões de chave única, então **não multiplicam** valores.)

### 5.3 `src/comex/db/engine.py`
`create_engine(PG_URL, pool_pre_ping=True, future=True)` + função `criar_schema()` que faz `Base.metadata.create_all(engine)` e cria a view.

**Commit:** `feat(db): modelo relacional com SQLAlchemy (dimensões, fatos, log e view)`

---

## Fase 6 (Etapa 03, parte C): Transformação com DuckDB lendo do S3

### 6.1 Conexão DuckDB ao S3 (`src/comex/transform.py`)
O secret é montado a partir de `s3_settings()` (Fase 2-B), então funciona igual para o lake local e para a AWS:
```python
s = s3_settings()
con = duckdb.connect()            # em memória
con.execute("INSTALL httpfs; LOAD httpfs;")
partes = [
    "TYPE s3",
    f"KEY_ID '{s.access_key}'",
    f"SECRET '{s.secret_key}'",
    f"REGION '{s.region}'",
]
if s.session_token:
    partes.append(f"SESSION_TOKEN '{s.session_token}'")
if s.is_local:
    host = s.endpoint_url.removeprefix("http://").removeprefix("https://")
    partes += [f"ENDPOINT '{host}'", "URL_STYLE 'path'", "USE_SSL false"]
con.execute(f"CREATE OR REPLACE SECRET lake ({', '.join(partes)});")
```
> Nunca logar esse SQL (contém segredo). Os caminhos lidos são sempre `s3://natter-estagio/<prefixo>/...`, iguais nos dois alvos. Se a leitura direta falhar, fallback documentado: baixar com `get_client()` para `data/s3_cache/` e o DuckDB lê localmente. O dado continua vindo do lake.

### 6.2 Leitura e limpeza dos fatos
```sql
CREATE OR REPLACE TABLE stg_exp AS
SELECT *
FROM read_csv('s3://natter-estagio/<prefix>/exportacoes/*/*.csv',
              delim=';', header=true, all_varchar=true,
              hive_partitioning=true, filename=true);
```
Depois:
```sql
CREATE OR REPLACE TABLE exp_filtrada AS
SELECT
  CAST(CO_ANO AS SMALLINT)                AS ano,
  CAST(CO_MES AS SMALLINT)                AS mes,
  lpad(trim(SH4), 4, '0')                 AS co_sh4,
  CAST(CO_PAIS AS INTEGER)                AS co_pais,
  CAST(CO_MUN AS INTEGER)                 AS co_mun,
  upper(trim(SG_UF_MUN))                  AS sg_uf_mun,
  SUM(CAST(KG_LIQUIDO AS BIGINT))         AS kg_liquido,
  SUM(CAST(VL_FOB AS BIGINT))             AS vl_fob
FROM stg_exp
WHERE CAST(CO_ANO AS INTEGER) >= 2010
  AND lpad(trim(SH4), 4, '0') IN (SELECT co_sh4 FROM produtos)   -- tabela criada a partir de produtos.py
GROUP BY ALL;
```
- O `GROUP BY` garante unicidade da PK mesmo se a fonte tiver linhas repetidas (registrar no `docs/decisoes.md` se isso de fato ocorreu).
- Repetir para importações (`stg_imp` → `imp_filtrada`). Fazer uma função `transformar(fluxo)` em vez de copiar SQL.
- Filtrar só pelos anos pedidos (`--anos`) quando for carga incremental.

### 6.3 Dimensões no DuckDB
```sql
-- dim_ncm: DISTINCT em SH4 (evita multiplicação)
SELECT lpad(CO_SH4,4,'0') co_sh4,
       any_value(NO_SH4_POR) no_sh4_por, any_value(NO_SH4_ING) no_sh4_ing,
       any_value(lpad(CO_SH2,2,'0')) co_sh2, any_value(NO_SH2_POR) no_sh2_por,
       any_value(CO_NCM_SECROM) co_secao, any_value(NO_SEC_POR) no_secao_por,
       count(DISTINCT NO_SH4_POR) AS n_nomes        -- checagem: deve ser 1
FROM read_csv('s3://.../dados_mestres/NCM_SH.csv', delim=';', header=true, all_varchar=true, encoding='latin-1')
GROUP BY 1;
```
- Afirmar `max(n_nomes) = 1`; se não, logar os SH4 conflitantes.
- Juntar com `produtos` para preencher `produto`, `categoria`, `selecionado`.
- `encoding='latin-1'` só se a exploração confirmou; se o DuckDB instalado não suportar o parâmetro, decodificar em Python (`pd.read_csv(..., sep=';', encoding='latin-1', dtype=str)`) e registrar como DataFrame no DuckDB.
- `dim_municipios` e `dim_paises` análogos, com `trim`, `CAST` e `DISTINCT`.

### 6.4 Tratamento de órfãos (integridade referencial)
Antes de carregar, no DuckDB:
```sql
SELECT DISTINCT f.co_mun FROM exp_filtrada f ANTI JOIN dim_municipios d USING (co_mun);
SELECT DISTINCT f.co_pais FROM exp_filtrada f ANTI JOIN dim_paises d USING (co_pais);
```
Regra (documentar): se houver órfão, **não descartar a linha** (perderia FOB). Inserir membro na dimensão com nome `'NÃO IDENTIFICADO (cód. X)'` e `sg_uf` vindo do fato. Logar a quantidade e o FOB afetado.

**Commit:** `feat(transform): leitura do S3 e tratamento com DuckDB`

---

## Fase 7 (Etapa 03, parte D): Carga idempotente no PostgreSQL

### 7.1 Estratégia de reexecução (documentar exatamente assim no README)
1. `criar_schema()`: `create_all` só cria o que não existe.
2. **Dimensões**: `INSERT ... ON CONFLICT (pk) DO UPDATE SET ...` (upsert via `sqlalchemy.dialects.postgresql.insert`). Reexecutar atualiza nomes, não duplica.
3. **Fatos**: para cada fluxo e cada **ano processado**, numa **única transação** (`with engine.begin() as conn:`):
   - `DELETE FROM fato_x WHERE ano = :ano`
   - `INSERT` do ano inteiro em lotes de 10.000 (`conn.execute(insert(Fato), lote_de_dicts)`. O SQLAlchemy 2.0 usa "insertmanyvalues", que é rápido).
   - Se qualquer passo falhar, rollback: o banco nunca fica com ano pela metade.
4. Registrar a execução em `etl_execucoes` (status `sucesso`/`erro`, linhas, anos).

Resultado: rodar 1x ou 10x dá o mesmo estado; uma revisão do MDIC num ano é refletida na próxima carga desse ano.

### 7.2 `pipeline/03_transformar_carregar.py`
Args: `--anos 2010-2026` (default: todos), `--fluxos`. Passos: criar schema → dims → fatos por ano → resumo (linhas e FOB por fluxo/ano).

**Commit:** `feat(load): carga idempotente no PostgreSQL com upsert de dimensões e substituição por ano`

---

## Fase 8: Qualidade e validação

### 8.1 `src/comex/quality.py` + `pipeline/04_validar.py`
Checagens (cada uma imprime OK/FALHA e o script sai com código ≠ 0 se algo falhar):
1. **Reconciliação DuckDB × Postgres**: `SUM(vl_fob)`, `SUM(kg_liquido)` e `COUNT(*)` por fluxo/ano/SH4 idênticos.
2. **Sem multiplicação**: `SELECT COUNT(*) FROM vw_comercio` = `COUNT(fato_exportacoes) + COUNT(fato_importacoes)`.
3. **Integridade**: 0 órfãos (garantido por FK, mas testar).
4. **Unicidade**: nenhuma PK repetida.
5. **Totais oficiais**: somar a base **não filtrada** (todos os SH4) por ano no DuckDB e comparar com `*_TOTAIS_CONFERENCIA_MUN.csv`. Diferença tem que ser zero (ou explicada).
6. **Sanidade de negócio**: soja (1201) deve ser o maior FOB exportado entre os produtos; preço médio US$/t do grão de soja em faixa plausível (aprox. 300–700 US$/t); mês máximo do último ano coerente com a data atual.
7. **Idempotência**: rodar `03` duas vezes seguidas e comparar contagens/somas (pode virar teste automatizado).
8. Conferência manual: escolher 1 número (ex.: exportação de SH4 1201 em 2023, Brasil) e comparar com uma consulta no site comexstat.mdic.gov.br. Registrar print/valor no `docs/decisoes.md`.

### 8.2 `pipeline/run_all.py`
Executa 01 → 02 → 03 → 04 em sequência, para no primeiro erro, aceita os mesmos argumentos. É o "comando único" do README.

**Commits:** `test: checagens de qualidade e reconciliação` → `feat: orquestrador run_all`

---

## Fase 9 (Etapa 04): Streamlit

### 9.1 Conexão
- `@st.cache_resource` para o `engine` SQLAlchemy (mesmas variáveis do `.env`).
- `@st.cache_data(ttl=600)` nas funções de consulta.
- **Todas as consultas com `sqlalchemy.text()` e parâmetros vinculados** (nada de f-string com valor do usuário).
- Agregar no Postgres (via `vw_comercio`), trazer só o resultado para o pandas.

### 9.2 Layout sugerido
**Barra lateral (filtros):**
- Fluxo: Exportação / Importação / Ambos
- Produto: soja / milho / algodão (multiselect) → Categoria (grão, óleo, farelo, pluma...)
- Período: slider de anos (2010 → último) + opção de meses
- UF (multiselect) → Município (dependente da UF)
- Aviso fixo: "2026 é parcial (dados até <mês>)" calculado do banco

**Topo: KPIs** (`st.metric` com variação vs. período anterior equivalente)
- Valor FOB (US$ bi/mi)
- Peso líquido (mil toneladas)
- Preço médio (US$/t = FOB / kg × 1000)
- Nº de países de destino/origem e nº de municípios

**Abas (`st.tabs`)**
1. **Evolução**: linha anual do FOB e do peso (exp × imp); heatmap ano × mês para sazonalidade.
2. **Países**: top 10 em barras horizontais + mapa coroplético (Plotly `choropleth` com `co_pais_isoa3`).
3. **Municípios**: top 15 municípios (com UF) + ranking por UF; nota sobre domicílio fiscal.
4. **Exportação × Importação**: barras lado a lado por ano e saldo (exp − imp) por produto.
5. **Dados**: tabela filtrada com `st.dataframe` + botão `st.download_button` (CSV).

**Rodapé:** fonte (MDIC/Comex Stat), data da última carga (de `etl_execucoes`), códigos SH4 usados.

### 9.3 Executar
```bash
streamlit run app/streamlit_app.py
```

**Critério de pronto:** todos os filtros funcionam juntos; números do app batem com a validação da Fase 8; app abre sem erro com banco vazio (mensagem amigável "rode o pipeline").
**Commits:** `feat(app): streamlit com filtros e KPIs` → `feat(app): abas de países, municípios e comparação exp x imp`

---

## Fase 10 (Etapa 05): Documentação e entrega

### 10.1 README.md: seções obrigatórias
1. **Visão geral** + diagrama do fluxo
2. **Pré-requisitos e dependências** (Python, Docker, AWS CLI; `requirements.txt`)
3. **Instalação** (venv, `pip install`)
4. **Configuração do PostgreSQL** (`docker compose up -d`, variáveis, como trocar porta, como acessar via `psql`)
5. **Configuração do lake (local e AWS)**: copiar `.env.example`; explicar `LAKE_TARGET=local|natter`; subir o lake local (`docker compose up -d lake` + `00_preparar_lake.py`); para a AWS: variáveis, região, prefixo `<nome>_comex`, permissões necessárias (`s3:PutObject`, `s3:GetObject`, `s3:ListBucket` no prefixo)
5.1 **Contratempo da credencial AWS**: o que aconteceu (código de erro retornado, sem segredos), a decisão de desenvolver contra um lake local compatível com S3 com o mesmo bucket/prefixo/layout, e o procedimento de migração (Fase 11). Se a migração já tiver sido feita, registrar data e resultado da reconciliação
6. **Ordem de execução**: `01_extrair` → `02_enviar_s3` → `03_transformar_carregar` → `04_validar` (ou `run_all.py`), com exemplos de argumentos e tempo aproximado
7. **Executar o Streamlit**
8. **Decisões de modelagem**: grão SH4, códigos escolhidos e excluídos (tabela da Fase 4), DISTINCT na dim_ncm, PK dos fatos, tipos, órfãos, semântica do município, ano corrente parcial
9. **Comportamento em reexecuções** (texto da Fase 7.1)
10. **Validações** e resultado da reconciliação
11. **Limitações e próximos passos** (ex.: incluir SH4 têxteis de algodão, NCM via base nacional, agendamento, testes de integração em CI)

Links para `docs/fontes.md`, `docs/decisoes.md`, `docs/dicionario_dados.md`.

### 10.2 Higiene antes da entrega
```bash
git log --oneline                    # histórico incremental e descritivo
git grep -nE "AKIA|aws_secret|PASSWORD=" -- . ':!.env.example'   # deve voltar vazio
ruff check . && pytest
```
- Clonar o repositório numa pasta nova e seguir o README do zero (teste de reprodutibilidade).
- Se o repositório for privado: Settings → Collaborators → adicionar os avaliadores indicados.
- Enviar o link à Natter.

**Commit final:** `docs: README completo com instalação, execução e decisões`

---

## Fase 11: Migração para o S3 da Natter (quando a credencial funcionar)

Pré-condição: a Natter enviou credencial nova/corrigida e `python pipeline/00_testar_credencial.py` passa.

1. **Atualizar o `.env`** com a credencial nova (e `AWS_SESSION_TOKEN`, se for `ASIA...`). Trocar `LAKE_TARGET=natter`.
2. **Teste de escrita mínimo**: `python pipeline/02_enviar_s3.py --somente dados_mestres`. Confirma permissão de escrita no prefixo com poucos arquivos.
3. **Envio completo**: `python pipeline/02_enviar_s3.py`. Os arquivos saem de `data/raw/` (os mesmos bytes que foram para o lake local, garantido pelo `sha256` do manifesto).
4. **Conferência lake local × Natter**: `pipeline/02_enviar_s3.py --comparar-alvos` (implementar na Fase 3 ou agora): lista os dois alvos e compara chave a chave `tamanho` + metadado `sha256`. Tem que dar 100% igual.
5. **Reprocessar lendo do S3 real**: `python pipeline/03_transformar_carregar.py` e `python pipeline/04_validar.py` (ou `run_all.py --pular-download`). Somas no Postgres devem ser idênticas às da execução com o lake local, já que os mesmos arquivos geram o mesmo resultado.
6. **README**: atualizar a seção 5.1 com a data da migração e o resultado da conferência. Commit: `chore: migra lake para o bucket natter-estagio`.
7. Manter o serviço `lake` no compose como ambiente de desenvolvimento (documentar), com `LAKE_TARGET=natter` como padrão sugerido.

Se a credencial **não** for resolvida até o prazo: entregar com `LAKE_TARGET=local`, README explicando o bloqueio, a evidência do erro (2B.1) e o procedimento acima pronto para execução.

---

## Checklist de entrega
- [ ] Download automático EXP/IMP por município de 2010 até o último ano disponível
- [ ] Tabelas mestres (NCM_SH, UF_MUN, PAIS) capturadas
- [ ] Lake local compatível com S3 rodando, com `LAKE_TARGET` alternando local/natter
- [ ] Erro da credencial documentado (sem segredos) e Natter avisada
- [ ] Arquivos originais no lake local dentro de `natter-estagio/<nome>_comex/` (exportacoes, importacoes, dados_mestres)
- [ ] Arquivos originais no **S3 da Natter** (Fase 11), ou bloqueio justificado no README
- [ ] DuckDB lê do S3 e filtra soja, milho e algodão
- [ ] SH4 escolhidos documentados com evidência; SH4 mistos excluídos e justificados
- [ ] `dim_ncm` (SH4, deduplicada), `dim_municipios`, `dim_paises`, `fato_exportacoes`, `fato_importacoes` criadas via SQLAlchemy, com PK/FK/CHECK
- [ ] Carga idempotente e reexecução documentada
- [ ] Validação: somas reconciliadas e totais oficiais conferidos
- [ ] Streamlit com evolução anual, FOB, peso, top países/municípios, filtros e exp × imp
- [ ] README completo, sem credenciais, commits incrementais
- [ ] Avaliadores com acesso ao repositório

---

## Prompts prontos para o Claude Code (um por sessão/fase)
1. Fase 1
2. Fase 2
2-B. *"Leia docs/ROTEIRO.md, principalmente a seção STATUS ATUAL. As Fases 1 e 2 já estão prontas. A credencial AWS da Natter está retornando Invalid. Não tente consertá-la e nunca imprima valores de chaves. Execute a Fase 2-B: diagnóstico da credencial (só o código de erro), lake local compatível com S3 no docker-compose e troca por LAKE_TARGET. Commit ao final de cada passo."*
3. *"Execute a Fase 3 com LAKE_TARGET=local. Antes de enviar, me mostre o alvo, o bucket e o prefixo exatos. Inclua as opções --listar e --comparar-alvos."*
4. *"Execute a Fase 4. Gere a tabela de SH6 por SH4 candidato a partir do NCM_SH.csv real e confirme ou ajuste a proposta. Crie o teste test_produtos.py."*
5. *"Execute as Fases 5, 6 e 7. Rode o pipeline completo e me mostre o resumo por fluxo/ano."*
6. *"Execute a Fase 8. Se alguma checagem falhar, investigue a causa antes de corrigir."*
7. *"Execute a Fase 9 (Streamlit)."*
8. *"Execute a Fase 10. Revise o README seguindo-o do zero num clone limpo."*
9. (quando a Natter liberar) *"A credencial nova está no .env. Execute a Fase 11 passo a passo, parando após o teste de escrita mínimo para eu confirmar."*

> Dica: crie (ou atualize) o `CLAUDE.md` na raiz:
> ```
> Projeto do desafio Natter. Siga docs/ROTEIRO.md (leia a seção STATUS ATUAL primeiro).
> A credencial AWS da Natter está INVÁLIDA: trabalhe com LAKE_TARGET=local; não tente consertá-la.
> Nunca imprimir, logar ou commitar valores de chaves. Nunca commitar .env.
> Nunca operar no S3 fora de S3_BUCKET/S3_PREFIX; nunca criar bucket na AWS real.
> Commits pequenos em português no padrão `tipo(escopo): descrição`.
> ```