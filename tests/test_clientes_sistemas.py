"""Clientes dos sistemas contra os sistemas simulados, subidos em outro processo."""

import logging
import os
import socket
import subprocess
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest

from esteira.persistencia import Banco
from esteira.politica import agrupar_por_sistema, carregar_politica, planejar_revogacao
from esteira.sistemas import (
    RETRY_SISTEMAS,
    ClienteSistemas,
    ErroDeSistema,
    SistemaIndisponivel,
)

RAIZ = Path(__file__).resolve().parent.parent
RENATA = "renata.duarte@nimbus.dev"
MARCOS = "marcos.vieira@nimbus.dev"
PRISCILA = "priscila.alencar@nimbus.dev"
CANAIS = ["geral", "avisos", "pagamentos"]
PAPEIS = ["leitura-basica", "pagamentos-leitura"]
LEITURAS = {"listar_contas", "listar_membros", "listar_atribuicoes"}


def porta_livre() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture(scope="module")
def url_sistemas():
    porta = porta_livre()
    url = f"http://127.0.0.1:{porta}"
    processo = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "nimbus.sistemas:app", "--host", "127.0.0.1",
         "--port", str(porta), "--log-level", "warning"],
        cwd=RAIZ,
        env={**os.environ, "NIMBUS_ESPERA_MS": "5"},
    )
    try:
        limite = time.monotonic() + 20
        while True:
            try:
                httpx.get(f"{url}/admin/falhas", timeout=1).raise_for_status()
                break
            except httpx.HTTPError:
                if processo.poll() is not None or time.monotonic() > limite:
                    raise RuntimeError("os sistemas simulados não subiram")
                time.sleep(0.1)
        yield url
    finally:
        processo.terminate()
        try:
            processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            processo.kill()
            processo.wait()


@pytest.fixture
def admin(url_sistemas):
    with httpx.Client(base_url=url_sistemas, timeout=10) as cliente:
        cliente.post("/admin/reset").raise_for_status()
        yield cliente


@pytest.fixture
async def banco(tmp_path):
    banco = await Banco.abrir(tmp_path / "esteira.db")
    await banco.criar_pedido("p1")
    yield banco
    await banco.fechar()


@pytest.fixture
async def sistemas(url_sistemas, banco):
    cliente = ClienteSistemas(url_sistemas, banco)
    yield cliente
    await cliente.fechar()


def ligar_falhas(admin, falhas: dict) -> None:
    admin.post("/admin/falhas", json=falhas).raise_for_status()


def registro(admin) -> list[dict]:
    return admin.get("/admin/registro").json()


def escritas(admin) -> list[dict]:
    return [c for c in registro(admin) if c["operacao"] not in LEITURAS]


def estado_de(admin, email: str) -> dict:
    return admin.get("/admin/estado", params={"email": email}).json()


def sem_duplicado(admin) -> bool:
    return all(c["efeito"] != "duplicado" for c in registro(admin))


async def ate_concluir(operacao, *args):
    """Faz o papel do nó do workflow: repete enquanto o sistema está indisponível."""
    falhas = 0
    while True:
        try:
            return await operacao(*args), falhas
        except SistemaIndisponivel:
            falhas += 1
            assert falhas < RETRY_SISTEMAS.max_attempts


async def admitir_renata(sistemas) -> list[dict]:
    return [
        (await ate_concluir(sistemas.criar_email, "p1", RENATA))[0],
        (await ate_concluir(sistemas.criar_github, "p1", RENATA, ["pagamentos"]))[0],
        (await ate_concluir(sistemas.criar_chat, "p1", RENATA, CANAIS))[0],
        (await ate_concluir(sistemas.criar_nuvem, "p1", RENATA, PAPEIS))[0],
    ]


async def desligar(sistemas, email: str) -> list[dict]:
    plano = agrupar_por_sistema(planejar_revogacao(carregar_politica()))
    return [
        (await ate_concluir(sistemas.revogar_email, "p1", email))[0],
        (await ate_concluir(sistemas.revogar_github, "p1", email, plano["github"]))[0],
        (await ate_concluir(sistemas.revogar_chat, "p1", email, plano["chat"]))[0],
        (await ate_concluir(sistemas.revogar_nuvem, "p1", email))[0],
    ]


