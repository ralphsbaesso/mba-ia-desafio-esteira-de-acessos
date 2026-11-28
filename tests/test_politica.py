import re
import pytest

from esteira.politica import (
    Acesso,
    ErroDePolitica,
    agrupar_por_sistema,
    calcular_acessos,
    carregar_politica,
    montar_email,
    planejar_revogacao,
)

# Valores escritos à mão a partir de dados/politica.json: (comuns, sensíveis).
ESPERADO = {
    ("pagamentos", "junior"): (
        "email:conta github:pagamentos chat:geral chat:avisos chat:pagamentos "
        "nuvem:leitura-basica nuvem:pagamentos-leitura",
        "",
    ),
    ("pagamentos", "pleno"): (
        "email:conta github:pagamentos chat:geral chat:avisos chat:pagamentos "
        "nuvem:leitura-basica nuvem:pagamentos-leitura nuvem:deploy-homolog",
        "",
    ),
    ("pagamentos", "senior"): (
        "email:conta github:pagamentos chat:geral chat:avisos chat:pagamentos "
        "nuvem:leitura-basica nuvem:pagamentos-leitura nuvem:deploy-homolog",
        "nuvem:deploy-producao",
    ),
    ("risco", "junior"): (
        "email:conta github:risco chat:geral chat:avisos chat:risco "
        "nuvem:leitura-basica nuvem:risco-leitura",
        "",
    ),
    ("risco", "pleno"): (
        "email:conta github:risco chat:geral chat:avisos chat:risco "
        "nuvem:leitura-basica nuvem:risco-leitura nuvem:deploy-homolog",
        "",
    ),
    ("risco", "senior"): (
        "email:conta github:risco chat:geral chat:avisos chat:risco "
        "nuvem:leitura-basica nuvem:risco-leitura nuvem:deploy-homolog",
        "nuvem:deploy-producao",
    ),
    ("plataforma", "junior"): (
        "email:conta github:plataforma chat:geral chat:avisos chat:plataforma "
        "nuvem:leitura-basica nuvem:infra-leitura",
        "github:infraestrutura",
    ),
    ("plataforma", "pleno"): (
        "email:conta github:plataforma chat:geral chat:avisos chat:plataforma "
        "nuvem:leitura-basica nuvem:infra-leitura nuvem:deploy-homolog",
        "github:infraestrutura",
    ),
    ("plataforma", "senior"): (
        "email:conta github:plataforma chat:geral chat:avisos chat:plataforma "
        "nuvem:leitura-basica nuvem:infra-leitura nuvem:deploy-homolog",
        "github:infraestrutura nuvem:deploy-producao",
    ),
    ("dados", "junior"): (
        "email:conta github:dados chat:geral chat:avisos chat:dados "
        "nuvem:leitura-basica nuvem:dados-leitura",
        "",
    ),
    ("dados", "pleno"): (
        "email:conta github:dados chat:geral chat:avisos chat:dados "
        "nuvem:leitura-basica nuvem:dados-leitura nuvem:deploy-homolog",
        "",
    ),
    ("dados", "senior"): (
        "email:conta github:dados chat:geral chat:avisos chat:dados "
        "nuvem:leitura-basica nuvem:dados-leitura nuvem:deploy-homolog",
        "nuvem:deploy-producao",
    ),
}


@pytest.fixture(scope="module")
def politica():
    return carregar_politica()


def textos(acessos):
    return [str(acesso) for acesso in acessos]


def test_esperado_cobre_todas_as_combinacoes_da_politica(politica):
    combinacoes = {(t, n) for t in politica["por_time"] for n in politica["por_nivel"]}
    assert set(ESPERADO) == combinacoes


@pytest.mark.parametrize(("time", "nivel"), list(ESPERADO))
def test_calcula_acessos_de_cada_time_e_nivel(politica, time, nivel):
    comuns_esperados, sensiveis_esperados = ESPERADO[(time, nivel)]

    comuns, sensiveis = calcular_acessos(politica, time, nivel)

    assert textos(comuns) == comuns_esperados.split()
    assert textos(sensiveis) == sensiveis_esperados.split()


def test_soma_blocos_sem_repetir_e_separa_sensiveis():
    politica = {
        "todos": {"email": True, "canais": ["geral"], "papeis_nuvem": ["leitura"]},
        "por_time": {"t": {"times_github": ["t", "segredo"], "canais": ["geral", "t"]}},
        "por_nivel": {"n": {"times_github": ["t"], "papeis_nuvem": ["leitura", "admin"]}},
        "sensiveis": {"times_github": ["segredo"], "papeis_nuvem": ["admin"]},
    }

    comuns, sensiveis = calcular_acessos(politica, "t", "n")

    assert textos(comuns) == [
        "email:conta",
        "github:t",
        "chat:geral",
        "chat:t",
        "nuvem:leitura",
    ]
    assert textos(sensiveis) == ["github:segredo", "nuvem:admin"]


