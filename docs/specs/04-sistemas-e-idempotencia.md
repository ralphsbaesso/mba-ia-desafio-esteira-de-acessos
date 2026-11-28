# Spec 04: Clientes dos sistemas e idempotência

## Objetivo

Garantir que cada acesso é criado ou revogado uma única vez (Garantia 3), mesmo com sistema indisponível (`503`) ou que grava e responde erro (`504`). Nenhuma chamada no registro dos sistemas pode ter efeito `duplicado`.

## Princípios

1. **Operação reentrante**: cada operação pode ser repetida do início sem efeito colateral. A repetição é a forma de tratar falha.
2. **Nunca criar para limpar depois.** A duplicidade é evitada antes da escrita.
3. **Leituras não falham por injeção de falha** (as falhas valem só para escritas). Por isso a leitura é a fonte da verdade depois de um erro.
4. **Toda chamada HTTP é registrada na trilha** com sistema, método, caminho, status e resultado (spec 07).

## Estratégia por sistema: criação

| Sistema | Chamada | Como fica idempotente |
|---|---|---|
| E-mail | `POST /email/contas` | `201` e `409` são sucesso. Repetir é seguro. |
| GitHub | `PUT /github/times/{time}/membros/{email}` | Idempotente por natureza. `200` é sucesso. |
| Chat | `POST /chat/canais/{canal}/membros` | Antes, `GET` do canal: se a pessoa já tem registro, não chama (sem a mesma chave, o sistema registraria a chamada como `duplicado`). Senão, `POST` com `Idempotency-Key` determinística `"{pedido_id}:{canal}:{email}"`, que cobre a janela entre a leitura e a escrita. `201` e `200` são sucesso. |
| Nuvem | `POST /nuvem/papeis` | Sem chave. Antes de **cada** tentativa, `GET /nuvem/papeis?email=`: se o papel já está atribuído, não chama. |

No caso `grava_e_falha` da nuvem: o `POST` grava e responde `504`; o cliente lê as atribuições, encontra o papel e conta a operação como feita (ver "Confirmação depois de erro"). Se a leitura não confirmar, o nó é repetido e o `GET` do início da nova tentativa impede o reenvio de algo que já existe.

## Estratégia por sistema: revogação

| Sistema | Chamada | Como fica idempotente |
|---|---|---|
| E-mail | `DELETE /email/contas/{email}` | `GET /email/contas` antes: só chama se a conta existe. `204` e `404` são sucesso. |
| GitHub | `DELETE /github/times/{time}/membros/{email}` | Para cada time do plano de revogação, `GET` dos membros: só chama onde a pessoa está. |
| Chat | `DELETE /chat/canais/{canal}/membros/{email}` | Para cada canal do plano, `GET`: só chama onde há registro da pessoa. |
| Nuvem | `DELETE /nuvem/papeis/{id}` | `GET /nuvem/papeis?email=` e um `DELETE` por atribuição. `204` e `404` são sucesso. |

A revogação sempre usa o e-mail exato da pessoa: nenhum recurso de outra pessoa é tocado.

## Confirmação depois de erro

Quando uma escrita responde `5xx` ou estoura o timeout, o cliente lê o estado do recurso antes de desistir da tentativa:

- o efeito já está aplicado (acesso existe na criação, ou não existe mais na revogação) → a operação conta como feita (`criado` ou `removido`) e não levanta erro;
- o efeito não está aplicado → levanta `SistemaIndisponivel` e o nó é repetido.

É isso que mantém `acessos.criados` e `acessos.revogados` corretos quando o sistema grava e responde erro.

## Erros e repetição

- Respostas `5xx`, `408`, `429`, timeout, erro de conexão e corpo de resposta fora do formato levantam `SistemaIndisponivel`.
- Respostas `4xx` inesperadas (ex.: `422`) levantam `ErroDeSistema`, que **não** é repetido.
- A repetição é feita pelo `RetryConfig` do ADK no nó de cada sistema (specs 05 e 06), restrita a `SistemaIndisponivel`, com espera crescente.
- Parâmetros: `RetryConfig(max_attempts=8, initial_delay=0.5, backoff_factor=2.0, max_delay=5.0, jitter=0.0, exceptions=[SistemaIndisponivel])`. `max_attempts` inclui a primeira chamada. Cobre com folga os cenários do avaliador (3 falhas seguidas no chat, 2 no e-mail).
- Cada tentativa que falha é escrita no log da aplicação (nível WARNING) com pedido, sistema e erro.
- Timeout por chamada HTTP: 10 s.
- Esgotadas as tentativas, o pedido termina com `situacao = falhou` e a trilha explica o motivo.

Dentro de um nó, os recursos do mesmo sistema são tratados em sequência. O paralelismo exigido é entre sistemas (spec 05).

## Resultado de cada operação

Cada operação devolve, por recurso, um de: `criado`, `ja_existia`, `removido`, `nao_encontrado`.

Assim que um recurso é resolvido, o resultado é gravado na tabela `pedidos` (spec 07): `criado` e `ja_existia` entram em `acessos.criados`; `removido` entra em `acessos.revogados`. A gravação é por recurso e sem repetir itens, e não espera o fim do nó. Por isso a lista está certa também quando o pedido está pausado ou falhou.

O nó devolve um dicionário com o sistema e os resultados (nunca vazio).

## Critérios de aceite

- Testes contra os sistemas simulados com falhas ligadas:
  - chat `indisponivel` por 3 chamadas → um registro por canal ao final;
  - nuvem `grava_e_falha` por 1 chamada → uma atribuição por papel;
  - e-mail `indisponivel` por 2 chamadas na revogação → conta removida.
- Em todos os casos, `GET /admin/registro` não tem nenhum efeito `duplicado`.
- Rodar a mesma operação duas vezes não gera nova escrita na segunda.
