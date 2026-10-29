from decimal import Decimal
from unittest import mock

from servicos.models import Servico

from ..fluxo import calcular_aprovacao_de_reprovado, calcular_reativacao
from ..models import ItemOrcamento
from .base import MENSAGEM_CLIENTE_INATIVO, criar_colaborador_do_grupo
from .test_aprovacao_reprovado import (
    MENSAGEM_APROVADO,
    MENSAGEM_NAO_REPROVADO,
    AprovacaoReprovadoTestCase,
)
from .test_decisao import MENSAGEM_SEM_PERMISSAO_DECISAO
from .test_reativacao import (
    MENSAGEM_LIMITE,
    MENSAGEM_NAO_VENCIDO,
    MENSAGEM_SEM_PERMISSAO_REATIVACAO,
    MENSAGEM_STATUS,
)


MENSAGEM_SEM_RESPALDO = (
    "Este orçamento mantém preços que não vêm do catálogo (itens por "
    "avaliação ou itens com aviso). Somente quem pode precificar "
    "orçamentos pode confirmar a renovação."
)

MENSAGEM_OBRIGATORIO = "Este campo é obrigatório."


class RenovacaoSemRespaldoTests(AprovacaoReprovadoTestCase):
    """
    A reativação de orçamento vencido e a aprovação de reprovado com a
    proposta vencida exigem também a permissão de precificar quando a
    renovação mantém algum preço que não vem do catálogo: o de um item
    por avaliação ou o de um item FIXO mantido com aviso. O
    usuario_reativacao e o usuario_decisao têm só a permissão da ação,
    como o atendente.

    Cada caso usa serviços FIXO próprios, para que a mudança no catálogo
    de um caso não alcance os outros.
    """

    def novo_servico(self, nome):
        return Servico.objects.create(
            nome=nome,
            tipo_preco="FIXO",
            preco=Decimal("50.00"),
            unidade_medida="UNIDADE",
        )

    def criar_com_fixo(self, servico, forma_envio=None):
        # 2 x 50,00 de um item FIXO. Com a forma de envio, o orçamento já
        # sai enviado (AGUARDANDO_APROVACAO).
        orcamento_id = self.criar_orcamento([
            {"servico": servico.id, "quantidade": "2"},
        ])

        if forma_envio is not None:
            self.registrar_envio(orcamento_id, forma_envio)

        return orcamento_id

    def criar_com_fixo_e_avaliacao(self, servico, forma_envio=None):
        # 2 x 50,00 do item FIXO + 1.000,00 do item AVALIACAO.
        orcamento_id = self.criar_orcamento([
            {"servico": servico.id, "quantidade": "2"},
            {"servico": self.servico_avaliacao.id},
        ])
        self.concluir_definicao(orcamento_id)
        self.concluir_avaliacao(orcamento_id)
        self.concluir_precificacao(orcamento_id)

        if forma_envio is not None:
            self.registrar_envio(orcamento_id, forma_envio)

        return orcamento_id

    def outro_servico(self, orcamento_id, servico):
        # O serviço do outro item de um orçamento com dois itens.
        return (
            ItemOrcamento.objects
            .exclude(servico=servico)
            .get(orcamento_id=orcamento_id)
            .servico
        )

    def inativar_na_gravacao(self, calcular, servico):
        """
        Envolve o cálculo da renovação. Na chamada com bloqueio, que é a do
        update(), inativa o serviço antes de calcular, como se o catálogo
        mudasse entre a validação e a gravação.
        """
        def calcular_com_catalogo_alterado(
            orcamento,
            bloquear=False,
            **kwargs
        ):
            if bloquear:
                Servico.objects.filter(pk=servico.pk).update(ativo=False)

            return calcular(orcamento, bloquear=bloquear, **kwargs)

        return calcular_com_catalogo_alterado

    def test_sem_precificar_e_recusado_com_403_sem_gravar(self):
        a_enviar = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de luminária")
        )

        alterado = self.novo_servico("Instalação de ventilador")
        aguardando = self.criar_com_fixo_e_avaliacao(alterado, "MANUAL")

        inativo = self.novo_servico("Instalação de sensor")
        com_inativo = self.criar_com_fixo(inativo)

        incompativel = self.novo_servico("Instalação de interruptor")
        com_incompativel = self.criar_com_fixo(incompativel)

        reprovado_com_avaliacao = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de campainha"),
            "MANUAL"
        )
        self.reprovar(reprovado_com_avaliacao)

        inativo_reprovado = self.novo_servico("Instalação de chuveiro")
        reprovado_com_aviso = self.criar_com_fixo(inativo_reprovado, "MANUAL")
        self.reprovar(reprovado_com_aviso)

        self.mudar_catalogo(alterado, preco=Decimal("60.00"))
        self.mudar_catalogo(inativo, ativo=False)
        self.mudar_catalogo(incompativel, unidade_medida="HORA")
        self.mudar_catalogo(inativo_reprovado, ativo=False)

        casos = [
            (
                "reativação em A_ENVIAR com item por avaliação",
                self.reativar,
                self.usuario_reativacao,
                a_enviar,
            ),
            (
                "reativação em AGUARDANDO_APROVACAO com item por avaliação "
                "e preço fixo alterado",
                self.reativar,
                self.usuario_reativacao,
                aguardando,
            ),
            (
                "reativação com serviço inativo",
                self.reativar,
                self.usuario_reativacao,
                com_inativo,
            ),
            (
                "reativação com serviço incompatível",
                self.reativar,
                self.usuario_reativacao,
                com_incompativel,
            ),
            (
                "aprovação de reprovado vencido com item por avaliação",
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_com_avaliacao,
            ),
            (
                "aprovação de reprovado vencido com serviço inativo",
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_com_aviso,
            ),
        ]

        # Os orçamentos foram criados no mesmo dia.
        with self.vencido(a_enviar):
            for descricao, confirmar, usuario, orcamento_id in casos:
                with self.subTest(descricao):
                    antes = self.estado(orcamento_id)

                    resposta = confirmar(orcamento_id, usuario=usuario)

                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_RESPALDO
                    })
                    self.assertNadaMudou(orcamento_id, antes)

    def test_sem_precificar_passa_com_todos_os_precos_do_catalogo(self):
        sem_mudanca = self.criar_com_fixo(
            self.novo_servico("Instalação de luminária")
        )

        alterado = self.novo_servico("Instalação de ventilador")
        com_mudanca = self.criar_com_fixo(alterado, "MANUAL")

        reprovado_sem_mudanca = self.criar_com_fixo(
            self.novo_servico("Instalação de campainha"),
            "MANUAL"
        )
        self.reprovar(reprovado_sem_mudanca)

        alterado_reprovado = self.novo_servico("Instalação de chuveiro")
        reprovado_com_mudanca = self.criar_com_fixo(
            alterado_reprovado,
            "MANUAL"
        )
        self.reprovar(reprovado_com_mudanca)

        self.mudar_catalogo(alterado, preco=Decimal("60.00"))
        self.mudar_catalogo(alterado_reprovado, preco=Decimal("60.00"))

        casos = [
            (
                "reativação sem mudança de preço",
                self.reativar,
                self.usuario_reativacao,
                sem_mudanca,
                "A_ENVIAR",
            ),
            (
                "reativação com preço alterado",
                self.reativar,
                self.usuario_reativacao,
                com_mudanca,
                "A_ENVIAR",
            ),
            (
                "aprovação de reprovado vencido sem mudança de preço",
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_sem_mudanca,
                "APROVADO",
            ),
            (
                "aprovação de reprovado vencido com preço alterado",
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_com_mudanca,
                "A_ENVIAR",
            ),
        ]

        with self.vencido(sem_mudanca):
            for descricao, confirmar, usuario, orcamento_id, status in casos:
                with self.subTest(descricao):
                    resposta = confirmar(orcamento_id, usuario=usuario)

                    self.assertResposta(resposta, 200)
                    self.assertEqual(resposta.json()["status"], status)

    def test_reprovado_na_validade_aprova_sem_precificar(self):
        # Dentro da validade, a proposta continua valendo: o catálogo não é
        # consultado, e nenhum preço é confirmado.
        inativo = self.novo_servico("Instalação de luminária")
        orcamento_id = self.criar_com_fixo_e_avaliacao(inativo, "MANUAL")
        self.reprovar(orcamento_id)
        self.mudar_catalogo(inativo, ativo=False)

        with self.na_validade(orcamento_id):
            previa = self.previa(orcamento_id)
            resposta = self.aprovar_reprovado(
                orcamento_id,
                usuario=self.usuario_decisao
            )

        self.assertResposta(previa, 200)
        self.assertFalse(previa.json()["exige_precificacao"])
        self.assertResposta(resposta, 200, {
            "id": orcamento_id,
            "status": "APROVADO",
            "detail": MENSAGEM_APROVADO,
        })

    def test_campos_status_cliente_e_permissao_da_acao_vem_antes(self):
        a_enviar = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de luminária")
        )
        reprovado = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de interruptor"),
            "MANUAL"
        )
        self.reprovar(reprovado)
        antes = {
            orcamento_id: self.estado(orcamento_id)
            for orcamento_id in (a_enviar, reprovado)
        }

        with self.na_validade(a_enviar):
            with self.subTest("reativação dentro da validade"):
                self.assertResposta(
                    self.reativar(a_enviar, usuario=self.usuario_reativacao),
                    400,
                    {"non_field_errors": [MENSAGEM_NAO_VENCIDO]}
                )

        # Quem não tem a permissão da ação recebe o 403 dela, e não o da
        # regra, tenha ou não a permissão de precificar.
        casos = [
            (
                "motivo ausente na reativação",
                self.reativar,
                a_enviar,
                {"motivo": None, "usuario": self.usuario_reativacao},
                400,
                {"motivo": [MENSAGEM_OBRIGATORIO]},
            ),
            (
                "motivo ausente na aprovação de reprovado",
                self.aprovar_reprovado,
                reprovado,
                {"motivo": None, "usuario": self.usuario_decisao},
                400,
                {"motivo": [MENSAGEM_OBRIGATORIO]},
            ),
            (
                "reativação de orçamento reprovado",
                self.reativar,
                reprovado,
                {"usuario": self.usuario_reativacao},
                400,
                {"non_field_errors": [MENSAGEM_STATUS]},
            ),
            (
                "aprovação de reprovado num orçamento a enviar",
                self.aprovar_reprovado,
                a_enviar,
                {"usuario": self.usuario_decisao},
                400,
                {"non_field_errors": [MENSAGEM_NAO_REPROVADO]},
            ),
            (
                "reativação sem nenhuma das duas permissões",
                self.reativar,
                a_enviar,
                {"usuario": self.usuario_sem_permissao},
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_REATIVACAO},
            ),
            (
                "reativação só com a permissão de precificar",
                self.reativar,
                a_enviar,
                {"usuario": self.usuario_precificacao},
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_REATIVACAO},
            ),
            (
                "aprovação de reprovado sem nenhuma das duas permissões",
                self.aprovar_reprovado,
                reprovado,
                {"usuario": self.usuario_sem_permissao},
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_DECISAO},
            ),
            (
                "aprovação de reprovado só com a permissão de precificar",
                self.aprovar_reprovado,
                reprovado,
                {"usuario": self.usuario_precificacao},
                403,
                {"detail": MENSAGEM_SEM_PERMISSAO_DECISAO},
            ),
        ]

        casos_cliente_inativo = [
            (
                "reativação com cliente inativo",
                self.reativar,
                a_enviar,
                self.usuario_reativacao,
            ),
            (
                "aprovação de reprovado com cliente inativo",
                self.aprovar_reprovado,
                reprovado,
                self.usuario_decisao,
            ),
        ]

        with self.vencido(a_enviar):
            for descricao, confirmar, alvo, argumentos, codigo, corpo in casos:
                with self.subTest(descricao):
                    resposta = confirmar(alvo, **argumentos)

                    self.assertResposta(resposta, codigo, corpo)

            self.desativar_cliente()

            for descricao, confirmar, alvo, usuario in casos_cliente_inativo:
                with self.subTest(descricao):
                    resposta = confirmar(alvo, usuario=usuario)

                    self.assertResposta(resposta, 400, {
                        "cliente": [MENSAGEM_CLIENTE_INATIVO]
                    })

        for orcamento_id, estado in antes.items():
            self.assertNadaMudou(orcamento_id, estado)

    def test_limite_do_total_vem_depois_da_regra(self):
        reativacao_id, servico_reativacao = self.criar_perto_do_limite()
        reprovado_id, servico_reprovado = self.criar_perto_do_limite()
        self.registrar_envio(reprovado_id)
        self.reprovar(reprovado_id)

        # 10 x 6.500.000,00 + 4 x 9.000.000,00, mantido com aviso, dá
        # 101.000.000,00, acima do limite.
        for orcamento_id, servico in (
            (reativacao_id, servico_reativacao),
            (reprovado_id, servico_reprovado),
        ):
            self.mudar_catalogo(servico, preco=Decimal("6500000.00"))
            self.mudar_catalogo(
                self.outro_servico(orcamento_id, servico),
                ativo=False
            )

        casos = [
            (
                "reativação",
                self.reativar,
                reativacao_id,
                (
                    self.usuario_reativacao,
                    self.usuario_reativacao_precificacao,
                ),
            ),
            (
                "aprovação de reprovado",
                self.aprovar_reprovado,
                reprovado_id,
                (
                    self.usuario_decisao,
                    self.usuario_decisao_precificacao,
                ),
            ),
        ]

        with self.vencido(reativacao_id):
            for descricao, confirmar, alvo, usuarios in casos:
                sem_precificar, com_precificar = usuarios

                with self.subTest(descricao):
                    antes = self.estado(alvo)

                    self.assertResposta(
                        confirmar(alvo, usuario=sem_precificar),
                        403,
                        {"detail": MENSAGEM_SEM_RESPALDO}
                    )
                    self.assertResposta(
                        confirmar(alvo, usuario=com_precificar),
                        400,
                        {"non_field_errors": [MENSAGEM_LIMITE]}
                    )
                    self.assertNadaMudou(alvo, antes)

    def test_previa_informa_se_a_confirmacao_exige_precificar(self):
        so_catalogo = self.criar_com_fixo(
            self.novo_servico("Instalação de luminária")
        )

        alterado = self.novo_servico("Instalação de ventilador")
        com_mudanca = self.criar_com_fixo(alterado, "MANUAL")

        com_avaliacao = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de sensor")
        )

        inativo = self.novo_servico("Instalação de interruptor")
        com_inativo = self.criar_com_fixo(inativo)

        incompativel = self.novo_servico("Instalação de campainha")
        com_incompativel = self.criar_com_fixo(incompativel)

        reprovado_so_catalogo = self.criar_com_fixo(
            self.novo_servico("Instalação de chuveiro"),
            "MANUAL"
        )
        self.reprovar(reprovado_so_catalogo)

        reprovado_com_avaliacao = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de exaustor"),
            "MANUAL"
        )
        self.reprovar(reprovado_com_avaliacao)

        inativo_reprovado = self.novo_servico("Instalação de tomada dupla")
        reprovado_com_aviso = self.criar_com_fixo(inativo_reprovado, "MANUAL")
        self.reprovar(reprovado_com_aviso)

        self.mudar_catalogo(alterado, preco=Decimal("60.00"))
        self.mudar_catalogo(inativo, ativo=False)
        self.mudar_catalogo(incompativel, unidade_medida="HORA")
        self.mudar_catalogo(inativo_reprovado, ativo=False)

        casos = [
            ("só com preços do catálogo", so_catalogo, False),
            ("com preço do catálogo alterado", com_mudanca, False),
            ("com item por avaliação", com_avaliacao, True),
            ("com serviço inativo", com_inativo, True),
            ("com serviço incompatível", com_incompativel, True),
            (
                "reprovado vencido só com preços do catálogo",
                reprovado_so_catalogo,
                False,
            ),
            (
                "reprovado vencido com item por avaliação",
                reprovado_com_avaliacao,
                True,
            ),
            (
                "reprovado vencido com serviço inativo",
                reprovado_com_aviso,
                True,
            ),
        ]

        # O campo diz respeito ao orçamento, e não a quem pede: o valor é o
        # mesmo para quem pode e para quem não pode precificar.
        usuarios = (self.usuario_consulta, self.superusuario)

        with self.vencido(so_catalogo):
            for descricao, orcamento_id, esperado in casos:
                for usuario in usuarios:
                    with self.subTest(descricao, usuario=usuario.username):
                        resposta = self.previa(orcamento_id, usuario)

                        self.assertResposta(resposta, 200)
                        self.assertIs(
                            resposta.json()["exige_precificacao"],
                            esperado
                        )

        # Dentro da validade, a aprovação de reprovado não renova a
        # proposta, nem com item por avaliação.
        with self.na_validade(reprovado_com_avaliacao):
            for usuario in usuarios:
                with self.subTest(
                    "reprovado na validade com item por avaliação",
                    usuario=usuario.username
                ):
                    resposta = self.previa(reprovado_com_avaliacao, usuario)

                    self.assertResposta(resposta, 200)
                    self.assertIs(
                        resposta.json()["exige_precificacao"],
                        False
                    )

    def test_vale_o_catalogo_do_momento_da_confirmacao(self):
        servico_reativacao = self.novo_servico("Instalação de luminária")
        reativacao_id = self.criar_com_fixo(servico_reativacao)

        servico_reprovado = self.novo_servico("Instalação de interruptor")
        reprovado_id = self.criar_com_fixo(servico_reprovado, "MANUAL")
        self.reprovar(reprovado_id)

        casos = [
            (
                "reativação",
                self.reativar,
                self.usuario_reativacao,
                reativacao_id,
                servico_reativacao,
            ),
            (
                "aprovação de reprovado",
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_id,
                servico_reprovado,
            ),
        ]

        # Entre a prévia e a confirmação, o serviço é inativado no catálogo.
        with self.vencido(reativacao_id):
            for descricao, confirmar, usuario, alvo, servico in casos:
                with self.subTest(descricao):
                    antes = self.estado(alvo)

                    previa = self.previa(alvo)
                    self.mudar_catalogo(servico, ativo=False)
                    resposta = confirmar(alvo, usuario=usuario)

                    self.assertResposta(previa, 200)
                    self.assertFalse(previa.json()["exige_precificacao"])
                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_RESPALDO
                    })
                    self.assertNadaMudou(alvo, antes)

    def test_regra_conferida_de_novo_na_gravacao(self):
        servico_reativacao = self.novo_servico("Instalação de luminária")
        reativacao_id = self.criar_com_fixo(servico_reativacao)

        servico_reprovado = self.novo_servico("Instalação de interruptor")
        reprovado_id = self.criar_com_fixo(servico_reprovado, "MANUAL")
        self.reprovar(reprovado_id)

        # Os cálculos originais vêm de orcamentos.fluxo: buscá-los pelo
        # módulo dos serializers cairia no próprio mock.
        casos = [
            (
                "reativação",
                calcular_reativacao,
                self.reativar,
                self.usuario_reativacao,
                reativacao_id,
                servico_reativacao,
            ),
            (
                "aprovação de reprovado",
                calcular_aprovacao_de_reprovado,
                self.aprovar_reprovado,
                self.usuario_decisao,
                reprovado_id,
                servico_reprovado,
            ),
        ]

        with self.vencido(reativacao_id):
            for caso in casos:
                descricao, calcular, confirmar, usuario, alvo, servico = caso

                with self.subTest(descricao):
                    antes = self.estado(alvo)

                    with mock.patch(
                        f"orcamentos.serializers.{calcular.__name__}",
                        side_effect=self.inativar_na_gravacao(
                            calcular,
                            servico
                        )
                    ) as calculo:
                        resposta = confirmar(alvo, usuario=usuario)

                    # O validate() calcula sem bloqueio, com o serviço ainda
                    # ativo, e passa; o update() calcula com bloqueio, já
                    # com o serviço inativo.
                    self.assertEqual(
                        [
                            chamada.kwargs.get("bloquear", False)
                            for chamada in calculo.call_args_list
                        ],
                        [False, True]
                    )
                    self.assertResposta(resposta, 403, {
                        "detail": MENSAGEM_SEM_RESPALDO
                    })
                    self.assertNadaMudou(alvo, antes)

                    # A inativação foi desfeita com a transação do update().
                    self.assertTrue(Servico.objects.get(pk=servico.pk).ativo)

    def test_atendente_recusado_e_gestor_confirma_com_os_grupos(self):
        atendente = criar_colaborador_do_grupo(
            "Atendente do Grupo",
            "ATENDENTE"
        ).usuario
        gestor = criar_colaborador_do_grupo(
            "Gestor do Grupo",
            "GESTOR"
        ).usuario

        reativacao_id = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de luminária")
        )
        reprovado_id = self.criar_com_fixo_e_avaliacao(
            self.novo_servico("Instalação de interruptor"),
            "MANUAL"
        )
        self.reprovar(reprovado_id)

        casos = [
            ("reativação", self.reativar, reativacao_id, "A_ENVIAR"),
            (
                "aprovação de reprovado",
                self.aprovar_reprovado,
                reprovado_id,
                "APROVADO",
            ),
        ]

        with self.vencido(reativacao_id):
            for descricao, confirmar, alvo, status in casos:
                with self.subTest(descricao):
                    antes = self.estado(alvo)

                    self.assertResposta(
                        confirmar(alvo, usuario=atendente),
                        403,
                        {"detail": MENSAGEM_SEM_RESPALDO}
                    )
                    self.assertNadaMudou(alvo, antes)

                    resposta = confirmar(alvo, usuario=gestor)

                    self.assertResposta(resposta, 200)
                    self.assertEqual(resposta.json()["status"], status)
