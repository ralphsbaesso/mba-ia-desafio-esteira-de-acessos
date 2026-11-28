# Esteira de acessos da Nimbus

## Detalhes do projeto

A esteira recebe pedidos de admissão e de desligamento escritos pelo RH em texto livre e cria ou revoga os acessos da pessoa nos quatro sistemas da Nimbus (e-mail, GitHub, chat e nuvem). Os acessos sensíveis só são criados depois que o gestor do time aprova, e cada pedido deixa uma trilha de auditoria consultável pela API. O modelo lê o pedido, a política decide o acesso e o código garante que ele aconteça uma vez só.

| Item | Escolha |
|---|---|
| Linguagem | Python 3.12+, projeto gerenciado por uv |
| Agentes e workflow | Google ADK `2.15.1`, versão exata fixada no `pyproject.toml` |
| Modelo | Gemini. Padrão `gemini-3.8-flash` (`esteira/config.py`, `MODELO_PADRAO`); troca pela variável `ESTEIRA_MODELO` |
| API | FastAPI + uvicorn em `http://localhost:8000` |
| Chamadas aos sistemas | httpx assíncrono |
| Diretório | cliente MCP (streamable HTTP) em `http://localhost:8765/mcp` |
| Persistência | SQLite: `SqliteSessionService` do ADK (`var/sessoes.db`) e banco próprio com aiosqlite (`var/esteira.db`) |
| Testes | pytest + pytest-asyncio |

## Arquitetura

### Módulos

| Arquivo | Papel |
|---|---|
| `esteira/config.py` | Variáveis de ambiente e `.env` |
| `esteira/politica.py` | Política de acessos e e-mail, em código |
| `esteira/diretorio.py` | Cliente MCP do diretório |
| `esteira/interpretacao.py` | Agente `interpretar`, conferência `validar` e perguntas ao RH |
| `esteira/sistemas.py` | Clientes idempotentes dos quatro sistemas |
| `esteira/workflow.py` | Grafo do ADK, nós e a classe `Esteira`, que roda o `Runner` |
| `esteira/persistencia.py` | Tabelas `pedidos` e `trilha` |
| `esteira/trilha.py` | Plugin do ADK que grava execuções e nós na trilha |
| `esteira/api.py` | Rotas HTTP e ponto de entrada (`uv run esteira-api`) |

### Grafo do workflow

Montado em `esteira/workflow.py`, função `montar_workflow` (lista `edges` do `Workflow`).

```mermaid
flowchart TD
    START --> carregar_diretorio --> interpretar --> validar
    validar -- repetir --> repetir_interpretacao --> interpretar
    validar -- incompleto --> perguntar_rh --> registrar_resposta --> interpretar
    validar -- padrão --> rota_desconhecida
    validar -- admissao --> calcular_acessos
    calcular_acessos --> provisionar_email --> juntar_admissao
    calcular_acessos --> provisionar_github --> juntar_admissao
    calcular_acessos --> provisionar_chat --> juntar_admissao
    calcular_acessos --> provisionar_nuvem --> juntar_admissao
    calcular_acessos --> aprovar_sensiveis --> provisionar_sensiveis --> juntar_admissao
    juntar_admissao --> concluir
    validar -- desligamento --> planejar_revogacao
    planejar_revogacao --> revogar_email --> juntar_desligamento
    planejar_revogacao --> revogar_github --> juntar_desligamento
    planejar_revogacao --> revogar_chat --> juntar_desligamento
    planejar_revogacao --> revogar_nuvem --> juntar_desligamento
    juntar_desligamento --> concluir
```

### Nós

Todos os nós de código são funções internas de `montar_workflow`, em `esteira/workflow.py`, com o mesmo nome do nó. As exceções estão indicadas entre parênteses. O agente `interpretar` é criado em `esteira/interpretacao.py`, `criar_agente`.

