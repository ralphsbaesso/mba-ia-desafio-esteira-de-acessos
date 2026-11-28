# Pontos em aberto

Dúvidas, limites conhecidos e decisões tomadas sem confirmação. Servem para a reavaliação final.

| # | Ponto | Situação | Onde |
|---|---|---|---|
| 1 | Pedido que cita mais de uma pessoa não é suportado: vale a pessoa extraída pelo modelo, se o nome estiver no texto. | Limite conhecido | spec 02 |
| 2 | Admissão de quem já está ativo no diretório não é barrada (fora de escopo no enunciado). | Decisão: não tratar | spec 02 |
| 3 | Limites da conferência literal do pedido: mensagem com palavras de admissão e de desligamento gera pergunta; "Sr." como tratamento conta como sênior se o modelo devolver esse nível; nome que começa ou termina com palavra de tipo é recusado. | Limite conhecido | spec 02 |
| 4 | Nome de pessoa: sobrenome igual a nível ou a time (ex.: "Carlos Alberto Júnior") e inicial abreviada (ex.: "Ana M. Souza") são recusados na admissão, e a mesma resposta volta a ser recusada. Mensagem que cita dois times, cargos ou níveis gera pergunta. | Limite conhecido (direção segura) | spec 02 |
| 5 | Texto que nega ou cancela um desligamento ("cancelar o desligamento do Marcos") contém a palavra de tipo e o nome. A conferência literal não entende negação: a proteção é a instrução do agente, que devolve tipo nulo nesses casos. O desligamento roda sem aprovação humana, como no enunciado. | Limite conhecido | spec 02 |
| 6 | Se um ramo esgota as tentativas, o ADK cancela os ramos irmãos. Um ramo cancelado no meio de uma escrita pode ter criado um acesso que não aparece em `acessos.criados`. | Limite conhecido, sem compensação | spec 05 |
| 7 | Na revogação, se o sistema remove e responde erro e a leitura de confirmação também falha, a repetição encontra o recurso ausente e ele não entra em `acessos.revogados` (o estado do sistema fica correto; a trilha mostra a chamada). As leituras dos sistemas simulados não falham. | Limite conhecido | spec 04 |
| 8 | O desligamento confere a pessoa no diretório, que é somente leitura. Quem foi admitido pela esteira e ainda não está no diretório não pode ser desligado: o fluxo pergunta ao RH e não revoga nada. | Aceito para o escopo | spec 06 |
| 9 | No GitHub e no chat, o desligamento revoga os times e canais que aparecem na política. Acesso concedido fora da política não é removido. Na nuvem, tudo o que o sistema devolver para o e-mail é removido. | Como pede o enunciado | spec 06 |
| 10 | Sessões do ADK e dados da esteira ficam em dois arquivos SQLite, sem transação comum. Uma queda entre o fim do workflow e a gravação do pedido pode deixar os dois divergentes. | Aceito para o escopo | spec 07 |
| 11 | A trilha é pública na API e guarda o texto técnico dos erros (`pedido_falhou.erro`, `no_falhou.mensagem`), útil para auditoria. Nenhum cabeçalho ou chave é gravado, mas a mensagem de erro de uma dependência é repassada como veio. | Aceito para o escopo (API local, sem autenticação) | spec 07 |
| 12 | Renomear nós do grafo deixa órfãos os pedidos que esperam resposta. | Aceito para o escopo | spec 01 |
| 13 | Se o processo cair entre o fechamento da pendência e a retomada, o pedido fica em `aguardando_resposta` sem pendência aberta. Reinício durante a execução está fora de escopo no enunciado. | Aceito para o escopo | spec 08 |
| 14 | Limitações do ADK 2.15.1 e os contornos: ver a seção "Limitações do framework" do [README](../README.md#limitações-do-framework). | Limitação do framework, contornada | README |
| 15 | Validação com o Gemini real. Os passos 1 a 11 do fluxo do avaliador passaram numa execução única do roteiro com o Gemini real (106 verificações em 67 s). A cota diária do plano gratuito é de 20 requisições e o fluxo usa cerca de 12: duas execuções completas no mesmo dia não cabem. Com a cota esgotada, o tempo até o pedido terminar em `falhou` depende de como o Gemini recusa: a cota diária (`429`) recusa na hora, e o pedido falha em cerca de 25 s, só com as esperas entre as 3 tentativas; com alta demanda (`503`), cada tentativa também demora, e o pedido pode levar alguns minutos. | Validado; cota é limite conhecido | `scripts/roteiro_avaliador.py` |
