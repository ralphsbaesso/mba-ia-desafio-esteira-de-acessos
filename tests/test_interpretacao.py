import pytest

from esteira.interpretacao import (
    CHAVE_CATALOGO,
    PedidoExtraido,
    Problema,
    acrescentar_pergunta,
    acrescentar_resposta,
    carregar_catalogo,
    criar_agente,
    iniciar_conversa,
    montar_instrucao,
    montar_pergunta,
    normalizar,
    palavras,
    radical,
    texto_do_rh,
    transcricao,
    validar,
    _nega_ou_cancela,
)

GESTORES = {
    "pagamentos": "Helena Braga",
    "risco": "Otávio Lins",
    "plataforma": "Sofia Arantes",
    "dados": "Caio Ferraz",
}


class DiretorioDuble:
    """Mesmos dados de dados/diretorio.json, escritos à mão, com a busca do servidor MCP."""

    times = [
        {"id": id_, "nome": id_.capitalize(), "gestor": {"nome": nome, "email": f"{nome}@x"}}
        for id_, nome in GESTORES.items()
    ]
    cargos = [
        {"id": "engenheiro-de-software", "nome": "Engenheiro de software"},
        {"id": "engenheiro-de-dados", "nome": "Engenheiro de dados"},
        {"id": "analista-de-produto", "nome": "Analista de produto"},
    ]
    niveis = ["junior", "pleno", "senior"]
    colaboradores = [
        {"nome": "Marcos Vieira", "email": "marcos.vieira@nimbus.dev", "situacao": "ativo"},
        {"nome": "Priscila Alencar", "email": "priscila.alencar@nimbus.dev", "situacao": "ativo"},
    ]

    def __init__(self):
        self.chamadas = []

    async def listar_times(self):
        self.chamadas.append(("listar_times",))
        return {"times": self.times}

    async def consultar_time(self, nome_ou_id):
        self.chamadas.append(("consultar_time", nome_ou_id))
        for time in self.times:
            if normalizar(nome_ou_id) in (normalizar(time["id"]), normalizar(time["nome"])):
                return {"encontrado": True, **time}
        return {"encontrado": False}

    async def listar_cargos(self):
        self.chamadas.append(("listar_cargos",))
        return {"cargos": self.cargos, "niveis": self.niveis}

    async def consultar_colaborador(self, nome_ou_email):
        self.chamadas.append(("consultar_colaborador", nome_ou_email))
        for pessoa in self.colaboradores:
            if normalizar(nome_ou_email) in (normalizar(pessoa["nome"]), normalizar(pessoa["email"])):
                return {"encontrado": True, **pessoa}
        return {"encontrado": False}


@pytest.fixture
def diretorio():
    return DiretorioDuble()


def admissao(pessoa, time, cargo, nivel):
    return {"tipo": "admissao", "pessoa": pessoa, "time": time, "cargo": cargo, "nivel": nivel}


CARLA = "Admissão da Carla Mendes, engenheira de software plena no time de Risco, início em 10/03."
RODRIGO = "Admissão do Rodrigo Salles como analista de produto pleno, começa semana que vem."
BEATRIZ = "Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma, entra dia 01/04."
TIAGO = "Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma."
RENATA = "Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos."
PERGUNTA_TIME_RODRIGO = "Qual é o time do Rodrigo Salles?"


# --- Conversa ------------------------------------------------------------------


def test_conversa_separa_texto_do_rh_e_transcricao():
    conversa = iniciar_conversa(RODRIGO)
    conversa = acrescentar_pergunta(conversa, PERGUNTA_TIME_RODRIGO)
    conversa = acrescentar_resposta(conversa, "É do time de Dados")

    assert conversa == [
        {"autor": "rh", "texto": RODRIGO},
        {"autor": "esteira", "texto": PERGUNTA_TIME_RODRIGO},
        {"autor": "rh", "texto": "É do time de Dados"},
    ]
    assert texto_do_rh(conversa) == f"{RODRIGO}\nÉ do time de Dados"
    assert transcricao(conversa) == (
        f"RH: {RODRIGO}\nEsteira: {PERGUNTA_TIME_RODRIGO}\nRH: É do time de Dados"
    )


@pytest.mark.parametrize(
    "palavra, esperado",
    [
        ("engenheira", "engenheir"),
        ("engenheiro", "engenheir"),
        ("pagamentos", "pagament"),
        ("plena", "plen"),
        ("dados", "dad"),
        ("de", "de"),
    ],
)
def test_radical(palavra, esperado):
    assert radical(palavra) == esperado


# --- Fluxo do avaliador com a extração correta ---------------------------------


