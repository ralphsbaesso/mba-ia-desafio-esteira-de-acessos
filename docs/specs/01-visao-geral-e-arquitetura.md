# Spec 01: Visão geral e arquitetura

## Objetivo

Definir a estrutura do projeto, a stack, a configuração e o grafo do workflow. As demais specs detalham cada parte.

## Stack

| Item | Escolha |
|---|---|
| Linguagem | Python 3.12+, projeto gerenciado por uv |
| Agentes e workflow | Google ADK série 2, versão exata fixada no `pyproject.toml` (`google-adk==2.15.1`) |
| Modelo | Gemini, padrão `gemini-2.5-flash`, configurável por variável de ambiente |
| API | FastAPI + uvicorn em `http://localhost:8000` |
| HTTP para os sistemas | httpx assíncrono |
| Diretório | cliente MCP (streamable HTTP) em `http://localhost:8765/mcp` |
| Persistência | SQLite em `var/`: `SqliteSessionService` do ADK para as sessões e um banco próprio para pedidos e trilha |

## Restrições que valem para todo o código

- `dados/`, `nimbus/` e `testes/` não são alterados.
- O código da solução não importa nada de `nimbus/`.
- `dados/diretorio.json` nunca é lido pela solução: o diretório só é consultado pelo MCP.
- `dados/politica.json` é lido pela solução, em código.
- Nenhum segredo versionado. `.env` fora do Git; `.env.example` versionado.

## Estrutura de pastas

```
esteira/
  config.py          # leitura das variáveis de ambiente
  politica.py        # spec 03
  diretorio.py       # cliente MCP, spec 02
  interpretacao.py   # agente + validação, spec 02
  sistemas.py        # clientes idempotentes dos quatro sistemas, spec 04
  workflow.py        # grafo do ADK, specs 05 e 06
  persistencia.py    # SQLite da esteira, spec 07
  trilha.py          # plugin e gravação da trilha, spec 07
  api.py             # FastAPI e ponto de entrada, spec 08
tests/               # testes da solução (a pasta testes/ é do repositório base)
scripts/             # roteiro do fluxo do avaliador, spec 09
```

Os nomes dos módulos podem ser ajustados na implementação, desde que o README aponte os arquivos reais.

## Configuração

Variáveis lidas do `.env` (carregado na inicialização):

| Variável | Obrigatória | Padrão | Uso |
|---|---|---|---|
| `GOOGLE_API_KEY` | sim | — | chave do Google AI Studio |
| `ESTEIRA_MODELO` | não | `gemini-2.5-flash` | modelo do agente |
| `NIMBUS_SISTEMAS_URL` | não | `http://localhost:8100` | sistemas simulados |
| `NIMBUS_DIRETORIO_URL` | não | `http://localhost:8765/mcp` | servidor MCP do diretório |
| `ESTEIRA_BANCO` | não | `var/esteira.db` | arquivo SQLite da esteira |

Sem `GOOGLE_API_KEY`, a API falha ao subir com mensagem clara.

A API sobe com `uv run esteira-api` (script declarado em `[project.scripts]`).

## Alterações no `pyproject.toml`

- dependências novas, com o ADK na versão exata: `google-adk==2.15.1`, `python-dotenv`;
- `[project.scripts]`: `esteira-api = "esteira.api:main"`;
- `[tool.uv.build-backend]`: `module-name` com os dois pacotes (`nimbus` e `esteira`);
- `[tool.pytest.ini_options]`: `testpaths = ["testes", "tests"]`.

O resultado é validado com `uv sync && uv run esteira-api` e `uv run pytest`.

## Regras do ADK que valem para todos os nós

- Nós de função são `async def` e usam clientes assíncronos. Um nó bloqueante acaba com o paralelismo.
- Todo nó de função devolve um dicionário não vazio. Um nó sem saída não deixa evento na sessão e é executado de novo na retomada.
- Os nomes dos nós são a identidade usada na retomada de um pedido pausado. Renomear um nó deixa órfãos os pedidos que estavam esperando resposta.

## Grafo do workflow

```
START
  └─ carregar_diretorio        (código, MCP)
       └─ interpretar          (agente LLM, output schema)
            └─ validar         (código, MCP)
                 ├─ [repetir]    repetir_interpretacao (código) ──► volta para interpretar
                 ├─ [incompleto] perguntar_rh (RequestInput)
                 │                 └─ registrar_resposta (código) ──► volta para interpretar
                 ├─ [admissao]   calcular_acessos (código, política)
                 │                 ├─ provisionar_email   ─┐
                 │                 ├─ provisionar_github  ─┤
                 │                 ├─ provisionar_chat    ─┤
                 │                 ├─ provisionar_nuvem   ─┼─► juntar_admissao ─► concluir
                 │                 └─ aprovar_sensiveis (RequestInput)
                 │                      └─ provisionar_sensiveis ─┘
                 └─ [desligamento] planejar_revogacao (código, política)
                                   ├─ revogar_email   ─┐
                                   ├─ revogar_github  ─┤
                                   ├─ revogar_chat    ─┼─► juntar_desligamento ─► concluir
                                   └─ revogar_nuvem   ─┘
```

Motivos das escolhas:

- **O agente só extrai.** Ele não tem ferramentas de escrita e não vê a política. Time, cargo e nível extraídos são conferidos em código contra o diretório (MCP).
- **Acessos calculados em nó de código**, a partir de `dados/politica.json`.
- **Um nó por sistema**, disparados em paralelo (fan-out) e reunidos por `JoinNode`.
- **A aprovação é um ramo irmão** dos quatro ramos de provisionamento: o `RequestInput` pausa só o próprio ramo, e os não sensíveis são criados enquanto o gestor não responde.
- **Repetição por `RetryConfig`** nos nós de sistema, com nós reentrantes e idempotentes (spec 04), e no agente, para falha transitória do modelo (spec 02).
- **A conversa com o RH fica no estado**, mantida por código, porque o agente como nó só recebe a saída do nó anterior (spec 02).

## Critérios de aceite

- `uv sync` instala sem erro com a versão exata do ADK fixada.
- `uv run esteira-api` sobe a API na porta 8000.
- `grep -r "nimbus" esteira/` não encontra import do pacote `nimbus`.
