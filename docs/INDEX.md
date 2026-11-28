# Índice da documentação

## Enunciado

| Documento | Conteúdo |
|---|---|
| [challenge.md](challenge.md) | Enunciado do desafio: regras, contrato da API e fluxo do avaliador |

## Especificações

| # | Documento | Conteúdo |
|---|---|---|
| 01 | [Visão geral e arquitetura](specs/01-visao-geral-e-arquitetura.md) | Stack, estrutura, configuração e grafo do workflow |
| 02 | [Interpretação do pedido](specs/02-interpretacao-do-pedido.md) | Agente, diretório via MCP, validação e perguntas ao RH |
| 03 | [Política de acessos](specs/03-politica-de-acessos.md) | Cálculo dos acessos em código e regra do e-mail |
| 04 | [Sistemas e idempotência](specs/04-sistemas-e-idempotencia.md) | Clientes dos quatro sistemas, repetição e criação única |
| 05 | [Workflow de admissão](specs/05-workflow-de-admissao.md) | Ramos paralelos, aprovação do gestor e junção |
| 06 | [Workflow de desligamento](specs/06-workflow-de-desligamento.md) | Revogação completa nos quatro sistemas |
| 07 | [Persistência e trilha](specs/07-persistencia-e-trilha.md) | SQLite, retomada após reinício e auditoria |
| 08 | [API HTTP](specs/08-api-http.md) | Rotas, objeto de resposta e códigos de status |
| 09 | [Entrega e validação](specs/09-entrega-e-validacao.md) | Roteiro do avaliador, testes, `.env.example` e README |

## Tasks

Cada spec virou pelo menos uma task. Todas estão concluídas, em [tasks/done](tasks/done/).

| # | Task | Spec |
|---|---|---|
| 01 | [Fundação do projeto](tasks/done/01-fundacao-do-projeto.md) | [01](specs/01-visao-geral-e-arquitetura.md) |
| 02 | [Política de acessos e e-mail](tasks/done/02-politica-e-email.md) | [03](specs/03-politica-de-acessos.md) |
| 03 | [Persistência e trilha](tasks/done/03-persistencia-e-trilha.md) | [07](specs/07-persistencia-e-trilha.md) |
| 04 | [Clientes dos sistemas e idempotência](tasks/done/04-clientes-dos-sistemas.md) | [04](specs/04-sistemas-e-idempotencia.md) |
| 05 | [Interpretação do pedido e diretório](tasks/done/05-interpretacao-do-pedido.md) | [02](specs/02-interpretacao-do-pedido.md) |
| 06 | [Workflow de admissão](tasks/done/06-workflow-de-admissao.md) | [05](specs/05-workflow-de-admissao.md) |
| 07 | [Workflow de desligamento](tasks/done/07-workflow-de-desligamento.md) | [06](specs/06-workflow-de-desligamento.md) |
| 08 | [API HTTP](tasks/done/08-api-http.md) | [08](specs/08-api-http.md) |
| 09 | [Entrega e validação](tasks/done/09-entrega-e-validacao.md) | [09](specs/09-entrega-e-validacao.md) |

## Entrega

| Documento | Conteúdo |
|---|---|
| [README](../README.md) | Arquitetura, garantias no código, como rodar e limitações do framework |
| [scripts/roteiro_avaliador.py](../scripts/roteiro_avaliador.py) | Roteiro dos passos 1 a 11 do fluxo do avaliador |

## Acompanhamento

| Documento | Conteúdo |
|---|---|
| [Pontos em aberto](pontos-em-aberto.md) | Dúvidas, limites conhecidos e decisões tomadas sem confirmação, para reavaliar |