ESTADO_RENATA = {
    "email": True,
    "times_github": ["pagamentos"],
    "canais": [
        {"canal": "avisos", "registros": 1},
        {"canal": "geral", "registros": 1},
        {"canal": "pagamentos", "registros": 1},
    ],
    "papeis_nuvem": [
        {"papel": "leitura-basica", "atribuicoes": 1},
        {"papel": "pagamentos-leitura", "atribuicoes": 1},
    ],
}
CRIADOS_RENATA = [
    "email:conta",
    "github:pagamentos",
    "chat:geral",
    "chat:avisos",
    "chat:pagamentos",
    "nuvem:leitura-basica",
    "nuvem:pagamentos-leitura",
]
ESTADO_VAZIO = {"email": False, "times_github": [], "canais": [], "papeis_nuvem": []}


async def test_admissao_sem_falhas(admin, sistemas, banco):
    respostas = await admitir_renata(sistemas)

    assert respostas == [
        {"sistema": "email", "resultados": {"conta": "criado"}},
        {"sistema": "github", "resultados": {"pagamentos": "criado"}},
        {"sistema": "chat", "resultados": {c: "criado" for c in CANAIS}},
        {"sistema": "nuvem", "resultados": {p: "criado" for p in PAPEIS}},
    ]
    assert estado_de(admin, RENATA) == ESTADO_RENATA
    assert (await banco.ler_pedido("p1"))["acessos"] == {
        "criados": CRIADOS_RENATA,
        "revogados": [],
    }
    assert sem_duplicado(admin)


async def test_trilha_registra_cada_chamada_sem_cabecalhos(admin, sistemas, banco):
    await sistemas.criar_chat("p1", RENATA, ["geral"])

    trilha = await banco.listar_trilha("p1")

    assert [item["etapa"] for item in trilha] == ["chamada_sistema"] * 2
    assert [item["detalhe"] for item in trilha] == [
        {
            "sistema": "chat",
            "metodo": "GET",
            "caminho": "/chat/canais/geral/membros",
            "status": 200,
            "resultado": "lido",
        },
        {
            "sistema": "chat",
            "metodo": "POST",
            "caminho": "/chat/canais/geral/membros",
            "status": 201,
            "resultado": "criado",
        },
    ]


async def test_chat_indisponivel_tres_vezes(admin, sistemas):
    ligar_falhas(admin, {"chat": {"modo": "indisponivel", "vezes": 3}})

    resposta, falhas = await ate_concluir(sistemas.criar_chat, "p1", RENATA, CANAIS)

    assert falhas == 3
    assert resposta == {"sistema": "chat", "resultados": {c: "criado" for c in CANAIS}}
    assert estado_de(admin, RENATA)["canais"] == ESTADO_RENATA["canais"]
    assert [c["status"] for c in escritas(admin)] == [503, 503, 503, 201, 201, 201]
    assert sem_duplicado(admin)


async def test_falhas_do_chat_vao_para_o_log_e_a_trilha(admin, sistemas, banco, caplog):
    ligar_falhas(admin, {"chat": {"modo": "indisponivel", "vezes": 3}})

    with caplog.at_level(logging.WARNING, logger="esteira.sistemas"):
        await ate_concluir(sistemas.criar_chat, "p1", RENATA, CANAIS)

    avisos = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(avisos) == 3
    assert all("p1" in r.getMessage() and "chat" in r.getMessage() for r in avisos)
    falhas_na_trilha = [
        item["detalhe"]
        for item in await banco.listar_trilha("p1")
        if item["detalhe"]["resultado"] == "falhou"
    ]
    assert falhas_na_trilha == [
        {
            "sistema": "chat",
            "metodo": "POST",
            "caminho": "/chat/canais/geral/membros",
            "status": 503,
            "resultado": "falhou",
            "erro": "status 503",
        }
    ] * 3


async def test_nuvem_grava_e_falha_conta_como_criado(admin, sistemas, banco):
    ligar_falhas(admin, {"nuvem": {"modo": "grava_e_falha", "vezes": 1}})

    resposta, falhas = await ate_concluir(sistemas.criar_nuvem, "p1", RENATA, PAPEIS)

    assert falhas == 0
    assert resposta == {"sistema": "nuvem", "resultados": {p: "criado" for p in PAPEIS}}
    assert estado_de(admin, RENATA)["papeis_nuvem"] == ESTADO_RENATA["papeis_nuvem"]
    assert [(c["status"], c["efeito"]) for c in escritas(admin)] == [
        (504, "criado"),
        (201, "criado"),
    ]
    assert (await banco.ler_pedido("p1"))["acessos"]["criados"] == [
        "nuvem:leitura-basica",
        "nuvem:pagamentos-leitura",
    ]
    assert sem_duplicado(admin)


