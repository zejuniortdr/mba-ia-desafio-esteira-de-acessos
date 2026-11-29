from collections.abc import Awaitable, Callable

import httpx
import pytest

from esteira.dominio import Acesso
from esteira.politica import AlvosDeRevogacao
from esteira.sistemas import ClienteSistemas, SistemaIndisponivel
from tests.sistemas_falsos import SistemasFalsos

pytestmark = pytest.mark.anyio

RENATA = "renata.duarte@nimbus.dev"
PRISCILA = "priscila.alencar@nimbus.dev"
ALVOS = AlvosDeRevogacao(times_github=["dados", "pagamentos"], canais=["geral", "dados"])


@pytest.fixture
def falsos() -> SistemasFalsos:
    return SistemasFalsos()


@pytest.fixture
def chamadas() -> list[dict]:
    return []


@pytest.fixture
def cliente(falsos: SistemasFalsos, chamadas: list[dict]) -> ClienteSistemas:
    http = httpx.AsyncClient(base_url="http://sistemas", transport=falsos.transporte())
    return ClienteSistemas(http, chamadas.append)


async def insistir(operacao: Callable[[], Awaitable[object]], tentativas: int = 10) -> int:
    """Faz o papel da retentativa do workflow: repete enquanto o sistema estiver indisponível."""
    for tentativa in range(1, tentativas + 1):
        try:
            await operacao()
            return tentativa
        except SistemaIndisponivel:
            continue
    raise AssertionError("não concluiu")


async def _guardar(destino: list, operacao: Awaitable[object]) -> None:
    destino.append(await operacao)


async def test_nuvem_que_grava_e_falha_nao_duplica_na_nova_tentativa(falsos, cliente):
    # Arrange
    falsos.falhar("nuvem", "grava_e_falha", 1)
    acesso = Acesso(sistema="nuvem", recurso="leitura-basica")

    # Act
    tentativas = await insistir(lambda: cliente.conceder("p1", RENATA, acesso))

    # Assert
    assert tentativas == 2
    assert falsos.atribuicoes(RENATA, "leitura-basica") == 1
    assert "duplicado" not in falsos.efeitos


async def test_chat_indisponivel_repetido_com_a_mesma_chave_nao_duplica(falsos, cliente):
    # Arrange
    falsos.falhar("chat", "indisponivel", 3)
    acesso = Acesso(sistema="chat", recurso="geral")

    # Act
    tentativas = await insistir(lambda: cliente.conceder("p1", RENATA, acesso))
    await cliente.conceder("p1", RENATA, acesso)

    # Assert
    assert tentativas == 4
    assert falsos.registros_chat("geral", RENATA) == 1
    assert "duplicado" not in falsos.efeitos


async def test_chat_que_grava_e_falha_nao_duplica(falsos, cliente):
    # Arrange
    falsos.falhar("chat", "grava_e_falha", 1)
    acesso = Acesso(sistema="chat", recurso="geral")

    # Act
    await insistir(lambda: cliente.conceder("p1", RENATA, acesso))

    # Assert
    assert falsos.registros_chat("geral", RENATA) == 1
    assert "duplicado" not in falsos.efeitos


@pytest.mark.parametrize(
    "acesso",
    [Acesso(sistema="email", recurso=RENATA), Acesso(sistema="github", recurso="pagamentos")],
    ids=["email-409", "github-ja-membro"],
)
async def test_conceder_o_que_ja_existe_conta_como_sucesso(falsos, cliente, acesso):
    # Arrange
    falsos.falhar(acesso.sistema, "grava_e_falha", 1)

    # Act
    tentativas = await insistir(lambda: cliente.conceder("p1", RENATA, acesso))

    # Assert
    assert tentativas == 2
    assert falsos.acessos_de(RENATA) == {(acesso.sistema, acesso.recurso)}


@pytest.mark.parametrize("modo", ["indisponivel", "grava_e_falha"])
async def test_erro_do_servidor_vira_sistema_indisponivel(falsos, cliente, modo):
    # Arrange
    falsos.falhar("email", modo, 1)

    # Act / Assert
    with pytest.raises(SistemaIndisponivel):
        await cliente.conceder("p1", RENATA, Acesso(sistema="email", recurso=RENATA))


async def test_revogar_remove_so_da_pessoa_e_devolve_o_que_saiu(falsos, cliente):
    # Arrange
    plano = [("email", ""), ("github", "dados"), ("chat", "geral"), ("chat", "dados"), ("nuvem", "dados-leitura")]
    falsos.conceder_direto(RENATA, plano)
    falsos.conceder_direto(PRISCILA, plano)
    antes_priscila = falsos.acessos_de(PRISCILA)

    # Act
    revogados = []
    for sistema in ("email", "github", "chat", "nuvem"):
        revogados += await cliente.revogar(sistema, RENATA, ALVOS)

    # Assert
    assert falsos.acessos_de(RENATA) == set()
    assert falsos.acessos_de(PRISCILA) == antes_priscila
    assert set(revogados) == {
        Acesso(sistema="email", recurso=RENATA),
        Acesso(sistema="github", recurso="dados"),
        Acesso(sistema="chat", recurso="geral"),
        Acesso(sistema="chat", recurso="dados"),
        Acesso(sistema="nuvem", recurso="dados-leitura"),
    }


async def test_revogar_todas_as_atribuicoes_da_nuvem_inclusive_sensiveis(falsos, cliente):
    # Arrange
    falsos.conceder_direto(RENATA, [("nuvem", "deploy-producao"), ("nuvem", "leitura-basica")])

    # Act
    revogados = await cliente.revogar("nuvem", RENATA, ALVOS)

    # Assert
    assert falsos.acessos_de(RENATA) == set()
    assert {a.recurso for a in revogados} == {"deploy-producao", "leitura-basica"}


async def test_revogar_email_que_grava_e_falha_conclui_na_nova_tentativa(falsos, cliente):
    # Arrange
    falsos.conceder_direto(RENATA, [("email", "")])
    falsos.falhar("email", "grava_e_falha", 1)

    # Act
    resultado: list[list[Acesso]] = []
    await insistir(lambda: _guardar(resultado, cliente.revogar("email", RENATA, ALVOS)))

    # Assert
    assert falsos.acessos_de(RENATA) == set()
    assert resultado == [[Acesso(sistema="email", recurso=RENATA)]]


async def test_revogar_quem_nao_tem_acesso_nao_escreve_nada(falsos, cliente):
    # Arrange / Act
    revogados = []
    for sistema in ("github", "chat", "nuvem"):
        revogados += await cliente.revogar(sistema, RENATA, ALVOS)

    # Assert
    assert revogados == []
    assert falsos.escritas == []


async def test_cada_chamada_de_escrita_e_registrada_com_status_e_resultado(falsos, cliente, chamadas):
    # Arrange
    falsos.falhar("nuvem", "indisponivel", 1)
    acesso = Acesso(sistema="nuvem", recurso="leitura-basica")

    # Act
    await insistir(lambda: cliente.conceder("p1", RENATA, acesso))

    # Assert
    escritas = [c for c in chamadas if c["metodo"] == "POST"]
    assert [(c["sistema"], c["status"], c["resultado"]) for c in escritas] == [
        ("nuvem", 503, "indisponivel"),
        ("nuvem", 201, "criado"),
    ]
