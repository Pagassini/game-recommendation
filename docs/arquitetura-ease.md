# Entendendo o recomendador EASE

## 1. Problema e objetivo

O sistema recebe os jogos conhecidos de uma pessoa e ordena outros jogos pela
relevância estimada. É um problema de **ranking top-N com feedback implícito**.
Posse/atividade observada é um sinal de interação; não é uma nota de satisfação.

EASE é o algoritmo de treinamento. O modelo é a matriz de pesos aprendida entre os
jogos. O produto completo inclui ingestão, catálogo, features, modelo, regras de
elegibilidade, batch, explicações e dashboard.

## 2. Dados e identidade

| Fonte | Papel |
|---|---|
| Steam 200k | Registros públicos de aquisição e playtime |
| Steam Store 2019 | Registro histórico de nomes e appids |
| Steam AppDB/PICS fixado por commit | Nome/tipo do aplicativo no snapshot |
| `catalog_policy.csv` | Exceções documentadas e equivalências explícitas de edições |

Os dados são conferidos por SHA-256. Uma mudança de fonte exige revisão do lock;
o downloader falha se receber bytes diferentes. Os nomes são resolvidos de forma
determinística e conservadora. Não há fuzzy join para inventar identidades.

Um par usuário-jogo é único. Compra e play são agregados; horas usam o máximo para
evitar somar registros repetidos. Edições aprovadas são consolidadas antes do split.
Desconhecidos e ambiguidades ficam em quarentena. Um app do tipo `game` não garante
disponibilidade comercial atual ou compatibilidade com a máquina do usuário.

## 3. A matemática, com uma leitura simples

`X` tem usuários nas linhas e jogos nas colunas. `X[u,i]=1` indica presença do jogo
`i` no histórico de `u`. Ausência observada vale zero; não significa rejeição explícita.

O EASE encontra uma matriz `B` que reconstrói bibliotecas com regularização:

```text
min_B ||X - XB||²_F + lambda * ||B||²_F
sujeito a diag(B) = 0
```

Cada coluna de `B` é uma regressão linear de um jogo usando os demais como entradas.
A diagonal é zero para impedir que o modelo copie o próprio item. A regularização
reduz a intensidade dos pesos e ajuda a controlar o ajuste excessivo.

A solução usa:

```text
P = inversa(X.T @ X + lambda * I)
B[i,j] = -P[i,j] / P[j,j], com B[j,j] = 0
score(u,j) = soma_i X[u,i] * B[i,j]
```

A implementação resolve o sistema por Cholesky em vez de chamar uma inversão
genérica diretamente. O cálculo usa float64; os pesos de inferência são float32.
Pesos negativos são preservados. `lambda=100` é a configuração aprovada neste projeto,
não um valor universal para qualquer dataset.

```python
from game_rec.ease import EASE

model = EASE(regularization=100).fit(pairs, catalog=catalog.item_id)
recommendations = model.recommend(["570", "730"], k=10)
```

`pairs` precisa conter `user_id` e `item_id` como strings. A pipeline ainda valida
interação binária, horas, unicidade, capacidade e atribuição de partições.

## 4. Inferência, fallback e explicação

O score soma as linhas de `B` dos jogos conhecidos. O ranking usa ordem decrescente,
com desempate determinístico. Jogos já possuídos são removidos. Quando faltam scores
positivos ou histórico conhecido, uma regra de frequência completa a lista.

Essa regra não é outro modelo treinável. As contagens vêm somente dos dados
permitidos no fold em avaliação. O fallback fica marcado como `popularity` e não
recebe uma explicação pessoal inventada.

O explicador calcula as parcelas reais do score e confere sua soma. Guarda até três
parcelas positivas e duas negativas de maior magnitude, além das somas completas e
do restante. A tela apresenta compra/play e horas dos jogos citados como contexto.
Os pesos explicam o cálculo, não causalidade nem gosto comprovado.

## 5. Avaliação e leitura dos resultados