| Nó | Tipo | O que faz |
|---|---|---|
| `carregar_diretorio` | código | Inicia a conversa com o texto do pedido; carrega times, cargos e níveis pelo MCP |
| `interpretar` | agente (`LlmAgent`) | Extrai o pedido estruturado da transcrição |
| `validar` | código | Confere o extraído com o texto do RH e com o diretório (MCP) e roteia (função `validar_pedido`, que chama `validar` de `esteira/interpretacao.py`) |
| `repetir_interpretacao` | código | Saída vazia do modelo: devolve a mesma transcrição ao agente |
| `perguntar_rh` | RequestInput | Pendência `dado_faltante` com a pergunta ao RH |
| `registrar_resposta` | código | Acrescenta a resposta do RH à conversa |
| `rota_desconhecida` | código | Rota padrão do `validar`: falha com erro explícito |
| `calcular_acessos` | código | Aplica `dados/politica.json`; separa comuns e sensíveis (função `calcular_acessos_no`) |
| `provisionar_email`, `provisionar_github`, `provisionar_chat`, `provisionar_nuvem` | código + `RetryConfig` | Criam os acessos comuns, um nó por sistema |
| `aprovar_sensiveis` | RequestInput | Pendência `aprovacao` para o gestor; sem sensíveis, segue sem pausar |
| `provisionar_sensiveis` | código + `RetryConfig` | Cria os sensíveis só se aprovado; grava a decisão |
| `juntar_admissao` | JoinNode | Espera os cinco ramos |
| `planejar_revogacao` | código | Monta o universo de times e canais da política (função `planejar_revogacao_no`) |
| `revogar_email`, `revogar_github`, `revogar_chat`, `revogar_nuvem` | código + `RetryConfig` | Revogam nos quatro sistemas |
| `juntar_desligamento` | JoinNode | Espera os quatro ramos |
| `concluir` | código | Grava `situacao = concluido` e `pedido_concluido` na trilha |

### O agente `interpretar`

- **Recebe:** a transcrição da conversa com o RH (`{"transcricao": "RH: ...\nEsteira: ...\nRH: ..."}`). O catálogo do diretório (ids e nomes de times e cargos, níveis) entra na instrução, lido do estado (`esteira/interpretacao.py`, `criar_agente` e `montar_instrucao`).
- **Devolve:** um `PedidoExtraido` (`output_schema`) com `tipo`, `pessoa`, `time`, `cargo` e `nivel`. Temperatura 0. Erros transitórios do modelo (429, 5xx, rede, saída fora do schema) são repetidos pelo `retry_config` do agente, até 3 tentativas.
- **Não tem ferramentas.** Não vê a política nem os sistemas, e não consulta o diretório: a conferência é feita em código no `validar`, pelo MCP. Assim o modelo não tem como escolher acesso nem escrever em lugar nenhum.

### Motivos das escolhas

- **O agente só extrai.** O texto livre é a única parte que precisa de modelo. Tudo o que decide acesso (política, gestor, e-mail) é determinístico e fica em código.
- **A conversa fica no estado.** No ADK 2.15.1, um agente usado como nó do workflow recebe só a saída do nó anterior, não o histórico. Por isso a conversa (`conversa` em `ctx.state`) é mantida pelo código, e os nós que antecedem `interpretar` devolvem sempre `{"transcricao": ...}`.
- **A aprovação é um ramo irmão** dos quatro ramos de provisionamento. O `RequestInput` pausa só o próprio ramo: os acessos comuns são criados enquanto o gestor não responde, e a junção espera a decisão.
- **Repetição por `RetryConfig` no nó, com cliente reentrante.** O ADK repete o nó inteiro. Cada operação do cliente pode ser repetida do início sem criar nada em dobro: no chat e na nuvem, lê o estado antes de escrever; no e-mail e no GitHub, confia na resposta idempotente do sistema; depois de um erro, lê o recurso para saber se a escrita valeu (detalhes na Garantia 3).
- **`SqliteSessionService` e um banco próprio.** As sessões do ADK guardam os eventos de que a retomada depende. O banco próprio guarda o que a API devolve (`pedidos`) e a trilha, com consultas simples e gravação imediata, independente do formato interno do ADK.
- **O plugin usa `on_event_callback`.** O ADK não tem gancho de início e fim de nó. Evento com saída vira `no_concluido`; evento com código de erro vira `no_falhou` (`esteira/trilha.py`, `PluginDaTrilha.on_event_callback`). Os itens de negócio são gravados pelos próprios nós, porque a saída do agente não chega ao plugin como saída de nó.

