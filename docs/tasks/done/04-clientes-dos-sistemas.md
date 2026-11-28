# Task 04: Clientes dos sistemas e idempotência

Spec: [04-sistemas-e-idempotencia](../../specs/04-sistemas-e-idempotencia.md)

## Objetivo

Implementar as operações idempotentes de criação e revogação nos quatro sistemas.

## Entregas

- `esteira/sistemas.py`: cliente httpx assíncrono; operações de criar e revogar por sistema, conforme as tabelas da spec; confirmação depois de erro; exceções `SistemaIndisponivel` e `ErroDeSistema`; o `RetryConfig` compartilhado.
- Cada chamada HTTP grava `chamada_sistema` na trilha; cada recurso resolvido atualiza `acessos` do pedido (task 03).
- Testes em `tests/` contra os sistemas simulados em processo separado (subidos pelo teste com `NIMBUS_ESPERA_MS` baixo, em porta própria), sem importar `nimbus`.

## Critérios de aceite

- Cenários da spec com falhas ligadas passam, repetindo a operação até concluir.
- `GET /admin/registro` sem nenhum efeito `duplicado` em todos os cenários.
- Repetir a operação não gera nova escrita.
- `grava_e_falha` em criação e em revogação resulta em `criado` e `removido` nas listas, conferido no conteúdo de `acessos` do pedido.
