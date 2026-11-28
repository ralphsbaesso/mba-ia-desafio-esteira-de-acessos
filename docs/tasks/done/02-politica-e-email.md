# Task 02: Política de acessos e e-mail

Spec: [03-politica-de-acessos](../../specs/03-politica-de-acessos.md)

## Objetivo

Implementar o cálculo determinístico dos acessos e do endereço de e-mail.

## Entregas

- `esteira/politica.py`: carga de `dados/politica.json`, `calcular_acessos` (comuns e sensíveis), `planejar_revogacao`, `montar_email` e a representação `"<sistema>:<recurso>"`.
- Testes unitários em `tests/`.

## Critérios de aceite

- Testes cobrem todas as combinações de time e nível da política, a separação de sensíveis, ausência de repetidos, o universo de revogação com política sintética e e-mails com acentos e nomes compostos.
- O resultado bate com o esperado por `nimbus-verificar` (conferido nos testes por valores escritos à mão, sem importar `nimbus`).