Usuários com >=5 jogos oferecem um alvo de validação e um de auditoria por hash
determinístico. As versões antigas já usaram essa base; a auditoria é histórica.
O código atual treina apenas uma configuração EASE por solicitação, sem buscar outros
algoritmos. Usuários de desenvolvimento e confirmação são disjuntos entre si.

NDCG@10 considera a posição do alvo. Com um alvo por usuário, vale `1/log2(rank+1)`
quando ele está no top 10, e zero quando está fora. Recall@10/Hit Rate@10 mede presença
do alvo. Precision@10, nesse protocolo de um único alvo, não descreve a relevância de
todos os dez jogos; os demais não têm rótulos completos.

O relatório mostra também cobertura, novidade por frequência e coortes. O jogo-alvo
sem suporte no treino permanece na avaliação. O catálogo elegível é o mesmo entre a
estratégia EASE e a referência de frequência.

O gate exige qualidade contra frequência, limites de memória/tempo e proteção de
coortes. Quando há mudança de regularização, compara também com a referência EASE
reajustada no mesmo fold. A configuração anterior é mantida se o candidato reprovar.
Uma refatoração equivalente exige adicionalmente igualdade do batch completo com
a publicação anterior, usando os mesmos hashes de dados de origem.

O limite de 180 segundos mede o ajuste EASE e a avaliação inicial de validação.
Não é o tempo completo do Job: inicialização serverless, auditoria histórica, ajuste
final, leituras/escritas Delta e materialização das explicações também consomem tempo.
As durações de cada tarefa ficam no histórico do Job; não há promessa de latência ou
SLA no Free Edition.

![Auditoria histórica](figures/auditoria-historica.png)

NDCG 0,3887 e Recall 51,64% são da auditoria histórica com 3.013 usuários. Os valores
de confirmação e da comparação original v2 pertencem a outras coortes. Não devem ser
colocados em uma curva de evolução como se medissem a mesma população.

## 6. Uma pipeline e publicação consistente

| Tarefa | Responsabilidade |
|---|---|
| `prepare_features` | Captura a referência ativa, valida insumos e materializa snapshots |
| `train_evaluate` | Ajusta somente EASE, avalia e sela o artefato |
| `batch_recommend` | Gera recomendações com o mesmo snapshot e sem retreino |
| `publish` | Valida, materializa explicações/monitoramento e ativa a release pronta |

O Job tem nome estável `game-recommendation-<ambiente>`, uma execução concorrente
e nenhuma agenda padrão. Releases vivem em caminhos por hash; as tags guardam versão
e release. O deploy atualiza o Job existente em vez de criar um a cada versão.

Cada execução registra suas versões Delta. A escrita por publication_id é repetível.
`readiness.json` é gerado após os dados necessários estarem prontos. A ativação usa um
UPDATE condicional do controle Delta. Uma referência obsoleta bloqueia a troca.
MLflow e os arquivos não participam dessa transação; a auditoria posterior confirma
o resultado e um reparo deve conferir o estado antes de repetir.

O dashboard consulta a view ativa. `configure_dashboard` configura apenas esse recurso
visual, sem criar Job. As explicações são calculadas na tarefa `publish`.

## 7. Artefatos, limites e portabilidade

`weights.npz` contém os pesos; `counts.npy`, as contagens. `model.json` registra tipo,
parâmetros e IDs. `input_contract.json` fixa o snapshot; `integrity.json`, os hashes.
O carregamento verifica integridade e aceita somente EASE. O leitor do formato EASE
antigo existe para migração/rollback e não depende de classes de outros algoritmos.

Memória cresce quadraticamente com o número de jogos e a solução densa de treino tem
custo cúbico no número de itens. O projeto impõe limite de 4.500 jogos e orçamento
de matriz. A arquitetura não foi dimensionada para todo o catálogo Steam.

Python/NumPy/Pandas/SciPy formam o núcleo independente do Databricks. O Databricks
acrescenta persistência Delta, Job serverless, tracking e dashboard. Credenciais e
host são configuração do destino. IDs da amostra não autenticam usuários Steam.
