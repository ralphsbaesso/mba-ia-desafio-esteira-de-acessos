# Pontos em aberto

Dúvidas, limites conhecidos e decisões tomadas sem confirmação. Servem para a reavaliação final.

| # | Ponto | Situação | Onde |
|---|---|---|---|
| 2 | Pedido que cita mais de uma pessoa não é suportado: vale a pessoa extraída pelo modelo, se o nome estiver no texto. | Limite conhecido | spec 02 |
| 3 | Admissão de quem já está ativo no diretório não é barrada (fora de escopo no enunciado). | Decisão: não tratar | spec 02 |
| 4 | Se um ramo esgota as tentativas, o ADK cancela os ramos irmãos. Um ramo cancelado no meio de uma escrita pode ter criado um acesso que não aparece em `acessos.criados`. | Limite conhecido, sem compensação | spec 05 |
| 5 | Sessões do ADK e dados da esteira ficam em dois arquivos SQLite, sem transação comum. Uma queda entre o fim do workflow e a gravação do pedido pode deixar os dois divergentes. | Aceito para o escopo | spec 07 |
| 6 | Renomear nós do grafo deixa órfãos os pedidos que esperam resposta. | Aceito para o escopo | spec 01 |
| 8 | Se o processo cair entre o fechamento da pendência e a retomada, o pedido fica em `aguardando_resposta` sem pendência aberta. Reinício durante a execução está fora de escopo no enunciado. | Aceito para o escopo | spec 08 |
| 9 | Na revogação, se o sistema remove e responde erro e a leitura de confirmação também falha, a repetição encontra o recurso ausente e ele não entra em `acessos.revogados` (o estado do sistema fica correto; a trilha mostra a chamada). As leituras dos sistemas simulados não falham. | Limite conhecido | spec 04 |
| 10 | Limites da conferência literal do pedido: mensagem com palavras de admissão e de desligamento gera pergunta; "Sr." como tratamento conta como sênior se o modelo devolver esse nível; nome que começa ou termina com palavra de tipo é recusado. | Limite conhecido | spec 02 |
| 11 | Nome de pessoa: sobrenome igual a nível ou a time (ex.: "Carlos Alberto Júnior") e inicial abreviada (ex.: "Ana M. Souza") são recusados na admissão, e a mesma resposta volta a ser recusada. Mensagem que cita dois times, cargos ou níveis gera pergunta. | Limite conhecido (direção segura) | spec 02 |
| 12 | O ADK não expõe API pública para "pausas abertas" nem para responder a uma pausa: a pendência é lida dos eventos `adk_request_input` emitidos na execução, e a resposta usa `create_request_input_response` e `REQUEST_INPUT_FUNCTION_CALL_NAME`, de módulos privados do ADK (`_workflow_hitl_utils`, `_function_call_names`). Uma troca de versão pode quebrar esses imports; a versão exata está fixada. | Limitação do framework, contornada | `esteira/workflow.py` |
| 13 | A contagem de tentativas do nó (`ctx.attempt_count`) não persiste entre retomadas. `provisionar_sensiveis` grava `decisao_gestor` só na primeira tentativa da execução corrente. | Limitação do framework | `esteira/workflow.py` |
| 14 | O `SqliteSessionService` do ADK 2.15.1 emite `DeprecationWarning` do `sqlite3` (parâmetro nomeado com sequência), que vira erro no Python 3.14. O projeto usa Python 3.12. | Limitação do framework, sem efeito hoje | spec 07 |
| 15 | Texto que nega ou cancela um desligamento ("cancelar o desligamento do Marcos") contém a palavra de tipo e o nome. A conferência literal não entende negação: a proteção é a instrução do agente, que devolve tipo nulo nesses casos. O desligamento roda sem aprovação humana, como no enunciado. | Limite conhecido | spec 02 |
| 16 | O desligamento confere a pessoa no diretório, que é somente leitura. Quem foi admitido pela esteira e ainda não está no diretório não pode ser desligado: o fluxo pergunta ao RH e não revoga nada. | Aceito para o escopo | spec 06 |
| 17 | No GitHub e no chat, o desligamento revoga os times e canais que aparecem na política. Acesso concedido fora da política não é removido. Na nuvem, tudo o que o sistema devolver para o e-mail é removido. | Como pede o enunciado | spec 06 |
| 18 | A trilha é pública na API e guarda o texto técnico dos erros (`pedido_falhou.erro`, `no_falhou.mensagem`), útil para auditoria. Nenhum cabeçalho ou chave é gravado, mas a mensagem de erro de uma dependência é repassada como veio. | Aceito para o escopo (API local, sem autenticação) | spec 07 |
| 19 | Cota do Gemini: no plano gratuito, o `gemini-2.5-flash` tinha limite de 20 requisições por dia no projeto usado no desenvolvimento. O fluxo do avaliador faz cerca de 12 chamadas. Com a cota esgotada, o agente repete 3 vezes (cerca de 2,5 minutos) e o pedido termina em `falhou`. O modelo é configurável por `ESTEIRA_MODELO`. | Atenção ao validar | spec 01 |
