# Spec 03: Política de acessos e e-mail

## Objetivo

Calcular em código, de forma determinística, a lista de acessos de uma pessoa (Garantia 1) e o endereço de e-mail dela. O modelo não participa.

## Fonte

`dados/politica.json`, lido pela solução. Implementação própria: nada é importado de `nimbus/`.

## Modelo de acesso

Um acesso é o par `(sistema, recurso)`:

| Sistema | Recurso | Origem na política |
|---|---|---|
| `email` | `conta` | `email: true` |
| `github` | nome do time | `times_github` |
| `chat` | nome do canal | `canais` |
| `nuvem` | nome do papel | `papeis_nuvem` |

Representação textual usada na API e na trilha: `"<sistema>:<recurso>"`, por exemplo `github:infraestrutura`.

## Cálculo da admissão

`calcular_acessos(politica, time, nivel)`:

1. Soma os blocos `todos`, `por_time[time]` e `por_nivel[nivel]`, sem repetir itens e preservando a ordem.
2. Separa o resultado em dois grupos:
   - **sensíveis**: itens listados em `sensiveis` (por chave: `times_github`, `canais`, `papeis_nuvem`);
   - **comuns**: os demais.

Time ou nível ausente na política é erro de programação (o pedido já foi validado no diretório): o nó falha com mensagem clara.

Exemplo (`plataforma`, `senior`):

- comuns: `email:conta`, `github:plataforma`, `chat:geral`, `chat:avisos`, `chat:plataforma`, `nuvem:leitura-basica`, `nuvem:infra-leitura`, `nuvem:deploy-homolog`
- sensíveis: `github:infraestrutura`, `nuvem:deploy-producao`

## Plano de revogação (desligamento)

`planejar_revogacao(politica)` devolve o universo de recursos em que uma pessoa pode ter acesso, independente de time e nível:

- `times_github` e `canais`: a união dos valores de todos os blocos (`todos`, cada item de `por_time`, cada item de `por_nivel` e `sensiveis`), com a mesma função para as duas chaves;
- a conta de e-mail;
- na nuvem não há lista: revogam-se todas as atribuições que o sistema devolver para o e-mail.

## Endereço de e-mail

`montar_email(nome_completo)`:

1. remove acentos (NFKD), passa para minúsculas, apara espaços;
2. usa a primeira e a última palavra do nome;
3. devolve `primeiro.ultimo@nimbus.dev`.

Exemplos: `Carla Mendes` → `carla.mendes@nimbus.dev`; `José Antônio da Conceição` → `jose.conceicao@nimbus.dev`.

Nome com uma palavra só não gera e-mail: é tratado como dado faltante na validação (spec 02).

## Critérios de aceite

- Testes unitários cobrem: cada combinação de time e nível da política; separação de sensíveis; ausência de repetidos; e-mail com acentos e nomes compostos.
- O resultado bate com o que `uv run nimbus-verificar` espera para os mesmos time e nível.