### Como a API usa a `Esteira`

`esteira/api.py`, `criar_app`: o ciclo de vida abre o `Banco`, o `ClienteSistemas` e a `Esteira` (`Esteira.da_config`), que cria o `App` do ADK (workflow + `PluginDaTrilha`) e o `Runner` com o `SqliteSessionService`. Cada pedido é uma sessão do ADK, e o `pedido_id` é o id da sessão.

- `POST /pedidos` chama `Esteira.abrir`: cria a sessão e o pedido, grava `pedido_recebido` e roda o workflow.
- `POST /pedidos/{id}/respostas` chama `Esteira.responder`, que fecha a pendência (Garantia 2) e retoma o workflow com a resposta montada por `create_request_input_response`.
- `Esteira._executar` consome os eventos do `Runner` e decide o desfecho: `concluido` se o nó `concluir` rodou, `aguardando_resposta` se a execução terminou com um `RequestInput` aberto, `falhou` se levantou exceção.
- `GET /pedidos/{id}` e `GET /pedidos/{id}/trilha` leem o banco da esteira.

### Retomada depois do reinício

A resposta chama `run_async` na mesma sessão. O ADK reconstrói o estado do workflow pelos eventos gravados e pelos nomes dos nós e continua só o ramo pausado (`aprovar_sensiveis` → `provisionar_sensiveis` → `juntar_admissao`). Os ramos já concluídos não rodam de novo. Por isso todo nó de função devolve um dicionário não vazio: cada nó precisa deixar evento na sessão.

## Garantias

Cada item aponta arquivo e função. Onde há um comentário `# Garantia N:` no código, ele serve de âncora para a busca.

### Garantia 1: quem decide acesso é a política

- `esteira/politica.py`, `calcular_acessos`: soma `todos`, `por_time[time]` e `por_nivel[nivel]` de `dados/politica.json` (lido por `carregar_politica`) e separa os sensíveis pelo bloco `sensiveis`.
- `esteira/workflow.py`, `calcular_acessos_no` (comentário `# Garantia 1:`): aplica a política ao `time` e ao `nivel` do pedido **validado** e grava comuns e sensíveis no estado.
- `esteira/workflow.py`, `provisionar_email`, `provisionar_github`, `provisionar_chat` e `provisionar_nuvem`: leem a lista só do estado gravado por `calcular_acessos_no`.
- `esteira/interpretacao.py`, `validar`: barra valor inventado antes de qualquer sistema ser chamado.
  - `tipo` só vale se for o tipo indicado pela mensagem do RH (`_apurar_tipo`);
  - `pessoa` precisa aparecer como sequência de palavras num trecho do RH (`_conferir_pessoa`);
  - `time` precisa ser confirmado por `consultar_time` no MCP **e** citado pelo RH (`_conferir_time`);
  - `cargo` e `nivel` precisam existir no catálogo e aparecer na mensagem do RH (`_conferir_cargo`, `_conferir_nivel`);
  - valor citado que não existe no catálogo vira problema `inexistente`, e valor que o RH não citou vira `faltando` (`_fora_do_catalogo`). Os dois geram pergunta ao RH, não chute.
- `esteira/workflow.py`, `validar_pedido`: só grava no estado o pedido validado; com problema, roteia para `incompleto`.

