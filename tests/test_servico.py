"""Serviço de pedidos sobre o Runner: retomada após reinício, 409, formato da resposta e falha."""

from pathlib import Path

import httpx
import pytest
from google.adk.sessions.sqlite_session_service import SqliteSessionService
from google.adk.workflow import RetryConfig

from esteira.plugin import PluginAuditoria
from esteira.politica import carregar_politica
from esteira.servico import PedidoNaoEncontrado, PendenciaInexistente, RespostaInvalida, ServicoPedidos
from esteira.trilha import Trilha
from esteira.nos import Dependencias
from esteira.workflow import criar_workflow
from tests.diretorio_falso import DiretorioFalso
from tests.modelo_falso import ModeloFalso
from tests.sistemas_falsos import SistemasFalsos

pytestmark = pytest.mark.anyio

POLITICA = carregar_politica(Path(__file__).resolve().parent.parent / "dados" / "politica.json")
TIAGO = {
    "tipo": "admissao",
    "pessoa": "Tiago Prado",
    "time_informado": "Plataforma",
    "cargo": "engenheiro-de-software",
    "nivel": "senior",
}
TEXTO_TIAGO = "Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma."


def montar_servico(tmp_path: Path, falsos: SistemasFalsos, extracoes: list[dict]) -> ServicoPedidos:
    """Monta tudo do zero sobre os mesmos arquivos, como um processo recém-iniciado."""
    trilha = Trilha(tmp_path / "trilha.db")
    dependencias = Dependencias(
        diretorio=DiretorioFalso(),
        http=httpx.AsyncClient(base_url="http://sistemas", transport=falsos.transporte()),
        trilha=trilha,
        politica=POLITICA,
        retry=RetryConfig(max_attempts=3, initial_delay=0.01, jitter=0),
    )
    return ServicoPedidos(
        workflow=criar_workflow(dependencias, ModeloFalso(respostas=extracoes)),
        sessoes=SqliteSessionService(str(tmp_path / "sessoes.db")),
        trilha=trilha,
        plugins=[PluginAuditoria(trilha)],
    )


async def test_pendencia_sobrevive_a_um_novo_servico_e_a_aprovacao_cria_os_sensiveis(tmp_path):
    # Arrange
    falsos = SistemasFalsos()
    aberto = await montar_servico(tmp_path, falsos, [TIAGO]).abrir(TEXTO_TIAGO)
    reiniciado = montar_servico(tmp_path, falsos, [])

    # Act
    consultado = await reiniciado.consultar(aberto["pedido_id"])
    respondido = await reiniciado.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})

    # Assert
    assert consultado["situacao"] == "aguardando_resposta"
    assert consultado["pendencia"] == aberto["pendencia"]
    assert respondido["situacao"] == "concluido"
    assert respondido["pendencia"] is None
    assert {("github", "infraestrutura"), ("nuvem", "deploy-producao")} <= falsos.acessos_de("tiago.prado@nimbus.dev")
    assert {"sistema": "nuvem", "recurso": "deploy-producao"} in respondido["acessos"]["criados"]


async def test_objeto_do_pedido_tem_os_cinco_campos_do_contrato(tmp_path):
    # Arrange
    servico = montar_servico(tmp_path, SistemasFalsos(), [TIAGO])

    # Act
    objeto = await servico.abrir(TEXTO_TIAGO)

    # Assert
    assert set(objeto) == {"pedido_id", "situacao", "pendencia", "pedido", "acessos"}
    assert objeto["pedido"] == {
        "tipo": "admissao",
        "pessoa": "Tiago Prado",
        "time": "plataforma",
        "cargo": "engenheiro-de-software",
        "nivel": "senior",
    }
    assert set(objeto["acessos"]) == {"criados", "revogados"}
    assert objeto["pendencia"]["gestor"]["nome"] == "Sofia Arantes"


async def test_responder_de_novo_a_mesma_pendencia_e_recusado_e_nada_muda(tmp_path):
    # Arrange
    falsos = SistemasFalsos()
    servico = montar_servico(tmp_path, falsos, [TIAGO])
    aberto = await servico.abrir(TEXTO_TIAGO)
    await servico.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})
    escritas = list(falsos.escritas)

    # Act / Assert
    with pytest.raises(PendenciaInexistente):
        await servico.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})
    assert falsos.escritas == escritas


@pytest.mark.parametrize(
    "resposta",
    [{"texto": "sim"}, {"aprovado": "sim"}, {}],
    ids=["texto-na-aprovacao", "aprovado-nao-booleano", "vazia"],
)
async def test_resposta_com_formato_errado_nao_consome_a_pendencia(tmp_path, resposta):
    # Arrange
    servico = montar_servico(tmp_path, SistemasFalsos(), [TIAGO])
    aberto = await servico.abrir(TEXTO_TIAGO)

    # Act / Assert
    with pytest.raises(RespostaInvalida):
        await servico.responder(aberto["pedido_id"], aberto["pendencia"]["id"], resposta)
    assert (await servico.consultar(aberto["pedido_id"]))["pendencia"] == aberto["pendencia"]


async def test_dado_faltante_exige_texto(tmp_path):
    # Arrange
    sem_time = {**TIAGO, "time_informado": None}
    servico = montar_servico(tmp_path, SistemasFalsos(), [sem_time])
    aberto = await servico.abrir("Admissão do Tiago Prado, engenheiro de software sênior.")

    # Act / Assert
    with pytest.raises(RespostaInvalida):
        await servico.responder(aberto["pedido_id"], aberto["pendencia"]["id"], {"aprovado": True})


async def test_pedido_inexistente_e_recusado_em_todas_as_operacoes(tmp_path):
    # Arrange
    servico = montar_servico(tmp_path, SistemasFalsos(), [])

    # Act / Assert
    with pytest.raises(PedidoNaoEncontrado):
        await servico.consultar("nao-existe")
    with pytest.raises(PedidoNaoEncontrado):
        await servico.trilha("nao-existe")
    with pytest.raises(PedidoNaoEncontrado):
        await servico.responder("nao-existe", "x", {"aprovado": True})


async def test_sistema_fora_do_ar_alem_das_tentativas_marca_o_pedido_como_falhou(tmp_path):
    # Arrange
    falsos = SistemasFalsos()
    falsos.falhar("email", "indisponivel", 50)
    servico = montar_servico(tmp_path, falsos, [TIAGO])

    # Act
    objeto = await servico.abrir(TEXTO_TIAGO)

    # Assert
    assert objeto["situacao"] == "falhou"
    assert objeto["pendencia"] is None
    assert "pedido_falhou" in [i["etapa"] for i in await servico.trilha(objeto["pedido_id"])]


async def test_pedido_ainda_em_andamento_nao_aparece_como_falhou(tmp_path):
    # Arrange: sessão criada e ainda sem resultado, como durante uma retentativa longa
    servico = montar_servico(tmp_path, SistemasFalsos(), [])
    sessao = await servico._sessoes.create_session(
        app_name="esteira", user_id="rh", state={"texto_pedido": "x", "pendencia": None, "situacao": "em_andamento"}
    )

    # Act
    objeto = await servico.consultar(sessao.id)

    # Assert
    assert objeto["situacao"] != "falhou"
