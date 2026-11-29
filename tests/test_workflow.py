"""Fluxos completos do workflow com dublês do modelo, do diretório e dos sistemas."""

from pathlib import Path
from typing import Any

import httpx
import pytest
from google.adk.apps import App, ResumabilityConfig
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.workflow import RetryConfig
from google.genai import types

from esteira.plugin import PluginAuditoria
from esteira.politica import calcular_plano, carregar_politica
from esteira.trilha import Trilha
from esteira.workflow import Dependencias, criar_workflow, mensagem_de_resposta
from tests.diretorio_falso import DiretorioFalso
from tests.modelo_falso import ModeloFalso
from tests.sistemas_falsos import SistemasFalsos

pytestmark = pytest.mark.anyio

POLITICA = carregar_politica(Path(__file__).resolve().parent.parent / "dados" / "politica.json")
MARCOS = "marcos.vieira@nimbus.dev"
PRISCILA = "priscila.alencar@nimbus.dev"


def extracao(tipo: str, pessoa: str, time: str | None = None, cargo: str | None = None, nivel: str | None = None):
    return {"tipo": tipo, "pessoa": pessoa, "time_informado": time, "cargo": cargo, "nivel": nivel}


def esperado(time: str, nivel: str, email: str, com_sensiveis: bool = True) -> set[tuple[str, str]]:
    plano = calcular_plano(POLITICA, time, nivel, email)
    acessos = plano.comuns + (plano.sensiveis if com_sensiveis else [])
    return {(a.sistema, a.recurso) for a in acessos}


class Execucao:
    def __init__(self, tmp_path: Path, extracoes: list[dict], falsos: SistemasFalsos | None = None) -> None:
        self.falsos = falsos or SistemasFalsos()
        self.trilha = Trilha(tmp_path / "esteira.db")
        self.modelo = ModeloFalso(respostas=extracoes)
        http = httpx.AsyncClient(base_url="http://sistemas", transport=self.falsos.transporte())
        dependencias = Dependencias(
            diretorio=DiretorioFalso(),
            http=http,
            trilha=self.trilha,
            politica=POLITICA,
            retry=RetryConfig(max_attempts=8, initial_delay=0.01, jitter=0),
        )
        app = App(
            name="esteira",
            root_agent=criar_workflow(dependencias, self.modelo),
            plugins=[PluginAuditoria(self.trilha)],
            resumability_config=ResumabilityConfig(is_resumable=True),
        )
        self.sessoes = InMemorySessionService()
        self.runner = Runner(app=app, session_service=self.sessoes)
        self.pedido_id = "pedido-1"

    async def _rodar(self, mensagem: types.Content) -> dict[str, Any]:
        async for _ in self.runner.run_async(user_id="rh", session_id=self.pedido_id, new_message=mensagem):
            pass
        sessao = await self.sessoes.get_session(app_name="esteira", user_id="rh", session_id=self.pedido_id)
        return dict(sessao.state)

    async def abrir(self, texto: str) -> dict[str, Any]:
        await self.sessoes.create_session(
            app_name="esteira", user_id="rh", session_id=self.pedido_id, state={"texto_pedido": texto}
        )
        return await self._rodar(types.Content(role="user", parts=[types.Part(text=texto)]))

    async def responder(self, estado: dict[str, Any], resposta: dict[str, Any]) -> dict[str, Any]:
        return await self._rodar(mensagem_de_resposta(estado["pendencia"]["id"], resposta))


async def test_admissao_completa_cria_exatamente_o_plano_e_conclui(tmp_path):
    # Arrange
    execucao = Execucao(tmp_path, [extracao("admissao", "Carla Mendes", "Risco", "engenheiro-de-software", "pleno")])

    # Act
    estado = await execucao.abrir("Admissão da Carla Mendes, engenheira de software plena no time de Risco.")

    # Assert
    assert estado["situacao"] == "concluido"
    assert estado.get("pendencia") is None
    assert execucao.falsos.acessos_de("carla.mendes@nimbus.dev") == esperado(
        "risco", "pleno", "carla.mendes@nimbus.dev"
    )


async def test_admissao_sem_time_pausa_sem_criar_nada_e_retoma_com_a_resposta(tmp_path):
    # Arrange
    rodrigo = "rodrigo.salles@nimbus.dev"
    execucao = Execucao(
        tmp_path,
        [
            extracao("admissao", "Rodrigo Salles", None, "analista-de-produto", "pleno"),
            extracao("admissao", "Rodrigo Salles", "Jurídico", "analista-de-produto", "pleno"),
            extracao("admissao", "Rodrigo Salles", "Dados", "analista-de-produto", "pleno"),
        ],
    )

    # Act
    primeira = await execucao.abrir("Admissão do Rodrigo Salles como analista de produto pleno.")
    segunda = await execucao.responder(primeira, {"texto": "É do time Jurídico"})
    escritas_antes_de_completar = list(execucao.falsos.escritas)
    terceira = await execucao.responder(segunda, {"texto": "É do time de Dados"})

    # Assert
    assert primeira["pendencia"]["tipo"] == "dado_faltante"
    assert segunda["pendencia"]["tipo"] == "dado_faltante"
    assert segunda["pendencia"]["id"] != primeira["pendencia"]["id"]
    assert "Jurídico" in segunda["pendencia"]["mensagem"]
    assert escritas_antes_de_completar == []
    assert terceira["situacao"] == "concluido"
    assert execucao.falsos.acessos_de(rodrigo) == esperado("dados", "pleno", rodrigo)


