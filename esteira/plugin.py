"""Plugin de auditoria: registra na trilha as perguntas, as aprovações pedidas e as respostas."""

from typing import Any

from google.adk.agents.invocation_context import InvocationContext
from google.adk.events.event import Event
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from esteira.trilha import Trilha

PEDIDO_DE_ENTRADA = "adk_request_input"
ETAPA_DA_PERGUNTA = {"dado_faltante": "pergunta_rh", "aprovacao": "aprovacao_solicitada"}
ETAPA_DA_RESPOSTA = {"dado_faltante": "resposta_rh", "aprovacao": "decisao_gestor"}


class PluginAuditoria(BasePlugin):
    def __init__(self, trilha: Trilha) -> None:
        super().__init__(name="auditoria")
        self._trilha = trilha

    async def on_event_callback(self, *, invocation_context: InvocationContext, event: Event) -> Event | None:
        for parte in event.content.parts if event.content else []:
            chamada = parte.function_call
            if chamada and chamada.name == PEDIDO_DE_ENTRADA:
                argumentos: dict[str, Any] = chamada.args or {}
                tipo = (argumentos.get("payload") or {}).get("tipo", "dado_faltante")
                detalhe = {
                    "pendencia_id": chamada.id,
                    "mensagem": argumentos.get("message"),
                    **argumentos.get("payload", {}),
                }
                self._trilha.registrar(invocation_context.session.id, ETAPA_DA_PERGUNTA[tipo], detalhe)
        return None

    async def on_user_message_callback(
        self, *, invocation_context: InvocationContext, user_message: types.Content
    ) -> types.Content | None:
        pendencia = invocation_context.session.state.get("pendencia") or {}
        for parte in user_message.parts or []:
            resposta = parte.function_response
            if resposta and resposta.name == PEDIDO_DE_ENTRADA:
                etapa = ETAPA_DA_RESPOSTA[pendencia.get("tipo", "dado_faltante")]
                self._trilha.registrar(
                    invocation_context.session.id, etapa, {"pendencia_id": resposta.id, **(resposta.response or {})}
                )
        return None