@pytest.mark.parametrize(
    "texto, extraido, gestor",
    [
        (CARLA, admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno"), "Otávio Lins"),
        (BEATRIZ, admissao("Beatriz Nunes", "plataforma", "engenheiro-de-software", "senior"), "Sofia Arantes"),
        (TIAGO, admissao("Tiago Prado", "plataforma", "engenheiro-de-software", "senior"), "Sofia Arantes"),
        (RENATA, admissao("Renata Duarte", "pagamentos", "analista-de-produto", "junior"), "Helena Braga"),
    ],
)
async def test_admissoes_do_avaliador_validam(diretorio, texto, extraido, gestor):
    resultado = await validar(extraido, iniciar_conversa(texto), diretorio)

    assert resultado.valido
    assert resultado.pedido == extraido
    assert resultado.gestor["nome"] == gestor
    primeiro, *_, ultimo = extraido["pessoa"].lower().split()
    assert resultado.email == f"{primeiro}.{ultimo}@nimbus.dev"


async def test_extracao_com_texto_como_escrito_vira_id_canonico(diretorio):
    extraido = admissao("Carla Mendes", "Risco", "engenheira de software", "plena")

    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert resultado.pedido == admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno")


async def test_rodrigo_sem_time_pergunta_o_time(diretorio):
    extraido = {"tipo": "admissao", "pessoa": "Rodrigo Salles", "cargo": "analista-de-produto", "nivel": "pleno"}

    resultado = await validar(extraido, iniciar_conversa(RODRIGO), diretorio)

    assert resultado.problemas == [Problema("time", "faltando")]
    assert resultado.pedido == admissao("Rodrigo Salles", None, "analista-de-produto", "pleno")
    catalogo = await carregar_catalogo(diretorio)
    assert montar_pergunta(resultado.problemas[0], resultado.pedido, catalogo, RODRIGO) == (
        PERGUNTA_TIME_RODRIGO
    )


async def test_rodrigo_responde_juridico_e_depois_dados(diretorio):
    conversa = acrescentar_pergunta(iniciar_conversa(RODRIGO), PERGUNTA_TIME_RODRIGO)
    conversa = acrescentar_resposta(conversa, "É do time Jurídico")

    resultado = await validar(
        admissao("Rodrigo Salles", "Jurídico", "analista-de-produto", "pleno"), conversa, diretorio
    )

    assert resultado.problemas == [Problema("time", "inexistente", "Jurídico")]
    catalogo = await carregar_catalogo(diretorio)
    pergunta = montar_pergunta(resultado.problemas[0], resultado.pedido, catalogo, texto_do_rh(conversa))
    assert pergunta == (
        'O time "Jurídico" não existe no diretório. Os times são: Pagamentos, Risco, '
        "Plataforma, Dados. Qual é o time do Rodrigo Salles?"
    )

    conversa = acrescentar_resposta(acrescentar_pergunta(conversa, pergunta), "É do time de Dados")
    resultado = await validar(
        admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno"), conversa, diretorio
    )

    assert resultado.valido
    assert resultado.pedido == admissao("Rodrigo Salles", "dados", "analista-de-produto", "pleno")
    assert resultado.gestor["nome"] == "Caio Ferraz"
    assert resultado.email == "rodrigo.salles@nimbus.dev"


async def test_juridico_recusado_mesmo_que_o_modelo_devolva_time_valido(diretorio):
    conversa = acrescentar_pergunta(iniciar_conversa(RODRIGO), PERGUNTA_TIME_RODRIGO)
    conversa = acrescentar_resposta(conversa, "É do time Jurídico")

    resultado = await validar(
        admissao("Rodrigo Salles", "risco", "analista-de-produto", "pleno"), conversa, diretorio
    )

    assert resultado.problemas == [Problema("time", "faltando")]
    assert resultado.pedido["time"] is None


@pytest.mark.parametrize(
    "texto, pessoa, email",
    [
        ("Desligamento do Marcos Vieira, último dia 30/04.", "Marcos Vieira", "marcos.vieira@nimbus.dev"),
        ("Desligamento da Priscila Alencar.", "Priscila Alencar", "priscila.alencar@nimbus.dev"),
    ],
)
async def test_desligamentos_do_avaliador_usam_o_email_do_diretorio(diretorio, texto, pessoa, email):
    resultado = await validar(
        {"tipo": "desligamento", "pessoa": pessoa}, iniciar_conversa(texto), diretorio
    )

    assert resultado.valido
    assert resultado.pedido == {"tipo": "desligamento", "pessoa": pessoa, "time": None, "cargo": None, "nivel": None}
    assert resultado.email == email
    assert resultado.gestor is None
    assert ("consultar_colaborador", pessoa) in diretorio.chamadas


async def test_desligamento_ignora_time_cargo_e_nivel_extraidos(diretorio):
    texto = "Desligamento do Marcos Vieira, engenheiro de software sênior de Pagamentos."
    extraido = {"tipo": "desligamento", "pessoa": "Marcos Vieira", "time": "pagamentos", "cargo": "engenheiro-de-software", "nivel": "senior"}

    resultado = await validar(extraido, iniciar_conversa(texto), diretorio)

    assert resultado.valido
    assert resultado.pedido["time"] is resultado.pedido["cargo"] is resultado.pedido["nivel"] is None


async def test_desligamento_de_pessoa_inexistente(diretorio):
    texto = "Desligamento do Fulano de Tal."

    resultado = await validar(
        PedidoExtraido(tipo="desligamento", pessoa="Fulano de Tal"), iniciar_conversa(texto), diretorio
    )

    assert resultado.problemas == [Problema("pessoa", "nao_encontrado", "Fulano de Tal")]
    assert resultado.pedido["pessoa"] is None
    assert resultado.email is None
    assert montar_pergunta(resultado.problemas[0], resultado.pedido, {}) == (
        'Não encontrei "Fulano de Tal" entre os colaboradores ativos. '
        "Qual é o nome completo ou o e-mail da pessoa?"
    )


async def test_desligamento_pelo_email_informado(diretorio):
    conversa = acrescentar_pergunta(iniciar_conversa("Desligamento do Marcos."), "Qual é o nome completo da pessoa?")
    conversa = acrescentar_resposta(conversa, "marcos.vieira@nimbus.dev")

    resultado = await validar(
        {"tipo": "desligamento", "pessoa": "marcos.vieira@nimbus.dev"}, conversa, diretorio
    )

    assert resultado.valido
    assert resultado.pedido["pessoa"] == "Marcos Vieira"
    assert resultado.email == "marcos.vieira@nimbus.dev"


# --- O que não está no texto do RH vira problema -------------------------------


@pytest.mark.parametrize(
    "extraido, problema",
    [
        (admissao("Carla Mendes", "pagamentos", "engenheiro-de-software", "pleno"), Problema("time", "faltando")),
        (admissao("Carla Mendes", "risco", "analista-de-produto", "pleno"), Problema("cargo", "faltando")),
        (admissao("Carla Mendes", "risco", "engenheiro-de-software", "senior"), Problema("nivel", "faltando")),
        (admissao("Carla Souza", "risco", "engenheiro-de-software", "pleno"), Problema("pessoa", "faltando", "Carla Souza")),
        (admissao("Carla", "risco", "engenheiro-de-software", "pleno"), Problema("pessoa", "faltando", "Carla")),
    ],
)
async def test_valor_fora_do_texto_do_rh_vira_problema(diretorio, extraido, problema):
    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert resultado.problemas == [problema]
    assert resultado.pedido[problema.campo] is None


async def test_pergunta_do_sistema_nao_libera_time(diretorio):
    conversa = iniciar_conversa(RODRIGO)
    conversa = acrescentar_pergunta(
        conversa, "Os times são: Pagamentos, Risco, Plataforma, Dados. Qual é o time do Rodrigo Salles?"
    )
    conversa = acrescentar_resposta(conversa, "Não sei ainda")

    resultado = await validar(
        admissao("Rodrigo Salles", "plataforma", "analista-de-produto", "pleno"), conversa, diretorio
    )

    assert resultado.problemas == [Problema("time", "faltando")]


async def test_problemas_em_ordem_e_pedido_parcial(diretorio):
    texto = "Admissão do João Pedro Lima como estagiário."

    resultado = await validar(
        {"tipo": "admissao", "pessoa": "João Pedro Lima", "nivel": "estagiário"},
        iniciar_conversa(texto),
        diretorio,
    )

    assert resultado.problemas == [
        Problema("time", "faltando"),
        Problema("cargo", "faltando"),
        Problema("nivel", "inexistente", "estagiário"),
    ]
    assert resultado.pedido == admissao("João Pedro Lima", None, None, None)
    assert resultado.email == "joao.lima@nimbus.dev"


@pytest.mark.parametrize(
    "escrito, extraido, esperado",
    [
        ("plena", "plena", "pleno"),
        ("pleno", "pleno", "pleno"),
        ("sênior", "sênior", "senior"),
        ("júnior", "júnior", "junior"),
        ("jr", "jr", "junior"),
        ("jr.", "junior", "junior"),
        ("Sênior", "senior", "senior"),
    ],
)
async def test_variacoes_de_nivel(diretorio, escrito, extraido, esperado):
    texto = f"Admissão da Carla Mendes, engenheira de software {escrito} no time de Risco."

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", extraido), iniciar_conversa(texto), diretorio
    )

    assert resultado.valido
    assert resultado.pedido["nivel"] == esperado


