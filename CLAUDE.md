Projeto do desafio Natter. Siga docs/ROTEIRO.md (leia a seção STATUS ATUAL primeiro).
A credencial AWS da Natter funciona desde 2026-12-03 (Fase 11): o lake é a AWS (LAKE_TARGET=natter, prefixo joaoga_comex; o joao_comex/ da AWS é de outra pessoa, não tocar). O MinIO (LAKE_TARGET=local) fica como ambiente de desenvolvimento.
O VS Code injeta o .env no terminal e o ambiente vence o .env: passe LAKE_TARGET e S3_PREFIX explícitos nos comandos.
Nunca imprimir, logar ou commitar valores de chaves. Nunca commitar .env. Não ler o .env para a conversa.
Nunca operar no S3 fora de S3_BUCKET/S3_PREFIX; nunca criar bucket na AWS real; nunca apagar objetos.
O usuário faz os commits: nunca rodar git commit/push; só sugerir mensagens em português no padrão `tipo(escopo): descrição`.
