# Spec 06: Workflow de desligamento

## Objetivo

Deixar a pessoa sem nenhum acesso nos quatro sistemas, inclusive os sensíveis, sem tocar em ninguém mais (Garantia 5).

## Entrada

Pedido validado do tipo `desligamento`, com o e-mail da pessoa vindo do diretório (spec 02).

## Roteamento

O nó `validar` roteia pelo tipo do pedido: `admissao` segue para `calcular_acessos` (spec 05) e `desligamento` segue para `planejar_revogacao`.

## Nós

| Nó | Tipo | O que faz |
|---|---|---|
| `planejar_revogacao` | código | Monta o universo de times e canais a partir da política (spec 03). Registra na trilha. |
| `revogar_email` | código + retry | Remove a conta. |
| `revogar_github` | código + retry | Remove a pessoa de cada time do plano em que ela está. |
| `revogar_chat` | código + retry | Remove a pessoa de cada canal do plano em que ela está. |
| `revogar_nuvem` | código + retry | Remove todas as atribuições listadas para o e-mail. |
| `juntar_desligamento` | JoinNode | Espera os quatro ramos. |
| `concluir` | código | Marca `concluido`. |

## Regras

- Os quatro ramos rodam em paralelo.
- Não há aprovação do gestor no desligamento.
- Cada nó usa o `RetryConfig` e as operações reentrantes da spec 04: com um sistema fora do ar, o fluxo insiste até concluir.
- A revogação consulta o estado real de cada sistema antes de remover. Não depende de saber o time e o nível que a pessoa tinha.
- Toda chamada usa o e-mail exato da pessoa. Nada de outra pessoa é removido.

## Conclusão

`acessos.revogados` é preenchido recurso a recurso pelos clientes dos sistemas (spec 04), no formato `"<sistema>:<recurso>"`. Uma remoção que gravou e respondeu erro entra na lista, pela confirmação depois de erro. `acessos.criados` fica vazio.

`concluir` grava `situacao = concluido` e o item `pedido_concluido` na trilha.

## Critérios de aceite

- `Desligamento do Marcos Vieira, último dia 30/04.` conclui e `uv run nimbus-verificar --pessoa marcos.vieira@nimbus.dev --desligado` sai com 0.
- `GET /admin/estado?email=priscila.alencar@nimbus.dev` é idêntico antes e depois.
- Com `{"email": {"modo": "indisponivel", "vezes": 2}}`, o desligamento da Priscila Alencar conclui e o verificador sai com 0.
- Repetir a revogação não gera novas escritas.