Por que não depende do modelo: o agente devolve só os cinco campos de `PedidoExtraido` (`esteira/interpretacao.py`), e nenhum deles é acesso. O `time` e o `nivel` que chegam à política são os conferidos pelo `validar`.

### Garantia 2: nada sensível sem o gestor

- `esteira/workflow.py`, `aprovar_sensiveis` (comentário `# Garantia 2:`): emite o `RequestInput` com o gestor e os acessos sensíveis no `payload`, que viram os campos `gestor` e `acessos_sensiveis` da pendência.
- `esteira/workflow.py`, `provisionar_sensiveis` (comentário `# Garantia 2:`): cria os sensíveis só se `aprovado is True`; qualquer outra resposta é recusa, e o nó termina sem chamar sistema.
- `esteira/workflow.py`, `montar_workflow`, aresta `(no_calcular, aprovar_sensiveis, no_sensiveis, juntar_admissao)`: o ramo da aprovação é irmão dos quatro ramos de provisionamento.
- `esteira/interpretacao.py`, `validar`: o gestor vem do diretório (`resultado.gestor = time.get("gestor")`, do resultado de `consultar_time`).
- Reinício: `esteira/workflow.py`, `Esteira.__init__`, guarda as sessões no `SqliteSessionService` (`var/sessoes.db`), e a pendência fica na tabela `pedidos` de `var/esteira.db`. Depois do reinício, `GET /pedidos/{id}` lê a pendência do banco e a resposta retoma a mesma sessão (ver "Retomada depois do reinício").
- Resposta repetida: `esteira/workflow.py`, `Esteira.responder`, só retoma o workflow depois de fechar a pendência com atualização condicional (`esteira/persistencia.py`, `Banco.fechar_pendencia`). Quem não fecha recebe `409`.

Por que não depende do modelo: a decisão chega só pela rota de respostas, conferida como booleano por `_conferir_resposta` (`esteira/workflow.py`). O modelo não participa desse caminho.

### Garantia 3: cada acesso acontece uma vez só

- `esteira/sistemas.py`, `ClienteSistemas._garantir`: com `ler_antes`, não escreve se o efeito já está aplicado. Se a escrita falha com o sistema indisponível, lê o recurso e conta a operação como feita quando o efeito ficou aplicado (o caso `grava_e_falha`).
- `esteira/sistemas.py`, `criar_email` e `criar_github`: escrevem direto (`ler_antes=False`) e confiam na resposta idempotente do sistema: `409` no e-mail e `ja_era_membro` no GitHub contam como `ja_existia`. Só leem depois de um erro.
- `esteira/sistemas.py`, `criar_chat`: lê o canal antes do `POST` e envia a `Idempotency-Key` determinística `"{pedido_id}:{canal}:{email}"`.
- `esteira/sistemas.py`, `criar_nuvem`: lê as atribuições antes de **cada** `POST`, porque a nuvem não tem chave de idempotência.
- `esteira/sistemas.py`, `RETRY_SISTEMAS`: `RetryConfig(max_attempts=8, ...)` só para `SistemaIndisponivel`. `ClienteSistemas._chamar` classifica `5xx`, `408`, `429`, erro de rede e corpo inesperado como `SistemaIndisponivel`.
- `esteira/workflow.py`, `com_repeticao` (comentário `# Garantias 3 e 5:`): todo nó que chama sistema usa `RETRY_SISTEMAS`.
- `esteira/workflow.py`, `provisionar_sensiveis`: `asyncio.gather(..., return_exceptions=True)`, para cada sistema terminar a própria escrita antes de o nó repetir.

Por que não depende do modelo: quando esses nós rodam, a lista do que criar já está fixada pela política. Se um acesso já existe, quem decide é a leitura do sistema ou a resposta idempotente dele.

### Garantia 4: os quatro sistemas em paralelo

