# Decisões do projeto

Registro das decisões que não dá para deduzir só lendo o código. As seções de modelagem (códigos SH4, chaves, reexecução e validação) entram nas próximas fases. As fontes e o layout dos dados estão em [fontes.md](fontes.md).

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
