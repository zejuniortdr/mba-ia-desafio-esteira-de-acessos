"""Contrato HTTP da API, com o serviço substituído por um dublê."""

import httpx
import pytest

from esteira.api import criar_api
from esteira.servico import PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida

pytestmark = pytest.mark.anyio

OBJETO = {
    "pedido_id": "p1",
    "situacao": "aguardando_resposta",
    "pendencia": {"id": "x1", "tipo": "dado_faltante", "mensagem": "Qual é o time de Rodrigo Salles?"},
    "pedido": None,
    "acessos": {"criados": [], "revogados": []},
}


class ServicoFalso:
    def __init__(self) -> None:
        self.respostas: list[tuple[str, str, dict]] = []

    async def abrir(self, texto: str) -> dict:
        return OBJETO

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: dict) -> dict:
        if pedido_id != "p1":
            raise PedidoNaoEncontrado(pedido_id)
        if pendencia_id != "x1":
            raise PendenciaInexistente(pendencia_id)
        if "texto" not in resposta:
            raise RespostaInvalida("espera texto")
        self.respostas.append((pedido_id, pendencia_id, resposta))
        return OBJETO

    async def consultar(self, pedido_id: str) -> dict:
        if pedido_id != "p1":
            raise PedidoNaoEncontrado(pedido_id)
        return OBJETO

    async def trilha(self, pedido_id: str) -> list[dict]:
        if pedido_id != "p1":
            raise PedidoNaoEncontrado(pedido_id)
        return [{"horario": "2026-11-29T00:00:00.000+00:00", "etapa": "pedido_recebido", "detalhe": {}}]


@pytest.fixture
def servico() -> ServicoFalso:
    return ServicoFalso()


@pytest.fixture
async def cliente(servico):
    transporte = httpx.ASGITransport(app=criar_api(servico))
    async with httpx.AsyncClient(transport=transporte, base_url="http://api") as cliente:
        yield cliente


async def test_abrir_pedido_devolve_201_com_o_objeto(cliente):
    # Arrange
    corpo = {"texto": "Admissão do Rodrigo Salles como analista de produto pleno"}

    # Act
    resposta = await cliente.post("/pedidos", json=corpo)

    # Assert
    assert resposta.status_code == 201
    assert resposta.json() == OBJETO


@pytest.mark.parametrize("corpo", [{"texto": ""}, {"texto": "   "}, {}], ids=["vazio", "so-espacos", "sem-texto"])
async def test_pedido_sem_texto_devolve_422(cliente, corpo):
    # Arrange / Act
    resposta = await cliente.post("/pedidos", json=corpo)

    # Assert
    assert resposta.status_code == 422


@pytest.mark.parametrize(
    ("metodo", "caminho", "corpo"),
    [
        ("GET", "/pedidos/nao-existe", None),
        ("GET", "/pedidos/nao-existe/trilha", None),
        ("POST", "/pedidos/nao-existe/respostas", {"pendencia_id": "x1", "resposta": {"texto": "Dados"}}),
    ],
    ids=["consultar", "trilha", "responder"],
)
async def test_pedido_inexistente_devolve_404(cliente, metodo, caminho, corpo):
    # Arrange / Act
    resposta = await cliente.request(metodo, caminho, json=corpo)

    # Assert
    assert resposta.status_code == 404


async def test_pendencia_que_nao_existe_no_pedido_devolve_409(cliente, servico):
    # Arrange
    corpo = {"pendencia_id": "outra", "resposta": {"texto": "É do time de Dados"}}

    # Act
    resposta = await cliente.post("/pedidos/p1/respostas", json=corpo)

    # Assert
    assert resposta.status_code == 409
    assert servico.respostas == []


async def test_resposta_em_formato_errado_devolve_422(cliente):
    # Arrange
    corpo = {"pendencia_id": "x1", "resposta": {"aprovado": True}}

    # Act
    resposta = await cliente.post("/pedidos/p1/respostas", json=corpo)

    # Assert
    assert resposta.status_code == 422


async def test_responder_repassa_a_resposta_e_devolve_200(cliente, servico):
    # Arrange
    corpo = {"pendencia_id": "x1", "resposta": {"texto": "É do time de Dados"}}

    # Act
    resposta = await cliente.post("/pedidos/p1/respostas", json=corpo)

    # Assert
    assert resposta.status_code == 200
    assert servico.respostas == [("p1", "x1", {"texto": "É do time de Dados"})]


async def test_consultar_e_trilha_devolvem_200(cliente):
    # Arrange / Act
    pedido = await cliente.get("/pedidos/p1")
    trilha = await cliente.get("/pedidos/p1/trilha")

    # Assert
    assert pedido.status_code == 200
    assert pedido.json() == OBJETO
    assert trilha.status_code == 200
    assert trilha.json()[0]["etapa"] == "pedido_recebido"
