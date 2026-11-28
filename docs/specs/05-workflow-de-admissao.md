# Spec 05: Workflow de admissão

## Objetivo

Provisionar os acessos da política nos quatro sistemas em paralelo (Garantia 4) e criar os sensíveis só depois da aprovação do gestor (Garantia 2).

## Entrada

Pedido validado (spec 02) com `pessoa`, `time`, `cargo`, `nivel`, o e-mail calculado (spec 03) e o gestor do time, obtido por `consultar_time` no MCP.

## Nós

| Nó | Tipo | O que faz |
|---|---|---|
| `calcular_acessos` | código | Aplica a política (spec 03). Grava no estado os acessos comuns e os sensíveis. Registra na trilha. |
| `provisionar_email` | código + retry | Cria a conta, se a política manda. |
| `provisionar_github` | código + retry | Adiciona aos times comuns. |
| `provisionar_chat` | código + retry | Adiciona aos canais comuns. |
| `provisionar_nuvem` | código + retry | Atribui os papéis comuns. |
| `aprovar_sensiveis` | RequestInput | Pede a decisão do gestor quando há sensíveis. |
| `provisionar_sensiveis` | código + retry | Se aprovado, cria os sensíveis. |
| `juntar_admissao` | JoinNode | Espera os cinco ramos. |
| `concluir` | código | Marca `concluido`. |

## Paralelismo

`calcular_acessos` dispara os cinco ramos ao mesmo tempo: os quatro de sistema e o de aprovação. No registro dos sistemas, as chamadas a sistemas diferentes devem ter intervalos sobrepostos.

Cada nó de sistema usa o `RetryConfig` da spec 04 e é reentrante.

## Aprovação do gestor

- Sem acessos sensíveis: `aprovar_sensiveis` não pausa e devolve `{"aprovado": false, "motivo": "sem_sensiveis"}`; `provisionar_sensiveis` não chama nenhum sistema nem grava decisão, e devolve um resultado "nada a fazer". A junção recebe sempre os cinco ramos.
- Com sensíveis: `aprovar_sensiveis` emite um `RequestInput`. A pendência exposta na API é:

```json
{
  "id": "<interrupt_id>",
  "tipo": "aprovacao",
  "mensagem": "Sofia Arantes, você aprova os acessos sensíveis de Beatriz Nunes?",
  "gestor": {"nome": "Sofia Arantes", "email": "sofia.arantes@nimbus.dev"},
  "acessos_sensiveis": ["github:infraestrutura", "nuvem:deploy-producao"]
}
```

- O `RequestInput` pausa apenas o ramo da aprovação. A chamada à API devolve `aguardando_resposta` depois que os quatro ramos de sistema terminam, com os acessos comuns já criados.
- Resposta `{"aprovado": true}`: `provisionar_sensiveis` cria os sensíveis. Sistemas diferentes (GitHub e nuvem) são atendidos em paralelo dentro do nó.
- Resposta `{"aprovado": false}`: `provisionar_sensiveis` não cria nada. O pedido conclui sem erro.
- `provisionar_sensiveis` recebe a resposta e grava a decisão na trilha (etapa `decisao_gestor`) com o gestor e os acessos, antes de qualquer chamada.

## Conclusão

`acessos.criados` é preenchido recurso a recurso pelos clientes dos sistemas (spec 04), no formato `"<sistema>:<recurso>"`. Enquanto o pedido espera o gestor, a lista já traz os acessos comuns criados.

`concluir` grava `situacao = concluido` e o item `pedido_concluido` na trilha.

## Falha

Se um ramo esgotar as tentativas, o ADK cancela os ramos irmãos e a execução levanta a exceção. A API grava `situacao = falhou` e fecha a pendência, se houver (spec 08).

Os acessos já criados permanecem nos sistemas e em `acessos.criados`; a trilha registra o erro. Não há compensação automática. Um ramo cancelado no meio de uma escrita pode ter criado um acesso que não chegou a ser listado: as chamadas da trilha mostram até onde ele foi.

## Reinício da API

A pausa da aprovação precisa sobreviver ao reinício: o estado do workflow fica na sessão persistida do ADK (spec 07) e a retomada continua do ramo pausado, sem repetir os ramos já concluídos (todo nó devolve saída, spec 01).

## Critérios de aceite

- Admissão sem sensíveis conclui sem pendência e o verificador sai com 0.
- Admissão com sensíveis devolve pendência `aprovacao` que identifica o gestor, com os comuns criados e os sensíveis ausentes.
- Recusa: conclui; verificador com `--sem-sensiveis` sai com 0.
- Aprovação depois de reiniciar a API: conclui; verificador sem a flag sai com 0.
- Registro mostra sobreposição entre chamadas de sistemas diferentes.
