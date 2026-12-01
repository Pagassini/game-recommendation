# Salvar no GitHub e levar para outra máquina

## Vale a pena?

Sim. Git guarda o histórico das alterações; GitHub hospeda esse histórico, executa o
workflow de testes e facilita compartilhar o projeto. Recomendo começar com repositório
privado e torná-lo público depois de revisar conteúdo e licença do código.

O pacote desta entrega não precisa de credenciais embutidas. `data/`, `outputs/`,
ambientes virtuais, tokens, `.env`, estados do workspace e bibliotecas pessoais estão
fora do versionamento. As evidências de apresentação são agregadas. A pasta `outputs/`
inclui backups locais e pode conter metadados privados; não a envie ao GitHub.

## Opção 1: GitHub Desktop

1. Instale Git e GitHub Desktop a partir dos sites oficiais e faça login.
2. No Desktop, escolha **File > Add local repository** e selecione a raiz do projeto.
3. Se não for repositório Git, use a opção de criar um nessa pasta.
4. Revise a lista de arquivos. Devem aparecer código, testes, configuração, guias,
   gráficos e PDF; dados, ambientes, credenciais e backups não devem aparecer.
5. Faça o primeiro commit com uma descrição como `Refatora recomendador para EASE`.
6. Clique **Publish repository**, escolha o nome e mantenha **Keep this code private**
   na primeira publicação. Depois, revise a visibilidade nas configurações do GitHub.

Publicar o código é uma ação sua; esta entrega preparou os arquivos e o guia, sem
criar repositório remoto ou enviar conteúdo à sua conta.

## Opção 2: terminal

Na raiz do projeto, com Git instalado:

```powershell
git init -b main
git add .gitignore .github pyproject.toml README.md src scripts notebooks config dashboards tests docs sql
git status
git diff --cached --stat
```

Revise a lista antes do commit. Se o Git pedir identidade, configure seus dados apenas
neste repositório, usando seu nome e o e-mail verificado/noreply da sua conta:

```powershell
git config user.name "SEU NOME"
git config user.email "SEU EMAIL DO GITHUB"
git commit -m "Refatora recomendador para EASE e documenta a execução"
```

Com GitHub CLI instalado:

```powershell
gh auth login
gh repo create game-recommendation --private --source=. --remote=origin --push
```

O login é interativo. Não coloque senha ou token nesses comandos. Se preferir criar
o repositório pelo site, crie-o vazio (sem README inicial) e depois conecte o remoto:

```powershell
git remote add origin https://github.com/SEU_USUARIO/game-recommendation.git
git push -u origin main
```

Use uma das duas formas de criar/conectar o remoto. Se `origin` já existir, confira
`git remote -v` antes de modificá-lo. Escolha uma licença para o seu código antes de
compartilhar publicamente; as licenças dos datasets continuam independentes.

## Próximas alterações

```powershell
git status
git add ARQUIVOS_REVISADOS
git commit -m "Descreve a alteração"
git push
```

O workflow em `.github/workflows/ci.yml` instala as dependências, executa lint,
testes, build do wheel e o smoke sintético. Ele não precisa de segredo Databricks
nem dispara treinamento ou deploy no workspace. A execução remota de CI só acontece
depois que o repositório for publicado no GitHub.

## Em outra máquina

```powershell
git clone https://github.com/SEU_USUARIO/game-recommendation.git
cd game-recommendation
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.smoke --output outputs/demo
.\.venv\Scripts\python.exe -m scripts.download_data
```

Depois, siga [o guia de execução](execucao.md). Se o repositório for privado,
o GitHub solicitará sua autenticação. O ambiente Databricks de destino tem login,
estado de deploy e IDs próprios; clonar o código não transfere credenciais ou dados.

## O que já foi preparado

- Código ativo exclusivamente EASE e configuração independente do workspace.
- Fontes públicas fixadas por commit/hash para baixar no destino.
- `.gitignore` cobrindo dados, credenciais e artefatos locais.
- Apresentação e evidências agregadas para o portfólio.
- Workflow de CI sem permissões de escrita e sem deploy automático.
- Gerador de pacote fonte revisável em `scripts/package_source.py`.

Se quiser transferir uma cópia sem dados e sem ambientes locais:

```powershell
.\.venv\Scripts\python.exe -m scripts.package_source
```

O ZIP fica em `output/source/`. Ele contém os arquivos permitidos explicitamente pelo
empacotador; não inclui `data/`, `outputs/` ou credenciais. Descompacte-o em uma pasta
nova e siga o guia de execução. O ZIP é uma cópia de entrega; use Git para manter o
histórico das próximas alterações.

Fontes oficiais: [importar código local no GitHub](https://docs.github.com/en/migrations/importing-source-code/using-the-command-line-to-import-source-code/adding-locally-hosted-code-to-github)
e [criar repositório com GitHub CLI](https://cli.github.com/manual/gh_repo_create).
