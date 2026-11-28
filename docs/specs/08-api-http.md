# Spec 08: API HTTP

## Objetivo

Expor a esteira pelo contrato do enunciado, em `http://localhost:8000`. A correção é feita por esse contrato.

## Execução

- FastAPI + uvicorn. Sobe com `uv run esteira-api`.
- Um `Runner` do ADK é criado na inicialização, com o `App` (workflow + plugin da trilha) e o serviço de sessão persistente.
- Cada pedido é uma sessão do ADK. `pedido_id` é o id da sessão.
- Uma chamada só devolve quando o pedido conclui, falha ou para esperando resposta humana.

## Objeto de resposta

As três rotas de pedido devolvem sempre o mesmo objeto, com os cinco campos:

```json
{
  "pedido_id": "...",
  "situacao": "aguardando_resposta | concluido | falhou",
  "pendencia": null,
  "pedido": {"tipo": "admissao", "pessoa": "Carla Mendes", "time": "risco", "cargo": "engenheiro-de-software", "nivel": "pleno"},
  "acessos": {"criados": ["email:conta", "github:risco"], "revogados": []}
}
```

- `pendencia`: `null` ou `{"id", "tipo", "mensagem"}`; em `aprovacao`, também `gestor` e `acessos_sensiveis` (spec 05).
- `pedido`: objeto com os cinco campos a partir da primeira extração; campos ainda não confirmados ficam `null`. Só é `null` se o pedido falhar antes da primeira extração.
- `acessos`: sempre presente, com as duas listas. Reflete o que já foi feito, inclusive com o pedido pausado ou com falha.

## Rotas

### `POST /pedidos`

Corpo: `{"texto": "..."}`. Cria a sessão, grava `pedido_recebido`, executa o workflow.

- `201` com o objeto.
- `422` se `texto` faltar, vier vazio ou passar de 2000 caracteres.

### `POST /pedidos/{pedido_id}/respostas`

Corpo: `{"pendencia_id": "...", "resposta": {...}}`.

- `dado_faltante`: `resposta` é `{"texto": "..."}`.
- `aprovacao`: `resposta` é `{"aprovado": true}` ou `{"aprovado": false}`.

Retoma o workflow respondendo ao `RequestInput` cujo `interrupt_id` é o `pendencia_id`.

- `200` com o objeto.
- `404` se o pedido não existe.
- `409` se não existe pendência aberta com esse id nesse pedido (inclusive pendência já respondida ou pedido já concluído). Nada muda.
- `422` se o formato de `resposta` não corresponde ao tipo da pendência. A pendência continua aberta.

### `GET /pedidos/{pedido_id}`

- `200` com o objeto, lido da tabela `pedidos`.
- `404` se não existe.

### `GET /pedidos/{pedido_id}/trilha`

- `200` com a lista em ordem: `[{"horario": "...", "etapa": "...", "detalhe": {...}}]`.
- `404` se não existe.

## Regras

- A pendência é fechada **antes** de retomar o workflow, por atualização condicional (`UPDATE ... WHERE` a pendência aberta tem esse id). Só quem fecha retoma; a mesma resposta enviada de novo recebe `409`. O `409` é decidido por essa tabela, não pelo runner.
- **Situação final vem do desfecho da execução**, nunca de um evento isolado: `concluido` quando o nó `concluir` rodou; `aguardando_resposta` quando a execução terminou com um `RequestInput` aberto; `falhou` quando a execução levantou exceção. Eventos de erro de tentativas que depois deram certo não contam.
- Erro no workflow não vira `500`: o pedido é gravado com `situacao = falhou` e `pendencia = null`, a trilha recebe `pedido_falhou` com o erro, e a rota devolve o objeto com o status normal da rota. `falhou` é final: responder a uma pendência de pedido que falhou recebe `409`.
- Se a retomada falhar logo depois de fechar a pendência, o pedido também termina em `falhou` (não fica preso esperando).
- A resposta ao `RequestInput` é montada com o utilitário do próprio ADK para respostas de pausa.
- Mensagens de erro em português, no formato `{"erro": "..."}`, inclusive para `422` e `404` (tratadores próprios no lugar do formato padrão do FastAPI).
- As chamadas são síncronas e podem levar dezenas de segundos (modelo, escritas de cerca de 800 ms e repetições). Se o cliente desistir no meio, a execução é interrompida e o pedido termina em `falhou`.
- O motivo de um pedido `falhou` fica na trilha (item `pedido_falhou`, com `erro` e `mensagem`).
- Sem autenticação (fora de escopo).
- O avaliador abre um pedido por vez: não há controle de concorrência entre pedidos.

## Critérios de aceite

- Os exemplos do contrato do enunciado são reproduzidos com os mesmos caminhos, campos e códigos.
- Responder duas vezes a mesma pendência: `200` e depois `409`, sem novas chamadas aos sistemas.
- `GET` de pedido inexistente: `404` nas rotas de consulta, de resposta e de trilha.