async def test_respostas_do_rh_chegam_ao_modelo_na_nova_leitura(tmp_path):
    # Arrange
    modelo_extracoes = [
        extracao("admissao", "Rodrigo Salles", None, "analista-de-produto", "pleno"),
        extracao("admissao", "Rodrigo Salles", "Dados", "analista-de-produto", "pleno"),
    ]
    execucao = Execucao(tmp_path, modelo_extracoes)
    primeira = await execucao.abrir("Admissão do Rodrigo Salles como analista de produto pleno.")

    # Act
    await execucao.responder(primeira, {"texto": "É do time de Dados"})

    # Assert
    assert len(execucao.modelo.instrucoes) == 2
    assert "É do time de Dados" in execucao.modelo.instrucoes[1]
    assert "É do time de Dados" not in execucao.modelo.instrucoes[0]


async def test_sensivel_espera_o_gestor_com_os_comuns_ja_criados(tmp_path):
    # Arrange
    beatriz = "beatriz.nunes@nimbus.dev"
    execucao = Execucao(
        tmp_path, [extracao("admissao", "Beatriz Nunes", "Plataforma", "engenheiro-de-software", "senior")]
    )

    # Act
    estado = await execucao.abrir("Admissão da Beatriz Nunes, engenheira de software sênior no time de Plataforma.")

    # Assert
    assert estado["pendencia"]["tipo"] == "aprovacao"
    assert estado["pendencia"]["gestor"]["nome"] == "Sofia Arantes"
    assert {(a["sistema"], a["recurso"]) for a in estado["pendencia"]["acessos_sensiveis"]} == {
        ("github", "infraestrutura"),
        ("nuvem", "deploy-producao"),
    }
    assert execucao.falsos.acessos_de(beatriz) == esperado("plataforma", "senior", beatriz, com_sensiveis=False)


@pytest.mark.parametrize(("aprovado", "com_sensiveis"), [(False, False), (True, True)], ids=["recusa", "aprovacao"])
async def test_decisao_do_gestor_conclui_com_ou_sem_os_sensiveis(tmp_path, aprovado, com_sensiveis):
    # Arrange
    tiago = "tiago.prado@nimbus.dev"
    execucao = Execucao(
        tmp_path, [extracao("admissao", "Tiago Prado", "Plataforma", "engenheiro-de-software", "senior")]
    )
    pausado = await execucao.abrir("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma.")

    # Act
    estado = await execucao.responder(pausado, {"aprovado": aprovado})

    # Assert
    assert estado["situacao"] == "concluido"
    assert estado.get("pendencia") is None
    assert execucao.falsos.acessos_de(tiago) == esperado("plataforma", "senior", tiago, com_sensiveis)


async def test_falhas_transitorias_concluem_sem_duplicar_nada(tmp_path):
    # Arrange
    renata = "renata.duarte@nimbus.dev"
    falsos = SistemasFalsos()
    falsos.falhar("chat", "indisponivel", 3)
    falsos.falhar("nuvem", "grava_e_falha", 1)
    execucao = Execucao(
        tmp_path, [extracao("admissao", "Renata Duarte", "Pagamentos", "analista-de-produto", "junior")], falsos
    )

    # Act
    estado = await execucao.abrir("Admissão da Renata Duarte, analista de produto júnior no time de Pagamentos.")

    # Assert
    assert estado["situacao"] == "concluido"
    assert falsos.acessos_de(renata) == esperado("pagamentos", "junior", renata)
    assert "duplicado" not in falsos.efeitos
    assert all(falsos.registros_chat(canal, renata) == 1 for canal in ("geral", "avisos", "pagamentos"))


async def test_desligamento_remove_tudo_da_pessoa_e_preserva_os_outros(tmp_path):
    # Arrange
    falsos = SistemasFalsos()
    for pessoa, time, nivel in ((MARCOS, "pagamentos", "senior"), (PRISCILA, "dados", "pleno")):
        falsos.conceder_direto(pessoa, sorted(esperado(time, nivel, pessoa)))
    priscila_antes = falsos.acessos_de(PRISCILA)
    falsos.falhar("email", "indisponivel", 2)
    execucao = Execucao(tmp_path, [extracao("desligamento", "Marcos Vieira")], falsos)

    # Act
    estado = await execucao.abrir("Desligamento do Marcos Vieira, último dia 30/04.")

    # Assert
    assert estado["situacao"] == "concluido"
    assert falsos.acessos_de(MARCOS) == set()
    assert falsos.acessos_de(PRISCILA) == priscila_antes
    revogados = {
        (a["sistema"], a["recurso"]) for chave, itens in estado.items() if chave.startswith("revogados_") for a in itens
    }
    assert revogados == esperado("pagamentos", "senior", MARCOS)


async def test_trilha_tem_pedido_estruturado_decisao_e_chamadas_aos_sistemas(tmp_path):
    # Arrange
    execucao = Execucao(
        tmp_path, [extracao("admissao", "Tiago Prado", "Plataforma", "engenheiro-de-software", "senior")]
    )
    pausado = await execucao.abrir("Admissão do Tiago Prado, engenheiro de software sênior no time de Plataforma.")

    # Act
    await execucao.responder(pausado, {"aprovado": True})

    # Assert
    itens = execucao.trilha.listar(execucao.pedido_id)
    etapas = [i["etapa"] for i in itens]
    estruturado = next(i["detalhe"] for i in itens if i["etapa"] == "pedido_estruturado")
    decisao = next(i["detalhe"] for i in itens if i["etapa"] == "decisao_gestor")
    chamadas = [i["detalhe"] for i in itens if i["etapa"] == "chamada_sistema"]
    assert estruturado["time"] == "plataforma"
    assert decisao["aprovado"] is True
    assert "aprovacao_solicitada" in etapas
    assert {c["sistema"] for c in chamadas} == {"email", "github", "chat", "nuvem"}
    assert all("status" in c and "resultado" in c for c in chamadas)
