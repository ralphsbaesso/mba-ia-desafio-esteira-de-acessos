# Task 08: API HTTP

Spec: [08-api-http](../../specs/08-api-http.md)

## Objetivo

Expor o contrato do enunciado.

## Entregas

- `esteira/api.py`: as quatro rotas, o objeto de resposta, os códigos `201`, `200`, `404`, `409` e `422`, os tratadores de erro em português.
- Ciclo de vida: cria o runner e abre o banco na subida; fecha na parada.
- Testes de contrato com o workflow real e o agente trocado por um nó de código.

## Critérios de aceite

- Critérios de aceite da spec 08.
- Reinício da API com pendência aberta: `GET` mostra a pendência e a resposta conclui o pedido.
- Com os serviços no ar e o Gemini real, os passos 2 a 7 do fluxo do avaliador passam manualmente.