- `esteira/workflow.py`, `montar_workflow` (comentário `# Garantia 4:`): `calcular_acessos` dispara a tupla de quatro nós (`provisionar_email`, `provisionar_github`, `provisionar_chat`, `provisionar_nuvem`), reunidos pelo `JoinNode` `juntar_admissao`. O ramo da aprovação também chega à junção.
- Os nós são `async def` e usam o `httpx.AsyncClient` criado em `ClienteSistemas.__init__` (`esteira/sistemas.py`): nenhum bloqueia o laço de eventos.
- `esteira/workflow.py`, `provisionar_sensiveis`: os sensíveis aprovados também vão em paralelo entre sistemas, com `asyncio.gather`.

Por que não depende do modelo: o formato do grafo é fixo no código. O modelo só roda na interpretação, antes do fan-out (pode rodar de novo por erro transitório ou saída vazia), e não escolhe ramos.

### Garantia 5: desligamento não deixa sobra

- `esteira/politica.py`, `planejar_revogacao`: o universo de times do GitHub e de canais é a união de todos os blocos da política, inclusive `sensiveis`, independente do time e do nível que a pessoa tinha.
- `esteira/workflow.py`, `planejar_revogacao_no` (comentário `# Garantia 5:`), e `revogar_email`, `revogar_github`, `revogar_chat` e `revogar_nuvem` (comentário `# Garantia 5:` logo acima deles): quatro ramos em paralelo, reunidos por `juntar_desligamento`.
- `esteira/sistemas.py`, `revogar_email`, `revogar_github` e `revogar_chat`: leem o estado real antes de remover. `revogar_nuvem` lista no início as atribuições do e-mail (`_atribuicoes_nuvem`, filtradas por `a["email"] == email`) e remove cada uma; depois de um erro, confere se a remoção valeu.
- Com sistema fora do ar, o `RetryConfig` repete o nó (`com_repeticao`); a leitura do estado faz a repetição pular o que já foi removido.
- `esteira/interpretacao.py`, `validar`: o e-mail vem do diretório (`consultar_colaborador`, situação `ativo`).

Por que não depende do modelo: o plano vem da política inteira e o e-mail vem do diretório. O modelo só indica o nome, que precisa estar no texto do RH e existir como colaborador ativo.

## Como rodar

### Pré-requisitos

