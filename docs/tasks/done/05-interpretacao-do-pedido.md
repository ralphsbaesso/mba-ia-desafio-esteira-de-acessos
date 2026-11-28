# Task 05: Interpretação do pedido e diretório

Spec: [02-interpretacao-do-pedido](../../specs/02-interpretacao-do-pedido.md)

## Objetivo

Implementar o cliente MCP do diretório, o agente que extrai o pedido e a validação em código.

## Entregas

- `esteira/diretorio.py`: cliente MCP com as quatro ferramentas; cada consulta grava `consulta_diretorio` na trilha.
- `esteira/interpretacao.py`: `PedidoExtraido`, o agente `interpretar` (instrução, `output_schema`, temperatura 0, retry), a função de validação com as conferências literais, a montagem das perguntas e o tratamento da conversa.
- Testes do validador e das perguntas sem Gemini, com o diretório simulado.

## Critérios de aceite

- Os critérios de aceite da spec que não dependem do Gemini passam em teste.
- Extração simulada com time, cargo, nível ou pessoa fora do texto do RH vira problema; "plena", "pleno", "sênior", "júnior" e "jr" são aceitos.
- Os textos dos pedidos do fluxo do avaliador passam pelas conferências literais (teste com extrações corretas simuladas).
- Uma chamada real ao agente com o pedido da Carla Mendes devolve o pedido esperado (verificação manual, registrada no relato da task).