async def test_abreviacao_nao_casa_dentro_de_palavra(diretorio):
    resultado = await validar(
        admissao("Carla Mendes", "plataforma", "engenheiro-de-software", "pl"),
        iniciar_conversa("Admissão da Carla Mendes, engenheira de software no time de Plataforma."),
        diretorio,
    )

    assert resultado.problemas == [Problema("nivel", "faltando")]


@pytest.mark.parametrize(
    "texto, tipo",
    [
        ("Carla Mendes, engenheira de software plena no time de Risco.", "admissao"),
        ("Admissão da Carla Mendes em substituição ao desligamento do Marcos Vieira.", "admissao"),
        ("Desligamento da Carla Mendes.", "admissao"),
    ],
)
async def test_tipo_ausente_ambiguo_ou_incoerente_vira_problema(diretorio, texto, tipo):
    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno") | {"tipo": tipo},
        iniciar_conversa(texto),
        diretorio,
    )

    assert resultado.problemas[0] == Problema("tipo", "faltando", tipo)
    assert resultado.pedido["tipo"] is None
    assert montar_pergunta(resultado.problemas[0], resultado.pedido, {}) == (
        "O pedido é de admissão ou de desligamento? Responda só com uma das duas palavras."
    )


@pytest.mark.parametrize(
    "inicio",
    [
        "Contratação da Carla Mendes",
        "Vamos contratar a Carla Mendes",
        "Contratamos a Carla Mendes",
        "Admitir Carla Mendes",
        "Onboarding da Carla Mendes",
    ],
)
async def test_tipo_por_outros_radicais(diretorio, inicio):
    texto = f"{inicio}, engenheira de software plena no time de Risco."

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio
    )

    assert resultado.valido