- Python 3.12 ou superior.
- [uv](https://docs.astral.sh/uv/).
- Uma chave do Google AI Studio.

### Configuração

```bash
cp .env.example .env   # e preencha GOOGLE_API_KEY
uv sync
```

| Variável | Obrigatória | Padrão | Uso |
|---|---|---|---|
| `GOOGLE_API_KEY` | sim | — | chave do Google AI Studio |
| `ESTEIRA_MODELO` | não | `gemini-3.8-flash` | modelo do agente `interpretar` |
| `NIMBUS_SISTEMAS_URL` | não | `http://localhost:8100` | sistemas simulados |
| `NIMBUS_DIRETORIO_URL` | não | `http://localhost:8765/mcp` | servidor MCP do diretório |
| `ESTEIRA_BANCO` | não | `var/esteira.db` | banco SQLite de pedidos e trilha |

Sem `GOOGLE_API_KEY`, a API não sobe e diz o que falta.

### Subir os serviços

Em três terminais, a partir da raiz do projeto:

```bash
uv run nimbus-sistemas     # sistemas simulados em http://localhost:8100
uv run nimbus-diretorio    # diretório em http://localhost:8765/mcp
uv run esteira-api         # esteira em http://localhost:8000
```

### Uso

```bash
# Abrir um pedido (201)
curl -s -X POST localhost:8000/pedidos -H 'Content-Type: application/json' \
  -d '{"texto": "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma"}'
```

```json
{
  "pedido_id": "3f0c...",
  "situacao": "aguardando_resposta",
  "pendencia": {
    "id": "9b1e...",
    "tipo": "aprovacao",
    "mensagem": "Sofia Arantes, você aprova os acessos sensíveis de Beatriz Nunes?",
    "gestor": {"id": "g3", "nome": "Sofia Arantes", "email": "sofia.arantes@nimbus.dev"},
    "acessos_sensiveis": ["github:infraestrutura", "nuvem:deploy-producao"]
  },
  "pedido": {"tipo": "admissao", "pessoa": "Beatriz Nunes", "time": "plataforma", "cargo": "engenheiro-de-software", "nivel": "senior"},
  "acessos": {"criados": ["email:conta", "github:plataforma", "chat:geral", "..."], "revogados": []}
}
```

```bash
# Responder a pendência (200; 409 se não há pendência aberta com esse id; 422 se o formato não serve)
curl -s -X POST localhost:8000/pedidos/<pedido_id>/respostas -H 'Content-Type: application/json' \
  -d '{"pendencia_id": "<id da pendência>", "resposta": {"aprovado": true}}'

# Numa pendência dado_faltante, a resposta é texto:
#   {"pendencia_id": "...", "resposta": {"texto": "É do time de Dados"}}

# Consultar o pedido (200 ou 404): o mesmo objeto de cinco campos
curl -s localhost:8000/pedidos/<pedido_id>

# Consultar a trilha (200 ou 404): lista em ordem
curl -s localhost:8000/pedidos/<pedido_id>/trilha
```

Trecho do começo de uma trilha (a lista completa tem mais itens):

```json
[
  {"horario": "2026-03-10T09:00:00.512+00:00", "etapa": "pedido_recebido", "detalhe": {"texto": "Admissão da ..."}},
  {"horario": "2026-03-10T09:00:03.201+00:00", "etapa": "pedido_estruturado", "detalhe": {"extraido": {"...": "..."}, "validado": {"...": "..."}, "problemas": []}},
  {"horario": "2026-03-10T09:00:04.020+00:00", "etapa": "chamada_sistema", "detalhe": {"sistema": "email", "metodo": "POST", "caminho": "/email/contas", "status": 201, "resultado": "criado"}}
]
```

As etapas da trilha estão em [docs/specs/07-persistencia-e-trilha.md](docs/specs/07-persistencia-e-trilha.md). Erros vêm no formato `{"erro": "..."}`.

### Avisos

- As chamadas são síncronas: só devolvem quando o pedido conclui, falha ou para esperando resposta. Podem levar dezenas de segundos (modelo, escritas de cerca de 800 ms, repetições). Use timeout de cliente generoso. Se o cliente desistir no meio, a execução é interrompida e o pedido termina em `falhou`.
- Cota e disponibilidade do Gemini: o plano gratuito tem cota diária baixa por modelo (num dos projetos usados no desenvolvimento, 20 requisições por dia). Chaves novas não têm acesso a modelos antigos: o `gemini-2.5-flash` responde `404` para elas, e o pedido termina em `falhou`. O fluxo do avaliador chama o modelo uma vez por pedido aberto e uma vez por resposta de dado faltante, mais as repetições. Com a cota esgotada, o agente tenta 3 vezes e o pedido termina em `falhou`, em até alguns minutos. `ESTEIRA_MODELO` troca o modelo.

### Testes

```bash
uv run pytest
```

Rodam `tests/` (da solução) e `testes/` (do repositório base). Nenhum teste chama o Gemini: o modelo é trocado por um duplo.

### Roteiro do avaliador

[scripts/roteiro_avaliador.py](scripts/roteiro_avaliador.py) executa os passos 1 a 11 do fluxo do avaliador contra os serviços no ar e confere, em cada passo, a resposta da API, o `nimbus-verificar`, `GET /admin/estado`, `GET /admin/registro`, a trilha e o log do diretório. Com os sistemas e o diretório no ar:

```bash
uv run python scripts/roteiro_avaliador.py --subir-api
```

Com `--subir-api`, o script sobe a API, faz o reinício do passo 7 (Ctrl+C e o mesmo comando de novo) e a derruba no fim (log em `var/roteiro-api.log`). Sem a opção, usa a API já no ar; no passo 7, pede para parar a API, espera a porta 8000 ficar livre, pede para subir de novo e espera a API responder. Para no primeiro passo que falha e sai com código diferente de 0. O roteiro gasta cota do Gemini (ver Avisos).

**Estado da validação:** os passos 1 a 11 passaram numa execução única do roteiro com o Gemini real (`gemini-3.8-flash`), a API, os sistemas e o diretório reais: 106 verificações em 59 s, sem efeito duplicado. A mesma execução já tinha passado com o `gemini-2.5-flash`, o padrão anterior. Detalhes em [docs/pontos-em-aberto.md](docs/pontos-em-aberto.md).

## Limitações do framework

O que foi encontrado no ADK 2.15.1 e como foi contornado:

| Limitação | Contorno |
|---|---|
| Um agente usado como nó do workflow recebe só a saída do nó anterior, não o histórico da conversa. | A conversa com o RH fica em `ctx.state["conversa"]`, mantida por código, e o agente recebe a transcrição (`esteira/workflow.py`, `carregar_diretorio` e `registrar_resposta`; `esteira/interpretacao.py`, `transcricao`). |
| Resposta vazia do modelo não é erro: o agente termina sem saída e o nó seguinte recebe `None`. | `validar_pedido` (`esteira/workflow.py`) conta as saídas vazias e roteia para `repetir`; na terceira seguida, falha com erro explícito (`MAXIMO_DE_SAIDAS_VAZIAS`). |
| A saída do agente não chega ao plugin como saída de nó. | O pedido extraído é gravado na trilha pelo nó `validar` (etapa `pedido_estruturado`). |
| O plugin não tem gancho de início e fim de nó. | `on_event_callback`: evento com saída vira `no_concluido`, evento com código de erro vira `no_falhou` (`esteira/trilha.py`). |
| `after_run_callback` não é chamado quando a execução termina em exceção. | `Esteira._encerrar_com_falha` (`esteira/workflow.py`) grava `execucao_encerrada` e `pedido_falhou`. |
| Com `ResumabilityConfig` ligado, o ADK reemite a saída dos nós concluídos a cada retomada. | Não é usado: a retomada vem dos eventos da sessão persistida (`esteira/workflow.py`, `Esteira.__init__`). |
| Não há API pública para listar pausas abertas nem para responder a uma pausa. | A pendência é lida dos eventos `adk_request_input` (`esteira/workflow.py`, `_pendencia_do_evento`) e a resposta usa `create_request_input_response` e `REQUEST_INPUT_FUNCTION_CALL_NAME`, de módulos internos do ADK. A versão exata do ADK está fixada. |
| A contagem de tentativas do nó (`ctx.attempt_count`) não persiste entre retomadas. | `provisionar_sensiveis` grava `decisao_gestor` só na primeira tentativa da execução corrente; o plugin numera as tentativas por execução. |
| Quando um ramo esgota as tentativas, o ADK cancela os ramos irmãos. | O pedido termina em `falhou` com o motivo na trilha. Dentro de `provisionar_sensiveis`, `gather(return_exceptions=True)` deixa cada escrita terminar antes de repetir. Não há compensação automática. |
| O `SqliteSessionService` emite `DeprecationWarning` do `sqlite3` (parâmetro nomeado com sequência), que vira erro no Python 3.14. | Sem efeito no Python 3.12, usado pelo projeto. |

## Sobre

Solução do desafio "esteira de acessos" de um curso, a partir do repositório base [devfullcycle/mba-ia-desafio-esteira-de-acessos](https://github.com/devfullcycle/mba-ia-desafio-esteira-de-acessos). Especificações, tasks e pontos em aberto: [docs/INDEX.md](docs/INDEX.md).
