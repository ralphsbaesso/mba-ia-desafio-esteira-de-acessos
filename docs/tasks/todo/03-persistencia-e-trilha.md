# Task 03: Persistência e trilha

Spec: [07-persistencia-e-trilha](../../specs/07-persistencia-e-trilha.md)

## Objetivo

Implementar o banco da esteira e a gravação da trilha.

## Entregas

- `esteira/persistencia.py`: tabelas `pedidos` e `trilha` em SQLite, conexão única com WAL e `busy_timeout`, operações assíncronas: criar pedido, atualizar situação e pendência, gravar pedido estruturado, acrescentar acesso criado ou revogado sem repetir, fechar pendência por atualização condicional, ler pedido, gravar e listar trilha.
- `esteira/trilha.py`: plugin do ADK com `before_run_callback`, `after_run_callback` e `on_event_callback`, mais a função usada pelos nós e clientes para gravar itens de negócio.
- Testes unitários da persistência (inclusive reabertura do arquivo, simulando reinício).

## Critérios de aceite

- Dados sobrevivem ao fechamento e à reabertura do banco.
- Fechar a mesma pendência duas vezes: só a primeira tem efeito.
- Escritas concorrentes (várias tarefas `asyncio`) não falham por banco ocupado e nenhum item de `acessos` se perde.
- A trilha sai em ordem, com horário, etapa e detalhe.
