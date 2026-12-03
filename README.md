# natter-comex

Pipeline do desafio Natter **"Do dado bruto à informação"**. Ele baixa as bases de exportação e importação por município do [Comex Stat (MDIC)](https://comexstat.mdic.gov.br), guarda os arquivos originais num data lake S3, trata os dados com DuckDB, carrega o resultado num PostgreSQL local e apresenta **soja, milho e algodão** num app Streamlit.

> **Em construção.** O passo a passo completo está em [docs/ROTEIRO.md](docs/ROTEIRO.md).

## Fluxo

```
Comex Stat (CSV) ──► Python (download local + manifesto) ──► S3 natter-estagio/<nome>_comex/ (bruto, imutável)
                                                                   │
                                     DuckDB (lê direto do S3, trata e filtra soja/milho/algodão)
                                                                   │
                                     PostgreSQL local (SQLAlchemy: DDL, carga, consultas)
                                                                   │
                                                              Streamlit
```

## Pré-requisitos

- Python 3.11 ou mais recente (desenvolvido com 3.14)
- Docker Desktop, para o PostgreSQL 16 via `docker compose`
- Credenciais AWS com acesso de leitura e escrita ao prefixo `<nome>_comex/` do bucket `natter-estagio`

## Setup rápido

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt      # também instala o pacote local src/comex (modo editável)
Copy-Item .env.example .env          # depois preencha o .env
docker compose up -d
docker compose ps                    # o serviço postgres deve ficar "healthy"
python -m comex.config               # confere o .env sem mostrar segredos
```

**Linux/macOS (bash)**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
docker compose up -d && docker compose ps
python -m comex.config
```

### Variáveis do `.env`

| Variável | Para quê |
|---|---|
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Credenciais fornecidas pela Natter (nunca versionar) |
| `AWS_DEFAULT_REGION` | Região do bucket |
| `S3_BUCKET`, `S3_PREFIX` | `natter-estagio` e `<seu-primeiro-nome>_comex` (sem barra) |
| `ANO_INICIAL`, `ANO_FINAL` | Intervalo de anos. `ANO_FINAL` vazio = detecta o último ano publicado |
| `PG_HOST`, `PG_PORT`, `PG_DB`, `PG_USER`, `PG_PASSWORD` | PostgreSQL local do `docker-compose.yml` |

**Porta 5432 ocupada** (por exemplo, por um PostgreSQL instalado na máquina): use `PG_PORT=5433` no `.env` e rode `docker compose up -d` de novo.

### Testar as credenciais AWS sem AWS CLI

O pipeline usa `boto3`, então o teste pode ser feito com ele mesmo:

```bash
python -c "import boto3, comex.config; print(boto3.client('sts').get_caller_identity()['Arn'])"
```

## Decisões (princípios)

1. **O bruto é imutável.** O arquivo baixado vai para o S3 byte a byte, com o nome original, sem nenhuma transformação antes.
2. **Toda etapa é idempotente.** Rodar duas vezes leva ao mesmo estado final, sem linhas duplicadas e sem reenviar arquivos iguais.
3. **Códigos com zero à esquerda são texto.** `SH4` (ex.: `0201`) é sempre `CHAR(4)`. Tudo é lido como texto primeiro e só depois convertido.
4. **A granularidade é honesta.** A base municipal é **SH4**, não NCM de 8 dígitos, e nenhuma operação recebe um NCM. A `dim_ncm` fica na granularidade SH4.
5. **Nenhuma credencial vai para o Git.** Tudo passa pelo `.env` (ignorado), com o `.env.example` (valores fictícios) versionado.
6. **Os números são validados contra a fonte.** As somas no PostgreSQL batem com as somas no DuckDB e com os totais de conferência oficiais.

> **Semântica do município:** `CO_MUN` é o município do **domicílio fiscal da empresa** exportadora ou importadora. Não é onde a mercadoria foi produzida nem por onde embarcou.
