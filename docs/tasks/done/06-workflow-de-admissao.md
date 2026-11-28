# Task 06: Workflow de admissão

Spec: [05-workflow-de-admissao](../../specs/05-workflow-de-admissao.md)

## Objetivo

Montar o grafo do workflow com a entrada, o laço de perguntas e o fluxo de admissão.

## Entregas

- `esteira/workflow.py`: nós `carregar_diretorio`, `interpretar`, `validar`, `repetir_interpretacao`, `perguntar_rh`, `registrar_resposta`, `calcular_acessos`, os quatro `provisionar_*`, `aprovar_sensiveis`, `provisionar_sensiveis`, `juntar_admissao`, `concluir`; rotas a partir de `validar`; `RetryConfig` nos nós de sistema.
- Função que cria o `App` e o `Runner` com `SqliteSessionService` e o plugin da trilha.
- Função de execução usada pela API: abre ou retoma um pedido e devolve o desfecho (concluído, aguardando com a pendência, ou falhou).
- Teste de integração do grafo com o agente trocado por um nó de código, contra os sistemas e o diretório simulados.

## Critérios de aceite

- Critérios de aceite da spec 05.
- Retomada com novo `Runner` sobre o mesmo SQLite conclui sem repetir escritas.
- Laço de pergunta preserva a conversa (spec 02).
- Limitações do ADK encontradas ficam anotadas em `docs/pontos-em-aberto.md`.
