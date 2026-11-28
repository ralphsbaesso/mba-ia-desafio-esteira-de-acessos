import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from esteira.diretorio import Diretorio, DiretorioIndisponivel
from esteira.persistencia import Banco

RAIZ = Path(__file__).resolve().parent.parent
PORTA = 8765
URL = f"http://127.0.0.1:{PORTA}/mcp"


def _porta_aberta(porta: int) -> bool:
    with socket.socket() as conexao:
        conexao.settimeout(0.5)
        return conexao.connect_ex(("127.0.0.1", porta)) == 0


def _porta_livre() -> int:
    with socket.socket() as conexao:
        conexao.bind(("127.0.0.1", 0))
        return conexao.getsockname()[1]


@pytest.fixture(scope="module")
def servidor_do_diretorio():
    """Usa o diretório que já estiver no ar; senão sobe `nimbus-diretorio` e derruba ao final."""
    if _porta_aberta(PORTA):
        yield URL
        return

    executavel = Path(sys.executable).parent / "nimbus-diretorio"
    processo = subprocess.Popen(
        [str(executavel)],
        cwd=RAIZ,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        limite = time.monotonic() + 15
        while not _porta_aberta(PORTA):
            if processo.poll() is not None or time.monotonic() > limite:
                pytest.skip("não foi possível subir o diretório da Nimbus na porta 8765")
            time.sleep(0.1)
        yield URL
    finally:
        os.killpg(processo.pid, signal.SIGTERM)
        try:
            processo.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(processo.pid, signal.SIGKILL)
            processo.wait()


@pytest.fixture
async def banco(tmp_path):
    banco = await Banco.abrir(tmp_path / "esteira.db")
    yield banco
    await banco.fechar()


async def test_consultas_pelo_mcp_gravam_na_trilha(servidor_do_diretorio, banco):
    await banco.criar_pedido("p1")
    diretorio = Diretorio(servidor_do_diretorio, banco, "p1")

    times = await diretorio.listar_times()
    risco = await diretorio.consultar_time("Risco")
    juridico = await diretorio.consultar_time("Jurídico")
    cargos = await diretorio.listar_cargos()
    marcos = await diretorio.consultar_colaborador("marcos vieira")

    assert [t["id"] for t in times["times"]] == ["pagamentos", "risco", "plataforma", "dados"]
    assert risco["encontrado"] and risco["id"] == "risco"
    assert risco["gestor"]["nome"] == "Otávio Lins"
    assert juridico == {"encontrado": False}
    assert cargos["niveis"] == ["junior", "pleno", "senior"]
    assert marcos["email"] == "marcos.vieira@nimbus.dev" and marcos["situacao"] == "ativo"

    trilha = await banco.listar_trilha("p1")
    assert [item["etapa"] for item in trilha] == ["consulta_diretorio"] * 5
    assert trilha[0]["detalhe"] == {
        "ferramenta": "listar_times",
        "argumentos": {},
        "resultado": {"times": ["pagamentos", "risco", "plataforma", "dados"]},
    }
    assert trilha[1]["detalhe"]["argumentos"] == {"nome_ou_id": "Risco"}
    assert trilha[1]["detalhe"]["resultado"]["gestor"] == "Otávio Lins"
    assert trilha[2]["detalhe"]["resultado"] == {"encontrado": False}


async def test_sem_banco_nao_grava_trilha(servidor_do_diretorio):
    resultado = await Diretorio(servidor_do_diretorio).consultar_colaborador("Ninguém")

    assert resultado == {"encontrado": False}


async def test_diretorio_fora_do_ar_levanta_erro_claro_e_registra(banco):
    await banco.criar_pedido("p1")
    diretorio = Diretorio(f"http://127.0.0.1:{_porta_livre()}/mcp", banco, "p1", tempo_limite=5)

    with pytest.raises(DiretorioIndisponivel, match="Diretório indisponível"):
        await diretorio.listar_cargos()

    (item,) = await banco.listar_trilha("p1")
    assert item["etapa"] == "consulta_diretorio"
    assert item["detalhe"]["ferramenta"] == "listar_cargos"
    assert "ConnectError" in item["detalhe"]["erro"]
