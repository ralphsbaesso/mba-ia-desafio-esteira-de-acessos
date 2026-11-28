# Spec 07: Persistência e trilha de auditoria

## Objetivo

Fazer o pedido e a trilha sobreviverem ao reinício da API, e registrar tudo o que explica uma mudança de acesso.

## Armazenamento

Tudo em SQLite, dentro de `var/` (já ignorado pelo Git). A pasta é criada na inicialização.

| Dado | Onde |
|---|---|
| Sessões e eventos do ADK | `SqliteSessionService` do ADK em `var/sessoes.db` (não exige dependência extra) |
| Pedidos e trilha | `ESTEIRA_BANCO` (`var/esteira.db`) |

A retomada depois do reinício vem da sessão persistida: o ADK reconstrói o estado do workflow pelos eventos gravados e pelos nomes dos nós. A opção `ResumabilityConfig` do `App` não é usada: a retomada não depende dela e, ligada, ela reemite a saída dos nós já concluídos a cada retomada, o que duplicaria itens na trilha.

O banco da esteira é escrito por ramos paralelos. Usa uma conexão única, com `journal_mode=WAL` e `busy_timeout`, e escrita assíncrona, para não travar o laço de eventos nem falhar por banco ocupado.

Acrescentar um item a `acessos` é uma operação atômica: leitura, alteração e gravação acontecem sob uma trava única (`asyncio.Lock`) ou em um único comando SQL. Sem isso, dois ramos paralelos se sobrescrevem e a lista perde itens.

### Tabela `pedidos`

| Coluna | Conteúdo |
|---|---|
| `pedido_id` | identificador (o mesmo da sessão do ADK) |
| `situacao` | `aguardando_resposta`, `concluido` ou `falhou` |
| `pendencia` | JSON da pendência atual ou nulo |
| `pedido` | JSON do pedido estruturado ou nulo |
| `acessos` | JSON `{"criados": [...], "revogados": [...]}` |
| `criado_em`, `atualizado_em` | horários ISO 8601 em UTC |

É a fonte das respostas da API. `situacao` e `pendencia` são atualizadas ao fim de cada execução ou retomada; `pedido` a cada validação (spec 02); `acessos` a cada recurso resolvido (spec 04).

### Tabela `trilha`

| Coluna | Conteúdo |
|---|---|
| `id` | sequencial, define a ordem |
| `pedido_id` | pedido |
| `horario` | ISO 8601 em UTC, com milissegundos |
| `etapa` | nome da etapa |
| `detalhe` | JSON |

Cada item é gravado no momento em que acontece (commit imediato), para não se perder em caso de queda.

## Etapas da trilha

| Etapa | Quando | Detalhe |
|---|---|---|
| `pedido_recebido` | abertura | texto original |
| `consulta_diretorio` | cada chamada MCP | ferramenta, argumentos, resumo do resultado |
| `pedido_estruturado` | a cada extração e validação | pedido extraído, pedido validado, problemas |
| `pergunta_rh` | pendência `dado_faltante` criada | id da pendência, mensagem |
| `resposta_rh` | resposta recebida | id da pendência, texto |
| `acessos_calculados` | política aplicada | comuns e sensíveis |
| `aprovacao_solicitada` | pendência `aprovacao` criada | gestor, acessos sensíveis |
| `decisao_gestor` | resposta recebida | gestor, `aprovado`, acessos |
| `chamada_sistema` | cada chamada HTTP aos sistemas | sistema, método, caminho, status, resultado (e o erro, quando falha) |
| `no_concluido` / `no_falhou` | um nó terminou ou uma tentativa falhou | nome e caminho do nó, tentativa, erro quando houver |
| `execucao_iniciada` / `execucao_encerrada` | início e fim de cada execução ou retomada do workflow | id da invocação |
| `pedido_concluido` / `pedido_falhou` | fim | acessos criados e revogados, ou o erro |

## Quem grava

- **Plugin do ADK** (`BasePlugin`), registrado no `App`. O ADK não tem gancho de início e fim de nó, então o plugin usa os que existem: `before_run_callback` e `after_run_callback` para as execuções, e `on_event_callback` para os nós (evento com saída vira `no_concluido`; evento com código de erro vira `no_falhou`). Uma tentativa que falha e depois é repetida com sucesso gera `no_falhou` e não muda a situação do pedido. Quando a execução termina em exceção, o ADK não chama `after_run_callback`: nesse caso `execucao_encerrada` é gravado pela API, junto com `pedido_falhou` (spec 08).
- **Código dos nós e dos clientes**: os itens de negócio (`pedido_estruturado`, `chamada_sistema`, perguntas, decisões). A saída do agente não chega ao plugin como saída de nó, por isso o pedido extraído é gravado pelo nó `validar`.

O `pedido_id` chega a quem grava pelo contexto do ADK (id da sessão).

A trilha não guarda segredos: nenhum cabeçalho de autenticação nem a chave da API.

## Log da aplicação

Além da trilha, a API escreve no terminal (módulo `logging`): WARNING para cada tentativa que falhou e ERROR para pedido que falhou, com `pedido_id`, sistema e erro, sem segredo.

## Critérios de aceite

- Depois de reiniciar a API, `GET /pedidos/{id}` devolve a mesma pendência e `GET /pedidos/{id}/trilha` devolve os itens anteriores.
- A trilha de uma admissão aprovada contém o pedido estruturado, a decisão do gestor e cada chamada aos sistemas com status e resultado.
- Uma tentativa que falhou (ex.: `503`) aparece na trilha, seguida da tentativa que deu certo.
