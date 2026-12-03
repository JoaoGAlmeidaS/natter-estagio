# Análises do painel

O que cada análise do painel Streamlit (`app/streamlit_app.py`) mostra, como ler e o que os dados dizem.

- **Recorte dos números:** exportação de 2010 a 2026, sem outro filtro, salvo quando o texto diz outro recorte. 2026 vai só até outubro. Carga de 03/12/2026.
- **Valores:** FOB em dólares correntes (sem correção pela inflação) e peso líquido em toneladas, no formato do painel (`US$ 809,2 bi`, `2.014 mi t`).
- **Os números mudam com uma nova carga.** No painel, cada análise segue os filtros da barra lateral: fluxo, produto, categoria, anos, meses, UF e município.

## 1. KPIs

**Onde:** topo da página, uma linha por fluxo.

- **O que mostra:** valor FOB, peso líquido, preço médio (FOB ÷ peso, em US$/t), número de países de destino (ou de origem) e número de municípios do recorte.
- **Variação:** compara com o período anterior equivalente, com o mesmo número de anos, os mesmos meses e os mesmos filtros. Com 2026 no recorte, os dois lados param em outubro. Não há variação quando esse período começaria antes de 2010, como no recorte inteiro.
- **Recorte inteiro:** a exportação soma US$ 809,2 bi, 2.014 mi t, US$ 402/t, 197 países e 1.049 municípios. A importação soma US$ 9,1 bi, 33,0 mi t, US$ 275/t, 57 países e 399 municípios.
- **2026 × 2025, de janeiro a outubro, na exportação:** o FOB subiu 14,5% (US$ 66,3 bi) e o peso só 3,2%. Por isso, o preço médio subiu 10,9%, para US$ 419/t.
- **Ressalva:** o preço médio mistura produtos de preços muito diferentes: algodão perto de US$ 1.730/t e milho perto de US$ 210/t. Uma mudança no mix move o KPI mesmo sem mudança de preço. Filtrar um produto dá o preço só dele.

## 2. Evolução anual (FOB e peso)

**Onde:** aba Evolução, dois gráficos de linhas lado a lado.

- **O que mostra:** FOB e peso por ano, em gráficos separados, cada um com o seu eixo. Há uma linha por produto, ou uma por fluxo quando o filtro está em "Ambos".
- **Crescimento:** a exportação dos três produtos foi de US$ 20,2 bi em 2010 para US$ 66,4 bi em 2025, 3,3 vezes mais. O peso foi de 55,6 para 176,8 mi t, 3,2 vezes mais.
- **Pico:** o maior FOB foi o de 2023, com US$ 84,0 bi (soja US$ 67,3 bi, milho US$ 13,6 bi). Em peso, a soja teve o maior volume em 2025 (132,8 mi t), mesmo com FOB 21% abaixo do de 2023.
- **A soja domina:** 81,9% do FOB e 74,3% do peso do período. Dentro da soja, o grão faz 77,8%, o farelo 18,1% e o óleo 4,1%. O algodão foi o que mais cresceu em FOB (6 vezes de 2010 a 2025), mas é só 5,3% do total.
- **Ressalva:** o último ponto (2026) vai só até outubro, então a queda nele é, em parte, o ano incompleto.

## 3. Sazonalidade (heatmap ano × mês)

**Onde:** aba Evolução, abaixo das linhas, um heatmap por fluxo.

- **O que mostra:** o FOB de cada mês de cada ano. A cor mais distante do fundo (mais escura no tema claro, mais clara no escuro) é o maior FOB. Os meses de 2026 depois de outubro ficam vazios.
- **A exportação se concentra entre março e agosto:** na média dos anos completos (2010 a 2025), maio é o mês mais forte (US$ 5,7 bi), três vezes janeiro, o mais fraco (US$ 1,8 bi). A maior célula do heatmap é maio de 2023, com US$ 10,1 bi.
- **Cada produto tem o seu calendário (filtre o produto):** de 2010 a 2025, a soja faz 41% do FOB entre abril e junho. O milho faz 78% entre julho e dezembro, com pico em setembro. O algodão faz 42% entre outubro e dezembro.
- **Importação:** mais espalhada ao longo do ano, com 44% no 1º semestre e pico em outubro (2010 a 2025).
- **Ressalva:** a escala de cor se ajusta ao recorte. Ao filtrar outro produto, as cores mudam de escala, então o mesmo tom em dois filtros não é o mesmo valor.

## 4. Maiores países (top 10)

**Onde:** aba Países, barras horizontais por fluxo.

- **O que mostra:** os 10 países de destino (na exportação) ou de origem (na importação) com mais FOB no recorte. "Ver tabela" traz também o peso.
- **China:** recebeu 49,6% da exportação do período (US$ 401,4 bi), 11,6 vezes o 2º destino, os Países Baixos (US$ 34,6 bi). A fatia chinesa subiu de 40,0% em 2010 para 53,9% em 2025. Os 10 maiores somam 76,9%.
- **Cada produto tem destinos diferentes:** na soja, a China leva 58,1%. No milho, os maiores destinos são Irã (14,9%), Egito (9,5%) e Japão (9,1%), sem a China entre os três. No algodão, são China (27,0%), Vietnã (13,9%) e Bangladesh (11,0%).
- **A importação vem quase toda de vizinhos:** Paraguai (72,5%), Argentina (15,3%) e Estados Unidos (7,6%), e os 10 maiores cobrem 99,3%. A exceção é o algodão, cuja principal origem são os Estados Unidos (69,8%).