async def test_extracao_vazia_pede_tipo_e_pessoa(diretorio):
    resultado = await validar({}, iniciar_conversa("Oi, tudo bem?"), diretorio)

    assert resultado.problemas == [Problema("tipo", "faltando"), Problema("pessoa", "faltando")]
    assert diretorio.chamadas == []


async def test_cargo_e_time_inexistentes(diretorio):
    texto = "Admissão da Carla Mendes, designer plena no time de Marketing."

    resultado = await validar(admissao("Carla Mendes", "Marketing", "designer", "pleno"), iniciar_conversa(texto), diretorio)

    assert resultado.problemas == [
        Problema("time", "inexistente", "Marketing"),
        Problema("cargo", "inexistente", "designer"),
    ]


# --- Perguntas -----------------------------------------------------------------

CATALOGO = {
    "times": [{"id": t, "nome": t.capitalize()} for t in GESTORES],
    "cargos": DiretorioDuble.cargos,
    "niveis": DiretorioDuble.niveis,
}


@pytest.mark.parametrize(
    "problema, texto_rh, esperado",
    [
        (Problema("pessoa", "faltando"), "", "Qual é o nome completo da pessoa?"),
        (Problema("cargo", "faltando"), CARLA, "Qual é o cargo da Carla Mendes?"),
        (Problema("nivel", "faltando"), "", "Qual é o nível de Carla Mendes?"),
        (
            Problema("cargo", "inexistente", "designer"),
            CARLA,
            'O cargo "designer" não existe no diretório. Os cargos são: Engenheiro de software, '
            "Engenheiro de dados, Analista de produto. Qual é o cargo da Carla Mendes?",
        ),
        (
            Problema("nivel", "inexistente", "estagiária"),
            CARLA,
            'O nível "estagiária" não existe no diretório. Os níveis são: júnior, pleno, sênior. '
            "Qual é o nível da Carla Mendes?",
        ),
    ],
)
def test_perguntas(problema, texto_rh, esperado):
    pedido = admissao("Carla Mendes", None, None, None)

    assert montar_pergunta(problema, pedido, CATALOGO, texto_rh) == esperado


def test_pergunta_sem_pessoa_conhecida():
    assert montar_pergunta(Problema("time", "faltando"), admissao(None, None, None, None), CATALOGO) == (
        "Qual é o time da pessoa?"
    )


# --- Catálogo e agente ---------------------------------------------------------


async def test_catalogo_vem_do_diretorio(diretorio):
    assert await carregar_catalogo(diretorio) == CATALOGO
    assert diretorio.chamadas == [("listar_times",), ("listar_cargos",)]


class ContextoFalso:
    def __init__(self, estado):
        self.state = estado


def test_agente_le_o_catalogo_do_estado():
    agente = criar_agente("gemini-2.5-flash")

    instrucao = agente.instruction(ContextoFalso({CHAVE_CATALOGO: CATALOGO}))

    assert instrucao == montar_instrucao(CATALOGO)
    assert "risco (Risco)" in instrucao
    assert "engenheiro-de-software (Engenheiro de software)" in instrucao
    assert "Níveis: junior, pleno, senior" in instrucao
    with pytest.raises(ValueError, match="Catálogo"):
        agente.instruction(ContextoFalso({}))


def test_agente_configurado_para_extrair_sem_ferramentas():
    agente = criar_agente("gemini-2.5-flash", CATALOGO)

    assert agente.name == "interpretar"
    assert agente.output_schema is PedidoExtraido
    assert agente.tools == []
    assert agente.generate_content_config.temperature == 0
    assert agente.retry_config.max_attempts == 3
    assert agente.model == "gemini-2.5-flash"
    assert agente.canonical_model.retry_options is None
    assert agente.instruction(ContextoFalso({})) == montar_instrucao(CATALOGO)


def test_pedido_extraido_tem_tudo_opcional():
    assert PedidoExtraido().model_dump() == dict.fromkeys(["tipo", "pessoa", "time", "cargo", "nivel"])


# --- A mensagem mais recente do RH que fala do campo é a que vale -------------


def conversa_com(*textos):
    """Alterna RH e esteira, começando e terminando no RH."""
    conversa = iniciar_conversa(textos[0])
    for i, texto in enumerate(textos[1:]):
        conversa = acrescentar_pergunta(conversa, texto) if i % 2 == 0 else acrescentar_resposta(conversa, texto)
    return conversa


PERGUNTA_TIPO = "O pedido é de admissão ou de desligamento? Responda só com uma das duas palavras."
DESLIGADO = {"tipo": "desligamento", "pessoa": "Marcos Vieira", "time": None, "cargo": None, "nivel": None}


