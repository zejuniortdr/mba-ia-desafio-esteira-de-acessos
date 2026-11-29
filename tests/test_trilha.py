from esteira.trilha import Trilha


def test_trilha_sobrevive_a_uma_nova_instancia_no_mesmo_arquivo(tmp_path):
    # Arrange
    caminho = tmp_path / "esteira.db"
    Trilha(caminho).registrar("p1", "pedido_estruturado", {"time": "risco"})

    # Act
    itens = Trilha(caminho).listar("p1")

    # Assert
    assert [(i["etapa"], i["detalhe"]) for i in itens] == [("pedido_estruturado", {"time": "risco"})]
    assert itens[0]["horario"]


def test_trilha_separa_os_pedidos(tmp_path):
    # Arrange
    trilha = Trilha(tmp_path / "esteira.db")
    trilha.registrar("p1", "pedido_recebido", {"texto": "a"})
    trilha.registrar("p2", "pedido_recebido", {"texto": "b"})

    # Act
    itens = trilha.listar("p2")

    # Assert
    assert [i["detalhe"]["texto"] for i in itens] == ["b"]


def test_trilha_mantem_a_ordem_de_registro(tmp_path):
    # Arrange
    trilha = Trilha(tmp_path / "esteira.db")
    etapas = ["pedido_recebido", "pedido_estruturado", "chamada_sistema", "pedido_concluido"]
    for etapa in etapas:
        trilha.registrar("p1", etapa, {})

    # Act
    itens = trilha.listar("p1")

    # Assert
    assert [i["etapa"] for i in itens] == etapas