@pytest.mark.parametrize("sistema", ["email", "github", "chat"])
async def test_grava_e_falha_na_criacao(admin, sistemas, banco, sistema):
    ligar_falhas(admin, {sistema: {"modo": "grava_e_falha", "vezes": 1}})

    await admitir_renata(sistemas)

    assert estado_de(admin, RENATA) == ESTADO_RENATA
    assert (await banco.ler_pedido("p1"))["acessos"]["criados"] == CRIADOS_RENATA
    assert sem_duplicado(admin)


async def test_timeout_do_cliente_com_efeito_aplicado(url_sistemas, admin, banco):
    ligar_falhas(admin, {"nuvem": {"modo": "lento", "ms": 1000, "vezes": 1}})
    async with httpx.AsyncClient(timeout=0.3) as http:
        sistemas = ClienteSistemas(url_sistemas, banco, http)
        resposta, falhas = await ate_concluir(sistemas.criar_nuvem, "p1", RENATA, PAPEIS)

    assert falhas == 0
    assert resposta == {"sistema": "nuvem", "resultados": {p: "criado" for p in PAPEIS}}
    assert estado_de(admin, RENATA)["papeis_nuvem"] == ESTADO_RENATA["papeis_nuvem"]
    trilha = [item["detalhe"] for item in await banco.listar_trilha("p1")]
    assert any(d["resultado"] == "falhou" and "Timeout" in d["erro"] for d in trilha)
    assert sem_duplicado(admin)


async def test_repetir_nao_gera_nova_escrita(admin, sistemas, banco):
    await admitir_renata(sistemas)
    antes = len(escritas(admin))

    respostas = await admitir_renata(sistemas)

    # E-mail e GitHub são idempotentes no próprio sistema: a chamada se repete,
    # mas sem efeito novo. Chat e nuvem leem antes e não recebem escrita.
    repetidas = escritas(admin)[antes:]
    assert [(c["sistema"], c["efeito"]) for c in repetidas] == [
        ("email", "ja_existia"),
        ("github", "ja_existia"),
    ]
    assert estado_de(admin, RENATA) == ESTADO_RENATA
    assert [r["resultados"] for r in respostas] == [
        {"conta": "ja_existia"},
        {"pagamentos": "ja_existia"},
        {c: "ja_existia" for c in CANAIS},
        {p: "ja_existia" for p in PAPEIS},
    ]
    assert (await banco.ler_pedido("p1"))["acessos"]["criados"] == CRIADOS_RENATA
    assert sem_duplicado(admin)


async def test_email_indisponivel_duas_vezes_na_revogacao(admin, sistemas, banco):
    ligar_falhas(admin, {"email": {"modo": "indisponivel", "vezes": 2}})

    resposta, falhas = await ate_concluir(sistemas.revogar_email, "p1", MARCOS)

    assert falhas == 2
    assert resposta == {"sistema": "email", "resultados": {"conta": "removido"}}
    assert estado_de(admin, MARCOS)["email"] is False
    assert (await banco.ler_pedido("p1"))["acessos"]["revogados"] == ["email:conta"]
    assert sem_duplicado(admin)


async def test_desligamento_com_grava_e_falha(admin, sistemas, banco):
    priscila_antes = estado_de(admin, PRISCILA)
    ligar_falhas(
        admin,
        {
            "email": {"modo": "grava_e_falha", "vezes": 1},
            "github": {"modo": "grava_e_falha", "vezes": 1},
            "chat": {"modo": "grava_e_falha", "vezes": 1},
            "nuvem": {"modo": "grava_e_falha", "vezes": 1},
        },
    )

    respostas = await desligar(sistemas, MARCOS)

    assert [r["sistema"] for r in respostas] == ["email", "github", "chat", "nuvem"]
    assert respostas[0]["resultados"] == {"conta": "removido"}
    assert estado_de(admin, MARCOS) == ESTADO_VAZIO
    assert estado_de(admin, PRISCILA) == priscila_antes
    assert (await banco.ler_pedido("p1"))["acessos"] == {
        "criados": [],
        "revogados": [
            "email:conta",
            "github:pagamentos",
            "chat:geral",
            "chat:avisos",
            "chat:pagamentos",
            "nuvem:leitura-basica",
            "nuvem:pagamentos-leitura",
            "nuvem:deploy-homolog",
            "nuvem:deploy-producao",
        ],
    }
    assert all(c["efeito"] != "nao_encontrado" for c in escritas(admin))
    assert sem_duplicado(admin)