async def test_contratado_nao_indica_o_tipo(diretorio):
    resultado = await validar(
        {"tipo": "desligamento", "pessoa": "Marcos Vieira"},
        iniciar_conversa("Desligar Marcos Vieira, contratado em 2019."),
        diretorio,
    )

    assert resultado.valido
    assert resultado.pedido == DESLIGADO


@pytest.mark.parametrize("tipo", ["desligamento", "admissao"])
async def test_texto_sem_acao_nao_tem_tipo(diretorio, tipo):
    resultado = await validar(
        {"tipo": tipo, "pessoa": "Marcos Vieira"},
        iniciar_conversa("O Marcos Vieira, contratado em 2019, sai no fim do mês."),
        diretorio,
    )

    assert resultado.problemas == [Problema("tipo", "faltando", tipo)]


async def test_tipo_ambiguo_se_resolve_com_a_resposta(diretorio):
    conversa = iniciar_conversa("Desligar Marcos Vieira, admitido em 2019.")
    extraido = {"tipo": "desligamento", "pessoa": "Marcos Vieira"}

    resultado = await validar(extraido, conversa, diretorio)

    assert resultado.problemas == [Problema("tipo", "faltando", "desligamento")]

    conversa = acrescentar_resposta(acrescentar_pergunta(conversa, PERGUNTA_TIPO), "desligamento")
    resultado = await validar(extraido, conversa, diretorio)

    assert resultado.valido
    assert resultado.pedido == DESLIGADO
    assert resultado.email == "marcos.vieira@nimbus.dev"


@pytest.mark.parametrize("resposta, tipo, valido", [("admissão", "admissao", True), ("admissão", "desligamento", False)])
async def test_resposta_de_tipo_vale_sobre_o_texto_ambiguo(diretorio, resposta, tipo, valido):
    conversa = conversa_com(
        "Admissão da Carla Mendes, engenheira de software plena no time de Risco, no lugar do desligamento do Marcos Vieira.",
        PERGUNTA_TIPO,
        resposta,
    )

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno") | {"tipo": tipo}, conversa, diretorio
    )

    assert resultado.valido is valido


async def test_time_nao_sai_do_nome_do_cargo(diretorio):
    texto = "Admissão da Ana Lima, engenheira de dados pleno."

    resultado = await validar(
        admissao("Ana Lima", "dados", "engenheiro-de-dados", "pleno"), iniciar_conversa(texto), diretorio
    )

    assert resultado.problemas == [Problema("time", "faltando")]
    assert resultado.pedido == admissao("Ana Lima", None, "engenheiro-de-dados", "pleno")


@pytest.mark.parametrize(
    "textos",
    [
        ("Admissão da Ana Lima, engenheira de dados pleno no time de Dados.",),
        ("Admissão da Ana Lima, engenheira de dados pleno.", "Qual é o time da Ana Lima?", "Dados"),
    ],
)
async def test_time_de_dados_citado_alem_do_cargo(diretorio, textos):
    resultado = await validar(
        admissao("Ana Lima", "dados", "engenheiro-de-dados", "pleno"), conversa_com(*textos), diretorio
    )

    assert resultado.valido
    assert resultado.gestor["nome"] == "Caio Ferraz"


async def test_correcao_de_cargo_nao_apaga_o_time(diretorio):
    conversa = conversa_com(
        "Admissão da Ana Lima, engenheira de software plena no time de Risco.",
        "Confirma?",
        "Na verdade ela é engenheira de dados.",
    )

    resultado = await validar(admissao("Ana Lima", "risco", "engenheiro-de-dados", "pleno"), conversa, diretorio)

    assert resultado.valido
    assert resultado.pedido == admissao("Ana Lima", "risco", "engenheiro-de-dados", "pleno")


async def test_time_corrigido_vale_o_mais_recente(diretorio):
    conversa = conversa_com(CARLA, "Confirma?", "Corrigindo: ela vai para o time de Pagamentos.")

    antigo = await validar(admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno"), conversa, diretorio)
    novo = await validar(admissao("Carla Mendes", "pagamentos", "engenheiro-de-software", "pleno"), conversa, diretorio)

    assert antigo.problemas == [Problema("time", "faltando")]
    assert novo.valido


@pytest.mark.parametrize(
    "texto, cargo, esperado",
    [
        ("Contratação da Carla Mendes, eng. de software Sr. no time de Risco.", "engenheiro-de-software", "engenheiro-de-software"),
        ("Admissão da Carla Mendes, eng de software sênior no time de Risco.", "eng de software", "engenheiro-de-software"),
        ("Admissão da Carla Mendes, Eng. de dados sênior no time de Risco.", "engenheiro-de-dados", "engenheiro-de-dados"),
    ],
)
async def test_cargo_abreviado(diretorio, texto, cargo, esperado):
    resultado = await validar(admissao("Carla Mendes", "risco", cargo, "senior"), iniciar_conversa(texto), diretorio)

    assert resultado.valido
    assert resultado.pedido == admissao("Carla Mendes", "risco", esperado, "senior")


async def test_abreviacao_curta_demais_nao_cita_cargo(diretorio):
    texto = "Admissão da Carla Mendes, en. de software sênior no time de Risco."

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "senior"), iniciar_conversa(texto), diretorio
    )

    assert resultado.problemas == [Problema("cargo", "faltando")]


