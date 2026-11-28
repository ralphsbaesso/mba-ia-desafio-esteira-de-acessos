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
