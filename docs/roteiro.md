# Roteiro para apresentar o modelo

Use o PDF em tela cheia. Um roteiro de 12 a 15 minutos pode seguir a ordem abaixo.
Os gráficos completos e seus números estão em `docs/figures/` e `docs/evidence/`.

| Páginas | Mensagem principal | Tempo sugerido |
|---|---|---:|
| 1-2 | Problema, fontes públicas e curadoria de jogos | 2 min |
| 3 | Um Job, quatro tarefas e dashboard como consumidor | 1 min |
| 4-6 | O que o EASE aprende, como calcula scores e trata fallback | 3 min |
| 7-8 | Protocolo, NDCG e Recall com exemplo simples | 2 min |
| 9-12 | Comparações históricas, coortes e experimento rejeitado | 3 min |
| 13-15 | Publicação, execução portátil e compartilhamento | 2 min |
| 16 | Referências para perguntas e aprofundamento | consulta |

## Abertura sugerida

“O projeto recomenda jogos que a pessoa ainda não tem. A entrada é a presença dos
jogos na biblioteca. O EASE aprende pesos entre jogos, usa esses pesos para ordenar
candidatos e apresenta as contribuições que formaram cada score.”

## Explicação do exemplo da página 4

“U4 possui A e B. Para o candidato E, A contribui com +0,20 e B com -0,05. A soma
é 0,15. Isso explica a pontuação matemática. Os números do desenho são fictícios,
usados apenas para ensinar o mecanismo.”

## Perguntas que podem aparecer

**É classificação ou regressão?** A tarefa do produto é ranking top-N. O EASE usa
reconstrução linear regularizada, equivalente a regressões entre itens com diagonal
zero. A saída é uma pontuação para ordenar jogos, não uma classe ou probabilidade.

**Por que não usa KNN?** A comparação histórica mostrou resultado de validação melhor
para EASE. A implementação atual foi simplificada para esse único modelo. As evidências
antigas continuam na documentação, sem manter código experimental no fluxo ativo.

**Ele usa horas?** As horas são preservadas para diagnóstico e para entender o histórico
na tela. O EASE ativo recebe presença binária. Ter muitas horas não multiplica o peso.

**Por que lambda 100?** Foi a configuração aprovada nas comparações deste projeto.
Regularização controla a intensidade dos pesos. Outro dataset exige nova avaliação.

**O que significa NDCG 0,3887?** Uma média de ranking normalizada. Com um alvo por usuário,
colocá-lo em primeiro vale 1; em décimo, aproximadamente 0,289; fora do top 10, zero.
Não é 38,87% de acurácia.

**Recall 51,64% quer dizer que metade das recomendações é boa?** Não. Aproximadamente
52 em cada 100 usuários avaliados tiveram o único jogo ocultado recuperado entre as
dez sugestões. Os outros candidatos não têm todos os rótulos de satisfação conhecidos.

**Os resultados são de produção?** São offline, com dados históricos e conjunto já
explorado. A estrutura de engenharia aproxima práticas produtivas; uso amplo ainda
precisa de dados recentes, avaliação temporal e feedback real de usuários.

**A refatoração melhorou as métricas?** O objetivo desta refatoração é preservar o
comportamento, eliminar dependências experimentais e tornar o código compreensível.
Mudança de organização não é apresentada como ganho de relevância.

**Por que existe fallback?** Alguns perfis não têm histórico elegível, ou não geram
candidatos suficientes com score positivo. A frequência completa a saída e fica
identificada, sem alegar personalização nesses itens.

**Por que só um Job?** As tarefas continuam separadas por responsabilidade, mas pertencem
a um único fluxo. Os dados publicados alimentam o dashboard. Versões são tags e
artefatos, não Jobs concorrentes com nomes parecidos.

**Consigo usar minha Steam?** A biblioteca pessoal pode ser fornecida por appid usando
o script próprio. O ID da amostra não comprova identidade Steam; conta pública não
garante que o usuário esteja no dataset. Não é necessário enviar credenciais no chat.

**Posso rodar sem pagar Databricks?** O núcleo roda localmente em CPU. O Free Edition
foi usado com serverless e o warehouse existente, sob suas quotas. O projeto não
provisiona serviços pagos, GPU ou endpoint para demonstrar o batch.

## Frase de encerramento

“A contribuição do projeto está na escolha baseada em evidência, no tratamento
conservador do catálogo e na entrega reproduzível: do dado público ao ranking
explicável, com validação antes da publicação.”