async def test_desligamento_nao_toca_outra_pessoa(admin, sistemas, banco):
    priscila_antes = estado_de(admin, PRISCILA)

    await desligar(sistemas, MARCOS)
    alvos = {c["alvo"] for c in escritas(admin)}
    repetido = await desligar(sistemas, MARCOS)

    assert estado_de(admin, MARCOS) == ESTADO_VAZIO
    assert estado_de(admin, PRISCILA) == priscila_antes
    assert all(PRISCILA not in alvo for alvo in alvos)
    assert repetido[0]["resultados"] == {"conta": "nao_encontrado"}
    assert repetido[3] == {"sistema": "nuvem", "resultados": {}}
    assert sem_duplicado(admin)


async def test_chat_para_quem_ja_esta_no_canal_nao_escreve(admin, sistemas, banco):
    antes = estado_de(admin, MARCOS)["canais"]
    assert {"canal": "geral", "registros": 1} in antes

    await banco.criar_pedido("p2")

    resposta = await sistemas.criar_chat("p2", MARCOS, ["geral"])

    assert resposta == {"sistema": "chat", "resultados": {"geral": "ja_existia"}}
    assert escritas(admin) == []
    assert estado_de(admin, MARCOS)["canais"] == antes
    assert sem_duplicado(admin)


async def test_revogar_nuvem_sem_atribuicoes(admin, sistemas, banco):
    resposta = await sistemas.revogar_nuvem("p1", "ninguem@nimbus.dev")

    assert resposta == {"sistema": "nuvem", "resultados": {}}
    assert escritas(admin) == []
    assert (await banco.ler_pedido("p1"))["acessos"] == {"criados": [], "revogados": []}


async def test_resposta_4xx_e_erro_nao_repetivel(admin, sistemas):
    assert not issubclass(ErroDeSistema, SistemaIndisponivel)
    with pytest.raises(ErroDeSistema):
        await sistemas.criar_email("p1", "sem-arroba")


async def test_sem_conexao_e_indisponivel(banco):
    sistemas = ClienteSistemas(f"http://127.0.0.1:{porta_livre()}", banco)
    try:
        with pytest.raises(SistemaIndisponivel):
            await sistemas.criar_email("p1", RENATA)
    finally:
        await sistemas.fechar()


@asynccontextmanager
async def cliente_simulado(banco, responder):
    async with httpx.AsyncClient(transport=httpx.MockTransport(responder)) as http:
        yield ClienteSistemas("http://sistemas.teste", banco, http)


@pytest.mark.parametrize(
    "corpo",
    [b"isto nao e json", b"[]", b"{}", b'{"contas": 5}', b'{"contas": null}'],
)
async def test_corpo_inesperado_na_leitura_e_indisponivel(banco, corpo):
    def responder(requisicao: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=corpo)

    with pytest.raises(SistemaIndisponivel):
        async with cliente_simulado(banco, responder) as sistemas:
            await sistemas.revogar_email("p1", RENATA)

    trilha = [item["detalhe"] for item in await banco.listar_trilha("p1")]
    assert len(trilha) == 1
    assert trilha[0]["resultado"] == "falhou"
    assert trilha[0]["status"] == 200
    assert trilha[0]["erro"].startswith("corpo inesperado")


async def test_corpo_inesperado_na_escrita_confirma_pelo_estado(banco):
    def responder(requisicao: httpx.Request) -> httpx.Response:
        if requisicao.method == "PUT":
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"membros": []})

    with pytest.raises(SistemaIndisponivel):
        async with cliente_simulado(banco, responder) as sistemas:
            await sistemas.criar_github("p1", RENATA, ["pagamentos"])

    trilha = [item["detalhe"] for item in await banco.listar_trilha("p1")]
    assert [(d["metodo"], d["resultado"]) for d in trilha] == [("PUT", "falhou"), ("GET", "lido")]
    assert (await banco.ler_pedido("p1"))["acessos"]["criados"] == []


@pytest.mark.parametrize("status", [408, 429])
async def test_408_e_429_sao_indisponivel(banco, status):
    with pytest.raises(SistemaIndisponivel):
        async with cliente_simulado(banco, lambda _: httpx.Response(status)) as sistemas:
            await sistemas.revogar_email("p1", RENATA)
