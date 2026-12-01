# Recomendação de jogos com EASE

Recomendador colaborativo de jogos para Python e Databricks Free Edition. A implementação
0.4.0 contém **um único modelo treinável: EASE**. O projeto usa dados públicos, gera um
ranking personalizado e explica as contribuições dos jogos conhecidos para cada score.

![Comparação histórica que fundamentou a escolha de EASE](docs/figures/comparacao-historica.png)

O gráfico registra a validação histórica v2, com os mesmos 2.000 usuários e catálogo entre
estratégias. KNN e híbrido não fazem parte do código atual. A frequência é apenas uma regra
estatística usada como referência e fallback para perfis sem informação suficiente.

## Comece por aqui

- [Apresentação visual em PDF](docs/apresentacao-ease.pdf): 16 páginas para apresentar o projeto.
- [Explicação técnica e arquitetura](docs/arquitetura-ease.md).
- [Executar localmente ou em outro Databricks](docs/execucao.md).
- [Salvar e compartilhar no GitHub](docs/github.md).
- [Roteiro de apresentação e perguntas frequentes](docs/roteiro.md).

## O que entra e o que sai

Entrada: biblioteca histórica representada por presença binária de jogos canônicos.
Saída: até dez jogos elegíveis ainda ausentes da biblioteca, com rank, score, appid,
link Steam e contribuições do histórico. Compra/play do mesmo jogo são agregados;
horas permanecem como diagnóstico e contexto do dashboard.

| Dimensão | Valor da base histórica |
|---|---:|
| Eventos | 200.000 |
| Usuários de origem | 12.393 |
| Jogos canônicos elegíveis | 3.190 |
| Pares usuário-jogo elegíveis | 85.343 |
| Recomendações batch | 123.930 |

O catálogo exige identidade segura por appid, tipo `game` e política explícita para
edições. DLCs, demos, ferramentas, ambiguidades e versões não aprovadas ficam fora do
ranking. A quarentena também contém jogos legítimos sem identificação segura.

## Uma pipeline

```mermaid
flowchart LR
    A[prepare_features] --> B[train_evaluate: EASE]
    B --> C[batch_recommend]
    C --> D[publish: validar e explicar]
    D --> E[Ponteiro Delta ativo]
    E --> F[Dashboard AI/BI]
```

O nome do Job é estável: **`game-recommendation-dev`**. Cada release atualiza esse mesmo
Job; versão e hash ficam nas tags e no diretório de artefatos. Não há pipeline separada
para dashboard. O utilitário `configure_dashboard` apenas configura o recurso visual
que consulta as tabelas publicadas. Um novo clique em **Run now** captura a referência
ativa daquela execução, sem depender de um ID antigo gravado no código.

## Rodar sem Databricks

Python 3.12 recomendado. No PowerShell, a partir da raiz:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.smoke --output outputs/demo
```

O smoke cria dados **sintéticos** e executa features, treino, persistência e batch sem
rede, conta Steam ou Databricks. Para a base real, siga [o guia de execução](docs/execucao.md).
Esse fluxo foi validado também em um ambiente virtual limpo, usando o wheel instalado.

## Resultados e interpretação

Na auditoria histórica v3, com 3.013 usuários e um alvo por pessoa:

| Estratégia | NDCG@10 | Recall@10 |
|---|---:|---:|
| Frequência | 0,1308 | 23,86% |
| EASE, lambda 100 | **0,3887** | **51,64%** |

NDCG não é porcentagem de acerto. Recall mede quantos usuários tiveram o único jogo
ocultado recuperado entre os dez. Esse conjunto já foi usado em versões anteriores;
os números não são um teste externo novo nem uma previsão de compras futuras.

![NDCG e Recall na auditoria histórica](docs/figures/auditoria-historica.png)

A última comparação experimental com híbrido foi reprovada na confirmação: delta de
NDCG -0,00448, com IC 95% incluindo zero. O EASE permaneceu ativo. A refatoração atual
busca **preservar previsões**, sem alegar ganho de relevância por organização do código.
Evidências agregadas e sem credenciais: [métricas](docs/evidence/metrics.json) e
[execução portátil](docs/evidence/portable-run.json). A
[auditoria da refatoração](docs/evidence/refactor-result.json) registra a equivalência
do batch e a validação da pipeline única no Databricks.

## Organização

```text
src/game_rec/          EASE, dados, features, avaliação, batch e publicação
scripts/              deploy, auditoria, dashboard, download e documentação
notebooks/pipeline/   quatro entradas finas para um único Job
notebooks/operations/ operação avulsa de rollback; não é outra pipeline
config/               parâmetros EASE, fontes fixadas e política de catálogo
dashboards/           definição visual e views SQL
tests/                testes de comportamento e contratos
docs/                 apresentação, guias, gráficos e evidências agregadas
```

O artefato novo usa `weights.npz`, `counts.npy`, `model.json`, `input_contract.json`
e `integrity.json`. O leitor aceita artefatos EASE anteriores para migração/rollback,
mas rejeita qualquer outro algoritmo. Não há classe, treino ou seleção de KNN/híbrido.

## Operação e limites

Features usam versões Delta fixadas por execução. Ranking e explicações ficam prontos
antes da ativação condicional. Há checagem de SHA-256, roundtrip, catálogo, posse,
duplicatas, ranks e reconstrução de scores. Em uma refatoração equivalente, o batch
inteiro é comparado à publicação anterior antes da troca.

O projeto usa CPU/serverless, o warehouse existente e execução manual. Free Edition
tem quotas e não oferece SLA. O catálogo EASE é limitado a 4.500 itens por memória;
isso não é uma solução dimensionada para todo o Steam. A base não tem datas de
interação nem avaliações de satisfação. Usuários com poucos jogos recebem saída,
mas não estão todos cobertos pelo protocolo principal de avaliação.

`dataset_user_id` identifica a amostra histórica; não comprova vínculo com SteamID64.
Uma biblioteca pessoal é entrada separada por appid. Credenciais e dados pessoais
ficam fora do Git. As licenças e condições das fontes continuam aplicáveis aos dados.

## Fontes

[Steam 200k](https://www.kaggle.com/datasets/tamber/steam-video-games),
[Steam Store 2019](https://www.kaggle.com/datasets/nikdavis/steam-store-games),
[Steam AppDB/PICS](https://github.com/Austrum-lab/steam-appdb) e
[artigo EASE, Harald Steck, 2019](https://arxiv.org/abs/1905.03375).
URLs, commit e hashes dos dados estão em `config/data_sources.lock.json`.
