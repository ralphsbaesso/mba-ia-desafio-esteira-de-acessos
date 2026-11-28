from pathlib import Path

import pytest

from esteira.config import ErroDeConfiguracao, carregar_config

VARIAVEIS = [
    "GOOGLE_API_KEY",
    "ESTEIRA_MODELO",
    "NIMBUS_SISTEMAS_URL",
    "NIMBUS_DIRETORIO_URL",
    "ESTEIRA_BANCO",
]


@pytest.fixture
def ambiente_limpo(monkeypatch, tmp_path):
    # O setenv antes do delenv faz o monkeypatch desfazer também o que o
    # load_dotenv gravar em os.environ durante o teste.
    for nome in VARIAVEIS:
        monkeypatch.setenv(nome, "")
        monkeypatch.delenv(nome)
    return tmp_path


def test_sem_chave_falha_com_mensagem_clara(ambiente_limpo):
    with pytest.raises(ErroDeConfiguracao, match="GOOGLE_API_KEY"):
        carregar_config(ambiente_limpo / "inexistente.env")


def test_chave_em_branco_conta_como_ausente(ambiente_limpo, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "   ")

    with pytest.raises(ErroDeConfiguracao):
        carregar_config(ambiente_limpo / "inexistente.env")


def test_so_a_chave_usa_os_padroes(ambiente_limpo, monkeypatch):
    monkeypatch.setenv("GOOGLE_API_KEY", "chave-de-teste")

    config = carregar_config(ambiente_limpo / "inexistente.env")

    assert config.google_api_key == "chave-de-teste"
    assert config.modelo == "gemini-3.8-flash"
    assert config.sistemas_url == "http://localhost:8100"
    assert config.diretorio_url == "http://localhost:8765/mcp"
    assert config.banco == Path("var/esteira.db")


def test_le_variaveis_do_arquivo_env(ambiente_limpo):
    arquivo = ambiente_limpo / ".env"
    arquivo.write_text(
        "GOOGLE_API_KEY=chave-do-arquivo\n"
        "ESTEIRA_MODELO=gemini-2.5-pro\n"
        "ESTEIRA_BANCO=/tmp/outro.db\n"
    )

    config = carregar_config(arquivo)

    assert config.google_api_key == "chave-do-arquivo"
    assert config.modelo == "gemini-2.5-pro"
    assert config.banco == Path("/tmp/outro.db")