## 5. Mapa do FOB por país

**Onde:** aba Países, abaixo das barras.

- **O que mostra:** cada país com FOB no recorte, colorido em escala logarítmica, com as marcas da legenda em potências de 10 (no recorte inteiro: US$ 1, US$ 1 mil, US$ 1 mi e US$ 1 bi). O valor exato aparece no tooltip e em "Ver tabela".
- **Por que log:** a China compra 11,6 vezes o 2º destino. Numa escala linear, quase todo o resto do mundo ficaria no mesmo tom.
- **Alcance:** a exportação chegou a 195 países no período. 41 deles compraram ao menos US$ 1 bi, e 16 ao menos US$ 10 bi. A importação veio de 57 países, só 2 acima de US$ 1 bi (Paraguai e Argentina).
- **Ressalva:** o KPI conta 197 países e o mapa pinta 195. Ficam de fora a "Provisão de Navios e Aeronaves", um código especial sem país (US$ 93), e Niue, que tem registro com FOB zero. Os dois entram nos totais.

## 6. Maiores municípios (top 15)

**Onde:** aba Municípios, primeiro gráfico de cada fluxo.

- **O que mostra:** os 15 municípios com mais FOB no recorte, com a UF.
- **Exportação:** Paranaguá (PR) lidera com US$ 56,8 bi (7,0%), seguido de Rio Grande (RS), com US$ 33,5 bi, e São Paulo (SP), com US$ 32,5 bi. O top 15 soma 45,6% do FOB, entre 1.049 municípios exportadores.
- **Também há cidades do interior:** além de três cidades portuárias (Paranaguá, Rio Grande e Santos) e da capital paulista, o top 15 tem 11 municípios do interior. Cinco deles são do MT (Sorriso, Rondonópolis, Sinop, Nova Mutum e Primavera do Leste).
- **A importação se concentra no Paraná:** 9 dos 15 maiores municípios importadores são paranaenses, liderados por Ponta Grossa (10,4%) e Toledo (10,3%). O top 15 soma 59,1%.
- **Ressalva:** o município é o **domicílio fiscal** da empresa exportadora ou importadora. Não é onde o produto foi colhido nem por onde embarcou. Por isso, uma cidade com sede de trading aparece no ranking mesmo sem lavouras.

## 7. Ranking por UF

**Onde:** aba Municípios, abaixo do top 15.

- **O que mostra:** todas as UFs do recorte ordenadas pelo FOB. "Ver tabela" traz o peso e o número de municípios. ND é UF não declarada, e EX é exterior.
- **Exportação:** Mato Grosso lidera com US$ 241,5 bi (29,8%), quase o dobro do Paraná (16,2%). São Paulo é o 3º (11,6%). As três somam 57,7%, e as cinco primeiras (com RS e GO) somam 76,1%.
- **Mais municípios não quer dizer mais FOB:** SP tem 206 municípios exportadores e 11,6% do FOB, enquanto MT, com 74, tem 29,8%.
- **Importação:** o Paraná sozinho tem 55,8%. Com SC (14,0%) e RS (12,3%), a região Sul soma 82,0%.
- **Ressalva:** a UF também é a do domicílio fiscal. ND e EX somam menos de US$ 10 mi na exportação.

## 8. Exportação × importação por ano

**Onde:** aba Exportação × Importação. Ela mostra sempre os dois fluxos, e os demais filtros continuam valendo.

- **O que mostra:** barras lado a lado de exportação e importação por ano, com uma nota que diz quanto a importação representa da exportação no recorte.
- **Nesses produtos, o Brasil é exportador:** no período, a importação (US$ 9,1 bi) equivale a 1,1% da exportação (US$ 809,2 bi). Por isso, as barras de importação quase não aparecem.
- **A proporção oscila pouco:** de 0,5% (2015 e 2023) a 2,3% (2016 e 2021). O maior valor importado num ano foi o de 2021, US$ 1,25 bi.
- **Filtrar o produto mostra mais:** no milho, a importação chegou a 17,5% da exportação em 2021. No algodão, chegou a 24,9% em 2011.

## 9. Saldo por produto

**Onde:** aba Exportação × Importação, abaixo das barras por ano.

- **O que mostra:** exportação menos importação de cada produto no recorte. O superávit sai na cor da exportação, e o déficit na da importação.
- **Superávit nos três:** soja US$ 659,0 bi, milho US$ 99,1 bi e algodão US$ 42,0 bi. Somados, US$ 800,1 bi.
- **Nenhum déficit:** nenhum dos três produtos teve déficit em nenhum ano, de 2010 a 2026.
- **Importação em relação à exportação:** o milho é o que mais importa (4,3%), seguido do algodão (2,0%) e da soja (0,6%).

## 10. Dados (tabela e CSV)

**Onde:** aba Dados.

- **O que mostra:** os dados do recorte em três níveis: anual por SH4, anual por SH4 e município, e mensal por SH4, município e país.
- **Tamanho, no recorte inteiro:** só na exportação, são 119 linhas no nível anual, 14.696 no nível por município e 221.524 no mensal. Com os dois fluxos, são 238, 17.158 e 231.760.
- **Tela × CSV:** a tela mostra até 10.000 linhas. "Baixar CSV" traz todas, com `;` como separador e vírgula decimal, então o arquivo abre direto no Excel em português.
- **Conferência:** cada gráfico das outras abas também tem "Ver tabela", com os mesmos números do gráfico.
