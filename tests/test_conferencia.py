import pytest

from esteira.conferencia import conferir
from esteira.dominio import PedidoExtraido
from tests.diretorio_falso import DiretorioFalso

pytestmark = pytest.mark.anyio


def admissao(**campos: str | None) -> PedidoExtraido:
    base = {"tipo": "admissao", "pessoa": "Rodrigo Salles", "cargo": "analista-de-produto", "nivel": "pleno"}
    return PedidoExtraido(**{**base, **campos})


async def test_admissao_sem_time_pergunta_o_time_e_nao_monta_pedido():
    # Arrange
    extraido = admissao(time_informado=None)

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert resultado.pedido is None
    assert len(resultado.perguntas) == 1
    assert "time" in resultado.perguntas[0].lower()
    assert "Rodrigo Salles" in resultado.perguntas[0]


async def test_time_inexistente_pergunta_de_novo_citando_o_valor_informado():
    # Arrange
    diretorio = DiretorioFalso()
    extraido = admissao(time_informado="Jurídico")

    # Act
    resultado = await conferir(extraido, diretorio)

    # Assert
    assert resultado.pedido is None
    assert "Jurídico" in resultado.perguntas[0]
    assert diretorio.consultas == ["Jurídico"]


async def test_admissao_completa_resolve_o_time_pelo_nome_e_traz_o_gestor():
    # Arrange
    extraido = admissao(pessoa="Beatriz Nunes", time_informado="Plataforma", cargo="engenheiro-de-software")

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert resultado.perguntas == []
    assert resultado.pedido.time == "plataforma"
    assert resultado.pedido.email == "beatriz.nunes@nimbus.dev"
    assert resultado.gestor == {"nome": "Sofia Arantes", "email": "sofia.arantes@nimbus.dev"}


@pytest.mark.parametrize(
    ("campos", "palavra"),
    [
        ({"cargo": "advogado"}, "cargo"),
        ({"cargo": None}, "cargo"),
        ({"nivel": "estagiario"}, "nível"),
        ({"nivel": None}, "nível"),
    ],
    ids=["cargo-fora-da-lista", "sem-cargo", "nivel-fora-da-lista", "sem-nivel"],
)
async def test_cargo_ou_nivel_ausente_ou_fora_do_diretorio_vira_pergunta(campos, palavra):
    # Arrange
    extraido = admissao(time_informado="Dados", **campos)

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert resultado.pedido is None
    assert any(palavra in p.lower() for p in resultado.perguntas)


async def test_varios_dados_faltando_geram_uma_pergunta_por_dado():
    # Arrange
    extraido = admissao(time_informado=None, cargo=None, nivel=None)

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert len(resultado.perguntas) == 3


@pytest.mark.parametrize(
    "extraido",
    [PedidoExtraido(tipo=None, pessoa="Rodrigo Salles"), PedidoExtraido(tipo="admissao", pessoa=None)],
    ids=["sem-tipo", "sem-pessoa"],
)
async def test_sem_tipo_ou_sem_pessoa_pergunta_antes_de_tudo(extraido):
    # Arrange
    diretorio = DiretorioFalso()

    # Act
    resultado = await conferir(extraido, diretorio)

    # Assert
    assert resultado.pedido is None
    assert resultado.perguntas
    assert diretorio.consultas == []


async def test_desligamento_de_quem_nao_esta_no_diretorio_pergunta():
    # Arrange
    extraido = PedidoExtraido(tipo="desligamento", pessoa="Fulano de Tal")

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert resultado.pedido is None
    assert "Fulano de Tal" in resultado.perguntas[0]


async def test_desligamento_usa_os_dados_do_diretorio():
    # Arrange
    extraido = PedidoExtraido(tipo="desligamento", pessoa="Priscila Alencar")

    # Act
    resultado = await conferir(extraido, DiretorioFalso())

    # Assert
    assert resultado.perguntas == []
    assert resultado.pedido.email == "priscila.alencar@nimbus.dev"
    assert resultado.pedido.time == "dados"


async def test_time_que_nao_aparece_no_texto_do_rh_vira_pergunta():
    # Arrange: o modelo devolveu um time que o RH não escreveu
    extraido = admissao(time_informado="Dados")

    # Act
    resultado = await conferir(
        extraido, DiretorioFalso(), texto="Admissão do Rodrigo Salles, analista de produto pleno."
    )

    # Assert
    assert resultado.pedido is None
    assert "time" in resultado.perguntas[0].lower()


async def test_time_citado_com_acento_ou_caixa_diferente_e_aceito():
    # Arrange
    extraido = admissao(time_informado="Dados")

    # Act
    resultado = await conferir(extraido, DiretorioFalso(), texto="Resposta do RH: é do time de DADOS")

    # Assert
    assert resultado.pedido is not None
