# Spec 09: Entrega e validação

## Objetivo

Fechar a entrega: validação de ponta a ponta pelo fluxo do avaliador, testes da solução, `.env.example` e README.

## Roteiro do avaliador

Script em `scripts/` que executa os passos 2 a 11 do fluxo do avaliador contra os serviços no ar (sistemas, diretório e API) e sai com código diferente de 0 se alguma verificação falhar.

Para cada passo, o script confere o que o enunciado confere:

- situação e pendência devolvidas pela API;
- `uv run nimbus-verificar` com os argumentos do passo;
- `GET /admin/estado` e `GET /admin/registro` (sobreposição entre sistemas no passo 2; nenhum `duplicado` no passo 8);
- trilha do pedido do passo 7;
- existência de consultas em `var/diretorio-consultas.log`.

O reinício da API do passo 7 é feito pelo próprio script quando ele recebe o comando para subir a API; sem isso, o script pausa e pede o reinício manual.

O script usa só HTTP e a linha de comando: não importa `nimbus/` nem `esteira/`.

## Testes da solução

Em `tests/` (a pasta `testes/` pertence ao repositório base e não é alterada). Pytest configurado para rodar as duas pastas.

Escopo enxuto, só o núcleo determinístico:

- política e e-mail (spec 03);
- idempotência dos clientes com falhas ligadas (spec 04);
- validação do pedido extraído, com o diretório simulado (spec 02).

Não há teste automatizado que dependa do Gemini.

## `.env.example`

Versionado, com os nomes das variáveis da spec 01 e sem nenhum valor secreto.

## README

Substitui o enunciado na raiz. Seções, nesta ordem:

1. **Detalhes do projeto**: propósito do sistema e stack utilizada.
2. **Arquitetura**: o grafo do workflow, cada nó e cada agente, com o motivo de cada escolha.
3. **Garantias**: para cada uma das cinco, o arquivo e o trecho de código que a implementam e por que ela não depende do que o modelo decide.
4. **Como rodar**: pré-requisitos, variáveis do `.env`, comandos para subir os serviços da Nimbus e a API.
5. **Limitações do framework**: o que foi encontrado no ADK e como foi contornado, se houver.
6. **Sobre**: nota de que é um desafio de curso, com link para `docs/INDEX.md`.

Todo arquivo e trecho citado na seção Garantias precisa existir no repositório.

## Verificações finais do repositório

- Versão exata do ADK fixada no `pyproject.toml`.
- `git diff` contra o commit base vazio para `dados/`, `nimbus/` e `testes/`.
- Nenhuma chave versionada; `.env` ignorado.
- Nenhum import de `nimbus` no código da solução.

## Critérios de aceite

- O roteiro do avaliador passa do passo 2 ao 11 em um ambiente recém-resetado.
- `uv run pytest` passa.
- O README tem as seções acima e os apontamentos da seção Garantias existem.