@pytest.mark.parametrize("pessoa", ["Admitir Ana", "de da", "da Carla Mendes", "Mendes Carla", "Carla Mendes Risco"])
async def test_pessoa_precisa_ser_sequencia_de_nome(diretorio, pessoa):
    texto = "Admitir Ana Lima. Admissão da Carla Mendes, engenheira de software plena no time de Risco."

    resultado = await validar(admissao(pessoa, "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio)

    assert resultado.problemas == [Problema("pessoa", "faltando", pessoa)]
    assert resultado.email is None


@pytest.mark.parametrize(
    "textos, pessoa, email",
    [
        (("Admissão da Maria da Silva, engenheira de software plena no time de Risco.",), "Maria da Silva", "maria.silva@nimbus.dev"),
        (
            ("Admissão do Rodrigo como analista de produto pleno no time de Dados.", "Qual é o nome completo da pessoa?", "o nome é Rodrigo Salles"),
            "Rodrigo Salles",
            "rodrigo.salles@nimbus.dev",
        ),
    ],
)
async def test_pessoa_valida(diretorio, textos, pessoa, email):
    resultado = await validar({"tipo": "admissao", "pessoa": pessoa}, conversa_com(*textos), diretorio)

    assert resultado.pedido["pessoa"] == pessoa
    assert resultado.email == email


async def test_nivel_nao_casa_com_palavra_parecida(diretorio):
    texto = "Admissão da Carla Mendes, engenheira de software no time de Risco, plenamente alinhada."

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio
    )

    assert resultado.problemas == [Problema("nivel", "faltando")]


@pytest.mark.parametrize("nivel, problemas", [("pleno", [Problema("nivel", "faltando")]), ("senior", [])])
async def test_nivel_corrigido_vale_o_mais_recente(diretorio, nivel, problemas):
    conversa = conversa_com(CARLA, "Confirma?", "Na verdade é sênior.")

    resultado = await validar(admissao("Carla Mendes", "risco", "engenheiro-de-software", nivel), conversa, diretorio)

    assert resultado.problemas == problemas


@pytest.mark.parametrize(
    "textos",
    [
        ("ADMISSÃO DA CARLA MENDES, ENGENHEIRA DE SOFTWARE PLENA NO TIME DE RISCO.",),
        ("Admissão da Carla Mendes, engenheira de software no time de Risco.", "Qual é o nível da Carla Mendes?", "É sênior"),
        ("Admissão da Carla Mendes, engenheira de software Sr. no time de Risco.",),
    ],
)
async def test_variacoes_de_redacao(diretorio, textos):
    nivel = "pleno" if "PLENA" in textos[0] else "senior"

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", nivel), conversa_com(*textos), diretorio
    )

    assert resultado.valido


@pytest.mark.parametrize("campo", ["tipo", "pessoa", "time", "cargo", "nivel"])
@pytest.mark.parametrize("valor", [["risco"], 3, {"id": "risco"}, None, ""])
async def test_valor_que_nao_e_texto_vira_ausente(diretorio, campo, valor):
    extraido = admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno") | {campo: valor, "extra": [1]}

    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert resultado.problemas == [Problema(campo, "faltando")]


@pytest.mark.parametrize("tipo", ["Admissao", "admissão", "ADMISSAO"])
async def test_tipo_fora_dos_literais_vira_ausente(diretorio, tipo):
    extraido = admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno") | {"tipo": tipo}

    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert resultado.problemas == [Problema("tipo", "faltando")]


@pytest.mark.parametrize("extraido", [[], "admissao", 3])
async def test_extracao_que_nao_e_objeto_vira_vazia(diretorio, extraido):
    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert resultado.problemas == [Problema("tipo", "faltando"), Problema("pessoa", "faltando")]


async def test_catalogo_informado_evita_consultas_ao_diretorio(diretorio):
    extraido = admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno")

    resultado = await validar(extraido, iniciar_conversa(CARLA), diretorio, CATALOGO)

    assert resultado.valido
    assert diretorio.chamadas == [("consultar_time", "risco")]

    diretorio.chamadas.clear()
    await validar(extraido, iniciar_conversa(CARLA), diretorio)

    assert diretorio.chamadas == [("listar_times",), ("listar_cargos",), ("consultar_time", "risco")]


# --- Tipo: radicais de admissão ------------------------------------------------


@pytest.mark.parametrize("inicio", ["Contrato da Carla Mendes", "Carla Mendes, contratada"])
async def test_contrato_e_contratada_nao_indicam_admissao(diretorio, inicio):
    texto = f"{inicio}, engenheira de software plena no time de Risco."

    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio
    )

    assert resultado.problemas[0] == Problema("tipo", "faltando", "admissao")


# --- Pessoa: trecho, tamanho e palavras do catálogo ----------------------------


