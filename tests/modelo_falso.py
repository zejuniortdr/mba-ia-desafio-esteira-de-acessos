"""Dublê do Gemini: devolve, em ordem, as extrações configuradas."""

import json
from collections.abc import AsyncGenerator

from google.adk.models.base_llm import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types
from pydantic import Field


class ModeloFalso(BaseLlm):
    model: str = "modelo-falso"
    respostas: list[dict] = Field(default_factory=list)
    instrucoes: list[str] = Field(default_factory=list)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        self.instrucoes.append(str(llm_request.config.system_instruction))
        resposta = self.respostas.pop(0)
        yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=json.dumps(resposta))]))
