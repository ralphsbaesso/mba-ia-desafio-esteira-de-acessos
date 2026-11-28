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

Cada spec vira pelo menos uma task. As pendentes ficam em [tasks/todo](tasks/todo/) e as concluídas em [tasks/done](tasks/done/).

| # | Task | Spec |
|---|---|---|
| 01 | Fundação do projeto | 01 |
| 02 | Política de acessos e e-mail | 03 |
| 03 | Persistência e trilha | 07 |
| 04 | Clientes dos sistemas e idempotência | 04 |
| 05 | Interpretação do pedido e diretório | 02 |
| 06 | Workflow de admissão | 05 |
| 07 | Workflow de desligamento | 06 |
| 08 | API HTTP | 08 |
| 09 | Entrega e validação | 09 |

## Acompanhamento

| Documento | Conteúdo |
|---|---|
| [Pontos em aberto](pontos-em-aberto.md) | Dúvidas, limites conhecidos e decisões tomadas sem confirmação, para reavaliar |
