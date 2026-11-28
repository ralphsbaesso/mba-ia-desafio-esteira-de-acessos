# Task 01: Fundação do projeto

Spec: [01-visao-geral-e-arquitetura](../../specs/01-visao-geral-e-arquitetura.md)

## Objetivo

Preparar o projeto para receber a solução: dependências, pacote, configuração e ponto de entrada.

## Entregas

- Alterar o `pyproject.toml` como descrito na spec (ADK na versão exata, `python-dotenv`, script `esteira-api`, `module-name`, `testpaths`) e atualizar o `uv.lock`.
- Criar o pacote `esteira/` com `config.py` (leitura do `.env`, padrões da spec, erro claro sem `GOOGLE_API_KEY`).
- Criar `esteira/api.py` com a aplicação FastAPI mínima e a função `main` que sobe em `localhost:8000`. As rotas do contrato vêm na task 08.
- Criar `.env.example` com os nomes das variáveis, sem segredo.
- Configurar o `logging` da aplicação.
- Criar `tests/` com um teste de `config`.

## Critérios de aceite

- `uv sync` instala sem erro.
- `uv run esteira-api` sobe na porta 8000; sem `GOOGLE_API_KEY` falha com mensagem clara.
- `uv run pytest` roda `testes/` e `tests/` e passa.
- `dados/`, `nimbus/` e `testes/` sem alteração.
- Nenhum import de `nimbus` em `esteira/`.
