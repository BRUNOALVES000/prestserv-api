import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('clientes', '0003_alter_cliente_email_alter_enderecocliente_cep_and_more'),
        ('colaboradores', '0002_enderecocolaborador'),
        ('servicos', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Orcamento',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('status', models.CharField(choices=[('RASCUNHO', 'RASCUNHO'), ('DEFINICAO_TECNICA', 'DEFINICAO_TECNICA'), ('AVALIACAO_TECNICA', 'AVALIACAO_TECNICA'), ('PRECIFICACAO', 'PRECIFICACAO'), ('A_ENVIAR', 'A_ENVIAR'), ('AGUARDANDO_APROVACAO', 'AGUARDANDO_APROVACAO'), ('APROVADO', 'APROVADO'), ('REPROVADO', 'REPROVADO')], default='RASCUNHO', max_length=30)),
                ('motivo_rascunho', models.CharField(blank=True, choices=[('AGUARDANDO_INFORMACOES', 'AGUARDANDO_INFORMACOES'), ('PESQUISA', 'PESQUISA'), ('ANALISE', 'ANALISE'), ('MONTAGEM_PROPOSTA', 'MONTAGEM_PROPOSTA'), ('OUTRO', 'OUTRO')], max_length=30)),
                ('descricao_motivo_rascunho', models.TextField(blank=True, max_length=500)),
                ('observacoes', models.TextField(blank=True, max_length=1000)),
                ('cliente_nome', models.CharField(blank=True, max_length=200)),
                ('cliente_documento', models.CharField(blank=True, max_length=20)),
                ('cliente_telefone', models.CharField(blank=True, max_length=20)),
                ('cliente_email', models.EmailField(blank=True, max_length=200)),
                ('cep_execucao', models.CharField(blank=True, max_length=8)),
                ('logradouro_execucao', models.CharField(blank=True, max_length=200)),
                ('numero_execucao', models.CharField(blank=True, max_length=10)),
                ('complemento_execucao', models.CharField(blank=True, max_length=200)),
                ('bairro_execucao', models.CharField(blank=True, max_length=100)),
                ('cidade_execucao', models.CharField(blank=True, max_length=100)),
                ('estado_execucao', models.CharField(blank=True, max_length=2)),
                ('data_avaliacao', models.DateField(blank=True, null=True)),
                ('avaliacao_concluida_em', models.DateTimeField(blank=True, null=True)),
                ('valor_total', models.DecimalField(blank=True, decimal_places=2, max_digits=10, null=True)),
                ('criado_em', models.DateTimeField(auto_now_add=True)),
                ('concluido_em', models.DateTimeField(blank=True, null=True)),
                ('data_validade', models.DateField(blank=True, null=True)),
                ('forma_envio', models.CharField(blank=True, choices=[('EMAIL', 'EMAIL'), ('MANUAL', 'MANUAL')], max_length=20)),
                ('enviado_em', models.DateTimeField(blank=True, null=True)),
                ('email_envio', models.EmailField(blank=True, max_length=200)),
                ('decisao_em', models.DateTimeField(blank=True, null=True)),
                ('motivo_reprovacao', models.CharField(blank=True, choices=[('PRECO', 'PRECO'), ('PRAZO', 'PRAZO'), ('CONCORRENTE', 'CONCORRENTE'), ('DESISTENCIA', 'DESISTENCIA'), ('OUTRO', 'OUTRO')], max_length=20)),
                ('descricao_motivo_reprovacao', models.TextField(blank=True, max_length=500)),
                ('avaliacao_realizada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='avaliacoes_orcamentos_realizadas', to='colaboradores.colaborador')),
                ('avaliador_responsavel', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='orcamentos_para_avaliacao', to='colaboradores.colaborador')),
                ('cliente', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='orcamentos', to='clientes.cliente')),
                ('criado_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='orcamentos_criados', to=settings.AUTH_USER_MODEL)),
                ('decisao_registrada_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='decisoes_orcamentos_registradas', to=settings.AUTH_USER_MODEL)),
                ('enviado_por', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='orcamentos_enviados', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-criado_em'],
                'permissions': [('definir_tecnica_orcamento', 'Pode realizar definição técnica do orçamento'), ('avaliar_orcamento', 'Pode realizar avaliação técnica do orçamento'), ('precificar_orcamento', 'Pode precificar orçamento'), ('reatribuir_avaliador_orcamento', 'Pode reatribuir avaliador do orçamento'), ('enviar_orcamento', 'Pode enviar orçamento'), ('decidir_orcamento', 'Pode registrar decisão do orçamento')],
            },
        ),
        migrations.CreateModel(
            name='ReatribuicaoAvaliadorOrcamento',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('motivo', models.TextField(max_length=500)),
                ('data_anterior', models.DateField(blank=True, null=True)),
                ('data_nova', models.DateField(blank=True, null=True)),
                ('alterado_em', models.DateTimeField(auto_now_add=True)),
                ('alterado_por', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reatribuicoes_avaliador_realizadas', to=settings.AUTH_USER_MODEL)),
                ('avaliador_anterior', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reatribuicoes_como_avaliador_anterior', to='colaboradores.colaborador')),
                ('avaliador_novo', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='reatribuicoes_como_avaliador_novo', to='colaboradores.colaborador')),
                ('orcamento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='reatribuicoes_avaliador', to='orcamentos.orcamento')),
            ],
            options={
                'ordering': ['-alterado_em'],
            },
        ),
        migrations.CreateModel(
            name='ItemOrcamento',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('nome_servico', models.CharField(max_length=200)),
                ('descricao_servico', models.TextField(blank=True, max_length=500)),
                ('tipo_preco', models.CharField(choices=[('FIXO', 'FIXO'), ('AVALIACAO', 'AVALIACAO')], max_length=20)),
                ('descricao_comercial', models.TextField(blank=True, max_length=500)),
                ('unidade_medida', models.CharField(blank=True, choices=[('UNIDADE', 'UNIDADE'), ('METRO', 'METRO'), ('METRO_QUADRADO', 'METRO_QUADRADO'), ('QUILOMETRO', 'QUILOMETRO'), ('HORA', 'HORA'), ('DIA', 'DIA'), ('SERVICO_COMPLETO', 'SERVICO_COMPLETO')], max_length=30, null=True)),
                ('quantidade', models.DecimalField(blank=True, decimal_places=2, max_digits=7, null=True)),
                ('preco_unitario', models.DecimalField(blank=True, decimal_places=2, max_digits=9, null=True)),
                ('parecer_tecnico', models.TextField(blank=True, max_length=2000)),
                ('descricao_valor_zero', models.TextField(blank=True, max_length=500)),
                ('servico', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='itens_orcamento', to='servicos.servico')),
                ('orcamento', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='itens', to='orcamentos.orcamento')),
            ],
            options={
                'ordering': ['id'],
                'constraints': [models.UniqueConstraint(fields=('orcamento', 'servico'), name='orcamento_servico_unico')],
            },
        ),
    ]
