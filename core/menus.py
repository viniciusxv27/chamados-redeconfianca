"""Context processors do menu guardados 60 s por pessoa (core.desempenho.menu_por_usuario).

Só os que dependem apenas de quem está logado. O original continua no app; o
settings aponta para cá. Para tirar um do cache, volte a linha dele no settings.
"""
from core.desempenho import menu_por_usuario

assets__inventory_context = menu_por_usuario('assets.context_processors.inventory_context')
contestacao__contestacao_menu_context = menu_por_usuario('contestacao.context_processors.contestacao_menu_context')
feedback__survey_menu = menu_por_usuario('feedback.context_processors.survey_menu')
impulso__impulso_menu = menu_por_usuario('impulso.context_processors.impulso_menu')
cartoes__cartoes_menu = menu_por_usuario('cartoes.context_processors.cartoes_menu')
financeiro__financeiro_menu = menu_por_usuario('financeiro.context_processors.financeiro_menu')
acess__acess_menu = menu_por_usuario('acess.context_processors.acess_menu')
orcamentos__orcamentos_menu = menu_por_usuario('orcamentos.context_processors.orcamentos_menu')
solicitacoes_dp__solicitacoes_dp_menu = menu_por_usuario('solicitacoes_dp.context_processors.solicitacoes_dp_menu')
vendas__vendas_menu = menu_por_usuario('vendas.context_processors.vendas_menu')
fibras__fibras_menu = menu_por_usuario('fibras.context_processors.fibras_menu')
contagem_caixa__caixa_menu = menu_por_usuario('contagem_caixa.context_processors.caixa_menu')
cursos__cursos_menu = menu_por_usuario('cursos.context_processors.cursos_menu')
curriculos__banco_de_talentos = menu_por_usuario('curriculos.context_processors.banco_de_talentos')
rotina_adm__rotina_adm_menu = menu_por_usuario('rotina_adm.context_processors.rotina_adm_menu')
contas_pagar__contas_pagar_menu = menu_por_usuario('contas_pagar.context_processors.contas_pagar_menu')
auditoria_d1__auditoria_d1_menu = menu_por_usuario('auditoria_d1.context_processors.auditoria_d1_menu')
cameras__cameras_menu = menu_por_usuario('cameras.context_processors.cameras_menu')
quadro_hc__quadro_hc_menu = menu_por_usuario('quadro_hc.context_processors.quadro_hc_menu')
carreira__carreira_menu = menu_por_usuario('carreira.context_processors.carreira_menu')
uniformes__uniformes_menu = menu_por_usuario('uniformes.context_processors.uniformes_menu')
evidencias__evidencias_menu = menu_por_usuario('evidencias.context_processors.evidencias_menu')
advertencias__advertencias_menu = menu_por_usuario('advertencias.context_processors.advertencias_menu')
orcamentos_compras__compras_menu = menu_por_usuario('orcamentos_compras.context_processors.compras_menu')
rescisoes__rescisoes_menu = menu_por_usuario('rescisoes.context_processors.rescisoes_menu')
gestao_metas__gestao_metas_menu = menu_por_usuario('gestao_metas.context_processors.gestao_metas_menu')
users__comissionamento_menu = menu_por_usuario('users.context_processors_commission.comissionamento_menu')

# 09/12/2026: os que ainda iam ao banco em toda página (medido no cache por página).
notifications__user_support_sectors = menu_por_usuario('notifications.context_processors.user_support_sectors')
tangerino__tangerino_gate = menu_por_usuario('tangerino.context_processors.tangerino_gate', areas=('acessos', 'ponto'))
rotina__rotina_menu = menu_por_usuario('rotina.context_processors.rotina_menu')
acompanhamento_fibras__acompanhamento_fibras_menu = menu_por_usuario(
    'acompanhamento_fibras.context_processors.acompanhamento_fibras_menu')
# 21/12/2026: novidades do Conteúdos Vivo / Trade Marketing não lidas (menu fixo, abaixo do Power BI).
assistente__novidades_menu = menu_por_usuario('assistente.context_processors.novidades_menu')
