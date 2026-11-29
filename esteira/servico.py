"""Serviço de pedidos: roda o workflow pelo Runner e devolve o objeto do contrato.

Cada pedido é uma sessão do ADK, persistida no SQLite: uma pendência sobrevive
ao reinício da API e a resposta retoma o nó que pausou.
"""

import logging
import uuid
from typing import Any

from google.adk.apps import App, ResumabilityConfig
from google.adk.events.event import Event
from google.adk.events.event_actions import EventActions
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.runners import Runner
from google.adk.sessions.base_session_service import BaseSessionService
from google.adk.sessions.session import Session
from google.adk.workflow import Workflow
from google.genai import types

from esteira.dominio import PedidoEstruturado
from esteira.trilha import Trilha
from esteira.workflow import SISTEMAS, mensagem_de_resposta

logger = logging.getLogger(__name__)

APP = "esteira"
USUARIO = "rh"


class PedidoNaoEncontrado(Exception):
    pass


class PendenciaInexistente(Exception):
    pass


class RespostaInvalida(Exception):
    pass


class ServicoPedidos:
    def __init__(
        self, workflow: Workflow, sessoes: BaseSessionService, trilha: Trilha, plugins: list[BasePlugin]
    ) -> None:
        app = App(
            name=APP,
            root_agent=workflow,
            plugins=plugins,
            resumability_config=ResumabilityConfig(is_resumable=True),
        )
        self._runner = Runner(app=app, session_service=sessoes)
        self._sessoes = sessoes
        self._trilha = trilha

    async def abrir(self, texto: str) -> dict[str, Any]:
        pedido_id = str(uuid.uuid4())
        estado = {"texto_pedido": texto, "pendencia": None, "situacao": "em_andamento"}
        await self._sessoes.create_session(app_name=APP, user_id=USUARIO, session_id=pedido_id, state=estado)
        self._trilha.registrar(pedido_id, "pedido_recebido", {"texto": texto})
        return await self._rodar(pedido_id, types.Content(role="user", parts=[types.Part(text=texto)]))

    async def responder(self, pedido_id: str, pendencia_id: str, resposta: dict[str, Any]) -> dict[str, Any]:
        sessao = await self._sessao(pedido_id)
        pendencia = sessao.state.get("pendencia")
        if not pendencia or pendencia["id"] != pendencia_id:
            raise PendenciaInexistente(pendencia_id)
        return await self._rodar(pedido_id, mensagem_de_resposta(pendencia_id, _validar(pendencia["tipo"], resposta)))

    async def consultar(self, pedido_id: str) -> dict[str, Any]:
        return _objeto(await self._sessao(pedido_id))

    async def trilha(self, pedido_id: str) -> list[dict[str, Any]]:
        await self._sessao(pedido_id)
        return self._trilha.listar(pedido_id)

    async def _sessao(self, pedido_id: str) -> Session:
        sessao = await self._sessoes.get_session(app_name=APP, user_id=USUARIO, session_id=pedido_id)
        if sessao is None:
            raise PedidoNaoEncontrado(pedido_id)
        return sessao

    async def _rodar(self, pedido_id: str, mensagem: types.Content) -> dict[str, Any]:
        """Roda até o pedido concluir ou parar numa pendência; erro que sobra vira `falhou`."""
        try:
            async for _ in self._runner.run_async(user_id=USUARIO, session_id=pedido_id, new_message=mensagem):
                pass
        except Exception as erro:  # o workflow já esgotou as retentativas: o pedido falha, a API não.
            logger.exception("pedido %s falhou", pedido_id)
            await self._marcar_falha(pedido_id, erro)
        return await self.consultar(pedido_id)

    async def _marcar_falha(self, pedido_id: str, erro: Exception) -> None:
        sessao = await self._sessao(pedido_id)
        acoes = EventActions(state_delta={"situacao": "falhou", "pendencia": None})
        await self._sessoes.append_event(sessao, Event(author=APP, actions=acoes))
        self._trilha.registrar(pedido_id, "pedido_falhou", {"erro": f"{type(erro).__name__}: {erro}"})


def _validar(tipo: str, resposta: dict[str, Any]) -> dict[str, Any]:
    if tipo == "aprovacao" and isinstance(resposta.get("aprovado"), bool):
        return {"aprovado": resposta["aprovado"]}
    texto = resposta.get("texto")
    if tipo == "dado_faltante" and isinstance(texto, str) and texto.strip():
        return {"texto": texto.strip()}
    esperado = '{"aprovado": true|false}' if tipo == "aprovacao" else '{"texto": "..."}'
    raise RespostaInvalida(f"a pendência de {tipo} espera {esperado}")


def _situacao(estado: dict[str, Any]) -> str:
    if estado.get("situacao") in ("concluido", "falhou"):
        return estado["situacao"]
    # Ainda rodando (por exemplo, numa retentativa longa): o contrato não tem "em andamento" e o pedido não falhou.
    return "aguardando_resposta"


def _pedido(estado: dict[str, Any]) -> dict[str, Any] | None:
    if estado.get("pedido"):
        return PedidoEstruturado.model_validate(estado["pedido"]).para_contrato()
    extraido = estado.get("extraido")
    if not extraido:
        return None
    # Ainda não conferido: mostra o que foi lido, sem time (que só vale depois de achado no diretório).
    return {
        "tipo": extraido.get("tipo"),
        "pessoa": extraido.get("pessoa"),
        "time": None,
        "cargo": extraido.get("cargo"),
        "nivel": extraido.get("nivel"),
    }


def _juntar(estado: dict[str, Any], prefixo: str, sufixos: tuple[str, ...]) -> list[dict[str, str]]:
    return [acesso for sufixo in sufixos for acesso in estado.get(f"{prefixo}_{sufixo}", [])]


def _objeto(sessao: Session) -> dict[str, Any]:
    estado = dict(sessao.state)
    situacao = _situacao(estado)
    return {
        "pedido_id": sessao.id,
        "situacao": situacao,
        "pendencia": estado.get("pendencia") if situacao == "aguardando_resposta" else None,
        "pedido": _pedido(estado),
        "acessos": {
            "criados": _juntar(estado, "criados", (*SISTEMAS, "sensiveis")),
            "revogados": _juntar(estado, "revogados", SISTEMAS),
        },
    }