@pytest.mark.parametrize("separador", [".", ",", ";", "!", "?", ":", "\n"])
async def test_pessoa_nao_atravessa_pontuacao(diretorio, separador):
    texto = f"Desligar o Marcos{separador} Vieira Lima entra amanhã"

    resultado = await validar({"tipo": "desligamento", "pessoa": "Marcos Vieira"}, iniciar_conversa(texto), diretorio)

    assert resultado.problemas == [Problema("pessoa", "faltando", "Marcos Vieira")]
    assert diretorio.chamadas == []


@pytest.mark.parametrize(
    "texto", ["Desligamento de marcos.vieira@nimbus.dev.", "Desligar: marcos.vieira@nimbus.dev, hoje"]
)
async def test_email_com_pontos_continua_valendo(diretorio, texto):
    resultado = await validar(
        {"tipo": "desligamento", "pessoa": "marcos.vieira@nimbus.dev"}, iniciar_conversa(texto), diretorio
    )

    assert resultado.valido
    assert resultado.pedido == DESLIGADO


@pytest.mark.parametrize(
    "pessoa", ["Carla Mendes engenheira", "Ana Souza pleno", "Ana Souza Dados", "Ana Pagamentos Souza", "Ana Souza Jr"]
)
async def test_pessoa_com_palavra_do_catalogo_vira_problema(diretorio, pessoa):
    texto = f"Admissão da {pessoa}, engenheira de software plena no time de Risco."

    resultado = await validar(admissao(pessoa, "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio)

    assert resultado.problemas[0] == Problema("pessoa", "faltando", pessoa)
    assert resultado.pedido["pessoa"] is None
    assert resultado.email is None


async def test_pessoa_com_mais_de_cinco_palavras_vira_problema(diretorio):
    pessoa = "Ana Maria Clara Beatriz Souza Lima"

    admitida = await validar(
        admissao(pessoa, "risco", "engenheiro-de-software", "pleno"),
        iniciar_conversa(f"Admissão da {pessoa}, engenheira de software plena no time de Risco."),
        diretorio,
    )
    desligada = await validar(
        {"tipo": "desligamento", "pessoa": pessoa}, iniciar_conversa(f"Desligamento da {pessoa}."), diretorio
    )

    assert admitida.problemas == [Problema("pessoa", "faltando", pessoa)]
    assert desligada.problemas == [Problema("pessoa", "faltando", pessoa)]
    assert ("consultar_colaborador", pessoa) not in diretorio.chamadas


async def test_artigos_nao_contam_no_tamanho_do_nome(diretorio):
    pessoa = "Ana Maria de Souza dos Santos Lima"
    texto = f"Admissão da {pessoa}, engenheira de software plena no time de Risco."

    resultado = await validar(admissao(pessoa, "risco", "engenheiro-de-software", "pleno"), iniciar_conversa(texto), diretorio)

    assert resultado.valido
    assert resultado.email == "ana.lima@nimbus.dev"


# --- Time: dois times na mensagem considerada ----------------------------------

CARLA_DOIS_TIMES = "Admissão da Carla Mendes, engenheira de software plena no time de Risco ou Pagamentos."


@pytest.mark.parametrize("time", ["risco", "pagamentos"])
async def test_dois_times_na_mensagem_pergunta_o_time(diretorio, time):
    resultado = await validar(
        admissao("Carla Mendes", time, "engenheiro-de-software", "pleno"), iniciar_conversa(CARLA_DOIS_TIMES), diretorio
    )

    assert resultado.problemas == [Problema("time", "faltando")]
    assert resultado.pedido["time"] is None


async def test_resposta_com_um_time_resolve_os_dois_times(diretorio):
    conversa = conversa_com(CARLA_DOIS_TIMES, "Qual é o time da Carla Mendes?", "É do time de Pagamentos")

    resultado = await validar(admissao("Carla Mendes", "pagamentos", "engenheiro-de-software", "pleno"), conversa, diretorio)

    assert resultado.valido
    assert resultado.gestor["nome"] == "Helena Braga"


async def test_cargo_de_dados_e_time_de_risco_citam_um_time(diretorio):
    texto = "Admissão da Ana Lima, engenheira de dados plena no time de Risco."

    resultado = await validar(admissao("Ana Lima", "risco", "engenheiro-de-dados", "pleno"), iniciar_conversa(texto), diretorio)

    assert resultado.valido


# --- Cargo: dois cargos na mensagem considerada --------------------------------

CARLA_DOIS_CARGOS = "Admissão da Carla Mendes, engenheira de software ou analista de produto plena no time de Risco."


@pytest.mark.parametrize("cargo", ["engenheiro-de-software", "analista-de-produto"])
async def test_dois_cargos_na_mensagem_pergunta_o_cargo(diretorio, cargo):
    resultado = await validar(
        admissao("Carla Mendes", "risco", cargo, "pleno"), iniciar_conversa(CARLA_DOIS_CARGOS), diretorio
    )

    assert resultado.problemas == [Problema("cargo", "faltando")]
    assert resultado.pedido["cargo"] is None


async def test_resposta_com_um_cargo_resolve_os_dois_cargos(diretorio):
    conversa = conversa_com(CARLA_DOIS_CARGOS, "Qual é o cargo da Carla Mendes?", "Analista de produto")

    resultado = await validar(admissao("Carla Mendes", "risco", "analista-de-produto", "pleno"), conversa, diretorio)

    assert resultado.valido
    assert resultado.pedido["cargo"] == "analista-de-produto"


# --- Nível: dois níveis na mensagem considerada --------------------------------

CARLA_DOIS_NIVEIS = "Admissão da Carla Mendes, engenheira de software plena ou sênior no time de Risco."


@pytest.mark.parametrize("nivel", ["pleno", "senior"])
async def test_dois_niveis_na_mensagem_pergunta_o_nivel(diretorio, nivel):
    resultado = await validar(
        admissao("Carla Mendes", "risco", "engenheiro-de-software", nivel), iniciar_conversa(CARLA_DOIS_NIVEIS), diretorio
    )

    assert resultado.problemas == [Problema("nivel", "faltando")]
    assert resultado.pedido["nivel"] is None


async def test_resposta_com_um_nivel_resolve_os_dois_niveis(diretorio):
    conversa = conversa_com(CARLA_DOIS_NIVEIS, "Qual é o nível da Carla Mendes?", "Júnior")

    resultado = await validar(admissao("Carla Mendes", "risco", "engenheiro-de-software", "junior"), conversa, diretorio)

    assert resultado.valido
    assert resultado.pedido["nivel"] == "junior"


# --- Negação ou cancelamento junto do tipo -------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        "Cancelar o desligamento do Marcos Vieira, ele fica.",
        "cancelar o desligamento do Marcos Vieira",
        "Não é para fazer o desligamento do Marcos Vieira.",
        "Desligamento do Marcos Vieira cancelado.",
        "Suspender o desligamento do Marcos Vieira.",
        "Desconsiderem o desligamento do Marcos Vieira.",
        "Adiar o desligamento do Marcos Vieira.",
        "Nunca pedimos o desligamento do Marcos Vieira.",
        "Esquece o desligamento do Marcos Vieira.",
        "Desfazer o desligamento do Marcos Vieira.",
        "Descartem o desligamento do Marcos Vieira.",
        "Interrompam o desligamento do Marcos Vieira.",
    ],
)
async def test_negacao_ou_cancelamento_com_o_tipo_pergunta_o_tipo(diretorio, texto):
    resultado = await validar({"tipo": "desligamento", "pessoa": "Marcos Vieira"}, iniciar_conversa(texto), diretorio)

    assert resultado.problemas[0] == Problema("tipo", "faltando", "desligamento")
    assert resultado.pedido["tipo"] is None
    assert ("consultar_colaborador", "Marcos Vieira") not in diretorio.chamadas