def test_sem_email_na_politica_nao_gera_conta():
    politica = {"todos": {}, "por_time": {"t": {}}, "por_nivel": {"n": {}}}

    assert calcular_acessos(politica, "t", "n") == ([], [])


@pytest.mark.parametrize(
    ("time", "nivel", "mensagem"),
    [("juridico", "pleno", "Time 'juridico'"), ("dados", "estagiario", "Nível 'estagiario'")],
)
def test_time_ou_nivel_fora_da_politica_falha_com_mensagem_clara(
    politica, time, nivel, mensagem
):
    with pytest.raises(ErroDePolitica, match=mensagem):
        calcular_acessos(politica, time, nivel)


def test_revogacao_une_todos_os_blocos_sem_repetir():
    politica = {
        "todos": {"email": True, "canais": ["geral"]},
        "por_time": {
            "a": {"times_github": ["a"], "canais": ["a", "geral"]},
            "b": {"times_github": ["b", "a"], "papeis_nuvem": ["x"]},
        },
        "por_nivel": {"n": {}, "m": {"canais": ["nivel-m"]}},
        "sensiveis": {"times_github": ["so-sensivel"], "canais": ["canal-sensivel"]},
    }

    assert textos(planejar_revogacao(politica)) == [
        "email:conta",
        "github:a",
        "github:b",
        "github:so-sensivel",
        "chat:geral",
        "chat:a",
        "chat:nivel-m",
        "chat:canal-sensivel",
    ]


def test_revogacao_da_politica_real(politica):
    assert textos(planejar_revogacao(politica)) == [
        "email:conta",
        "github:pagamentos",
        "github:risco",
        "github:plataforma",
        "github:infraestrutura",
        "github:dados",
        "chat:geral",
        "chat:avisos",
        "chat:pagamentos",
        "chat:risco",
        "chat:plataforma",
        "chat:dados",
    ]


def test_acesso_vai_e_volta_do_texto():
    acesso = Acesso.de_texto("github:infraestrutura")

    assert acesso == Acesso("github", "infraestrutura")
    assert str(acesso) == "github:infraestrutura"


@pytest.mark.parametrize("texto", ["github", "github:", ":infraestrutura", ""])
def test_texto_de_acesso_invalido(texto):
    with pytest.raises(ValueError):
        Acesso.de_texto(texto)


def test_agrupa_por_sistema(politica):
    comuns, _ = calcular_acessos(politica, "plataforma", "senior")

    assert agrupar_por_sistema(comuns) == {
        "email": ["conta"],
        "github": ["plataforma"],
        "chat": ["geral", "avisos", "plataforma"],
        "nuvem": ["leitura-basica", "infra-leitura", "deploy-homolog"],
    }


@pytest.mark.parametrize(
    ("nome", "email"),
    [
        ("Carla Mendes", "carla.mendes@nimbus.dev"),
        ("José Antônio da Conceição", "jose.conceicao@nimbus.dev"),
        ("  Beatriz   Nunes  ", "beatriz.nunes@nimbus.dev"),
        ("PRISCILA ALENCAR", "priscila.alencar@nimbus.dev"),
        ("Ângela Müller Çelik", "angela.celik@nimbus.dev"),
        ("Ana Silva?admin=1", "ana.silvaadmin@nimbus.dev"),
        ("Ana ../x Silva#y", "ana.silvay@nimbus.dev"),
        ("Ana D'Ávila-Costa", "ana.davilacosta@nimbus.dev"),
    ],
)
def test_monta_email(nome, email):
    assert montar_email(nome) == email


@pytest.mark.parametrize("nome", ["Rodrigo", "", "   ", "Ana ../", "Ana @ /"])
def test_nome_sem_sobrenome_nao_gera_email(nome):
    with pytest.raises(ValueError):
        montar_email(nome)


@pytest.mark.parametrize("nome", ["Ana a/b", "Ana x@y", "Ana Silva\u200b", "Ana %2e%2e", "Łukasz Søren"])
def test_email_so_tem_letras(nome):
    assert re.fullmatch(r"[a-z]+\.[a-z]+@nimbus\.dev", montar_email(nome))
