# Executar em outro ambiente

## 1. O que você precisa

Python 3.12, Git se for clonar o repositório e acesso à internet para instalar
dependências e baixar as fontes públicas. O núcleo não exige Databricks, Spark, GPU,
chave Steam ou conta Kaggle. Os downloads públicos foram verificados nesta entrega.

Os comandos abaixo usam PowerShell. No Linux/macOS, use `python3 -m venv .venv` e
troque `.\.venv\Scripts\python.exe` por `.venv/bin/python`.
A execução limpa desta entrega foi validada em Windows/Python 3.12; outros sistemas
devem executar os mesmos testes antes do uso.

## 2. Instalação e teste rápido

Entre na pasta clonada/descompactada e execute:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.smoke --output outputs/demo
```

Não é necessário ativar o venv quando se usa o executável completo. O smoke gera
480 usuários fictícios e deve entregar 4.800 recomendações com persistência verificada.
Esses dados são sintéticos; suas métricas não são os resultados do projeto Steam.
Use outra pasta de saída se já tiver executado o comando.

## 3. Baixar a base real

```powershell
.\.venv\Scripts\python.exe -m scripts.download_data
```

Os três arquivos são baixados com URLs e SHA-256 de `config/data_sources.lock.json`.
Se o provedor mudar os bytes, o comando falha. Não atualize o hash apenas para contornar
o erro: revise a fonte e registre uma nova versão dos dados/protocolo.

```text
data/steam/steam-200k.csv
data/catalog/steam-store-2019.csv
data/catalog/steam-apps-6beb7d0b6c123beb.json
data/catalog/manifest.json
```

## 4. Executar as três etapas locais

```powershell
.\.venv\Scripts\python.exe -m game_rec.cli features --events data/steam/steam-200k.csv --apps data/catalog/steam-apps-6beb7d0b6c123beb.json --historical data/catalog/steam-store-2019.csv --policy config/catalog_policy.csv --output outputs/features
.\.venv\Scripts\python.exe -m game_rec.cli train --features outputs/features --output outputs/training --config config/ease.json
.\.venv\Scripts\python.exe -m game_rec.cli batch --features outputs/features --training outputs/training --output outputs/batch
```

Cada saída deve ser uma pasta nova. Se o gate reprovar, o treinamento gera relatório,
mas não disponibiliza artefato aprovado para batch. Os resultados principais ficam em
`training_report.json`, `batch_report.json` e `recommendations.csv` nas respectivas pastas.

Para carregar e recomendar em Python:

```python
from game_rec.artifacts import load_model

model = load_model("outputs/training/model", require_integrity=True)
print(model.recommend(["570", "730"], k=10))
```

Os IDs são appids canônicos. Para biblioteca pessoal e equivalências de edições,
use `scripts.recommend_user` com um JSON de GetOwnedGames e a política do snapshot.
Essa entrada não deve ser commitada nem confundida com o ID da amostra histórica.

## 5. Levar para outro Databricks Free Edition

Prepare os dados e o wheel localmente. Instale a CLI oficial com o script do projeto
ou pelo procedimento oficial do Databricks. Faça login no workspace de destino:

```powershell
.\.venv\Scripts\python.exe -m build --wheel
.\scripts\install_cli.ps1
$dbcli = '.\.tools\databricks-1.25.0\databricks.exe'
& $dbcli auth login --host 'https://SEU-WORKSPACE.cloud.databricks.com' --profile game-rec
.\.venv\Scripts\python.exe -m scripts.deploy_databricks --host 'https://SEU-WORKSPACE.cloud.databricks.com' --state outputs/release-state.json --cli $dbcli
```

O último comando apenas gera o plano. Para criar/atualizar o único Job e executar:

```powershell
.\.venv\Scripts\python.exe -m scripts.deploy_databricks --host 'https://SEU-WORKSPACE.cloud.databricks.com' --state outputs/release-state.json --cli $dbcli --apply --run
.\.venv\Scripts\python.exe -m scripts.verify_release --state outputs/release-state.json --cli $dbcli
.\.venv\Scripts\python.exe -m scripts.configure_retention --source-state outputs/release-state.json --cli $dbcli --apply
.\.venv\Scripts\python.exe -m scripts.configure_dashboard --source-state outputs/release-state.json --cli $dbcli --apply
.\.venv\Scripts\python.exe -m scripts.verify_dashboard --source-state outputs/release-state.json --cli $dbcli
```

O primeiro run faz bootstrap sem exigir publicação anterior. Os seguintes capturam
a publicação ativa no início da execução. Para outra release, use outro `--state`;
o deploy encontra e atualiza o mesmo Job pelo nome estável. `--job-id` serve apenas
para adotar explicitamente um Job antigo do projeto durante uma migração.

No Free Edition, mantenha `--catalog workspace`. `--environment dev` é o padrão.
Outro ambiente muda schemas e nome do Job; não cria isolamento físico ou SLA.
O script não cria warehouse extra, cluster clássico, endpoint ou agenda.

## 6. Retomar, verificar e voltar

Se a observação expirar, execute novamente o deploy com o mesmo `--state`, `--apply`
e `--run`: ele consulta o run existente. Não apague o estado para tentar resolver uma falha.
Inspecione a mensagem de erro e o resultado de cada tarefa.

Para uma nova execução com a mesma configuração, abra o Job e use **Run now**.
O comando de deploy com o mesmo estado apenas acompanha a execução já disparada;
isso evita duplicação quando a conexão do terminal é interrompida.

Rollback é operação avulsa, sem outro Job persistente:

```powershell
.\.venv\Scripts\python.exe -m scripts.rollback_release --source-state outputs/release-state.json --target ID_ANTERIOR --cli $dbcli
```

Esse comando só pré-valida. Para efetivar, use `--apply` e outro arquivo `--state`.
O destino precisa ter manifesto, ranking e explicações compatíveis. Retenção Delta
de 90 dias não substitui backup e não autoriza apagar snapshots ainda referenciados.

## 7. Gerar novamente a apresentação

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[report]"
.\.venv\Scripts\python.exe -m scripts.build_presentation
```

Gráficos são gerados em PNG/SVG e o PDF em `output/pdf/`, com cópia em `docs/` para
versionamento. As evidências agregadas ficam em `docs/evidence/metrics.json`.

Referência oficial: [autenticação da CLI](https://docs.databricks.com/aws/en/dev-tools/cli/authentication).
