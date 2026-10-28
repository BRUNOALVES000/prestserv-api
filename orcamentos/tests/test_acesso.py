from ..models import Orcamento
from .base import (
    MENSAGEM_SEM_PERMISSAO_MODEL,
    OrcamentoAPITestCase,
    url,
)


# (método, nome da rota, recebe {id})
ROTAS = [
    ("get", "orcamentos-listar-criar", False),
    ("post", "orcamentos-listar-criar", False),
    ("get", "orcamentos-avaliadores-elegiveis", False),
    ("get", "orcamentos-detalhar-atualizar-rascunho", True),
    ("patch", "orcamentos-detalhar-atualizar-rascunho", True),
    ("post", "orcamentos-concluir-definicao-tecnica", True),
    ("get", "orcamentos-avaliacao-tecnica", True),
    ("post", "orcamentos-concluir-avaliacao-tecnica", True),
    ("get", "orcamentos-reatribuicoes-avaliador", True),
    ("post", "orcamentos-reatribuir-avaliador", True),
    ("post", "orcamentos-concluir-precificacao", True),
    ("get", "orcamentos-pdf", True),
    ("post", "orcamentos-registrar-envio", True),
    ("post", "orcamentos-aprovar", True),
    ("post", "orcamentos-reprovar", True),
]

ROTAS_COM_PERMISSAO_DE_MODEL = [
    ("get", "orcamentos-listar-criar", False),
    ("post", "orcamentos-listar-criar", False),
    ("get", "orcamentos-avaliadores-elegiveis", False),
    ("get", "orcamentos-detalhar-atualizar-rascunho", True),
    ("patch", "orcamentos-detalhar-atualizar-rascunho", True),
    ("get", "orcamentos-avaliacao-tecnica", True),
    ("get", "orcamentos-reatribuicoes-avaliador", True),
    ("get", "orcamentos-pdf", True),
]


class AcessoTests(OrcamentoAPITestCase):
    def requisitar(self, usuario, metodo, nome, pk=None):
        return getattr(self.como(usuario), metodo)(
            url(nome, pk),
            {},
            format="json"
        )

    def test_todas_as_rotas_exigem_autenticacao(self):
        orcamento_id = self.criar_rascunho()

        for metodo, nome, com_id in ROTAS:
            with self.subTest(f"{metodo.upper()} {nome}"):
                resposta = self.requisitar(
                    None,
                    metodo,
                    nome,
                    orcamento_id if com_id else None
                )

                self.assertResposta(resposta, 401, {
                    "detail": (
                        "As credenciais de autenticação "
                        "não foram fornecidas."
                    )
                })

    def test_rotas_com_permissao_de_model_recusam_com_403(self):
        orcamento_id = self.criar_a_enviar()

        for metodo, nome, com_id in ROTAS_COM_PERMISSAO_DE_MODEL:
            with self.subTest(f"{metodo.upper()} {nome}"):
                resposta = self.requisitar(
                    self.usuario_sem_permissao,
                    metodo,
                    nome,
                    orcamento_id if com_id else None
                )

                self.assertResposta(resposta, 403, {
                    "detail": MENSAGEM_SEM_PERMISSAO_MODEL
                })

        self.assertEqual(Orcamento.objects.count(), 1)

    def test_orcamento_inexistente_devolve_404(self):
        # Cada rota com um usuário que passa na permissão dela.
        # O DRF repassa a mensagem do Http404 do get_object_or_404, em
        # inglês, e não a mensagem padrão traduzida "Não encontrado.".
        usuarios = {
            ("get", "orcamentos-detalhar-atualizar-rascunho"): (
                self.usuario_consulta
            ),
            ("patch", "orcamentos-detalhar-atualizar-rascunho"): (
                self.usuario_edicao
            ),
            ("post", "orcamentos-concluir-definicao-tecnica"): (
                self.usuario_definicao
            ),
            ("get", "orcamentos-avaliacao-tecnica"): self.usuario_consulta,
            ("post", "orcamentos-concluir-avaliacao-tecnica"): (
                self.usuario_avaliador
            ),
            ("get", "orcamentos-reatribuicoes-avaliador"): (
                self.usuario_consulta
            ),
            ("post", "orcamentos-reatribuir-avaliador"): (
                self.usuario_reatribuicao
            ),
            ("post", "orcamentos-concluir-precificacao"): (
                self.usuario_precificacao
            ),
            ("get", "orcamentos-pdf"): self.usuario_consulta,
            ("post", "orcamentos-registrar-envio"): self.usuario_envio,
            ("post", "orcamentos-aprovar"): self.usuario_decisao,
            ("post", "orcamentos-reprovar"): self.usuario_decisao,
        }

        for metodo, nome, com_id in ROTAS:
            if not com_id:
                continue

            with self.subTest(f"{metodo.upper()} {nome}"):
                resposta = self.requisitar(
                    usuarios[(metodo, nome)],
                    metodo,
                    nome,
                    999999
                )

                self.assertResposta(resposta, 404, {
                    "detail": "No Orcamento matches the given query."
                })

    def test_delete_e_put_no_detalhe_nao_sao_permitidos(self):
        # O PermissaoPadraoGlobal roda antes da checagem do método.
        orcamento_id = self.criar_rascunho()

        casos = [
            ("delete", self.usuario_edicao, 403, MENSAGEM_SEM_PERMISSAO_MODEL),
            (
                "delete",
                self.superusuario,
                405,
                'Método "DELETE" não é permitido.',
            ),
            ("put", self.usuario_edicao, 405, 'Método "PUT" não é permitido.'),
        ]

        for metodo, usuario, status, mensagem in casos:
            with self.subTest(f"{metodo.upper()} {usuario.username}"):
                resposta = self.requisitar(
                    usuario,
                    metodo,
                    "orcamentos-detalhar-atualizar-rascunho",
                    orcamento_id
                )

                self.assertResposta(resposta, status, {"detail": mensagem})
                self.assertTrue(
                    Orcamento.objects.filter(pk=orcamento_id).exists()
                )