async def test_cancelamento_pergunta_e_a_resposta_de_tipo_libera(diretorio):
    extraido = {"tipo": "desligamento", "pessoa": "Marcos Vieira"}
    conversa = iniciar_conversa("cancelar o desligamento do Marcos Vieira")

    assert not (await validar(extraido, conversa, diretorio)).valido

    resultado = await validar(extraido, conversa_com("cancelar o desligamento do Marcos Vieira", PERGUNTA_TIPO, "É desligamento"), diretorio)

    assert resultado.valido
    assert resultado.pedido == DESLIGADO


async def test_resposta_com_negacao_e_tipo_pergunta_de_novo(diretorio):
    conversa = conversa_com("Desligamento da Carla Mendes.", PERGUNTA_TIPO, "Não, é admissão.")

    resultado = await validar(admissao("Carla Mendes", None, None, None), conversa, diretorio)

    assert resultado.problemas[0] == Problema("tipo", "faltando", "admissao")
    assert resultado.pedido["tipo"] is None


async def test_negacao_posterior_sem_tipo_nao_anula_o_tipo(diretorio):
    """Limite conhecido: só a mensagem que cita o tipo é conferida."""
    conversa = conversa_com("Desligamento do Marcos.", "Qual é o nome completo da pessoa?", "Marcos Vieira. Não precisa mais.")

    resultado = await validar({"tipo": "desligamento", "pessoa": "Marcos Vieira"}, conversa, diretorio)

    assert resultado.pedido["tipo"] == "desligamento"


async def test_cancelamento_anterior_a_resposta_de_tipo_nao_conta(diretorio):
    conversa = conversa_com("Cancelar o desligamento do Marcos Vieira.", PERGUNTA_TIPO, "desligamento")

    resultado = await validar({"tipo": "desligamento", "pessoa": "Marcos Vieira"}, conversa, diretorio)

    assert resultado.valido


@pytest.mark.parametrize(
    "texto",
    [
        CARLA, RODRIGO, BEATRIZ, TIAGO, RENATA,
        "Desligamento do Marcos Vieira, último dia 30/04.",
        "Desligamento da Priscila Alencar.",
        "É do time Jurídico",
        "É do time de Dados",
    ],
)
def test_textos_do_avaliador_nao_tem_negacao_nem_cancelamento(texto):
    assert not _nega_ou_cancela(palavras(texto))
