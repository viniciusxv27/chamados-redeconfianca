"""Regras do Confiar (/impulso/metas/) que valem para pessoas específicas, pelo id.

Um lugar só: para incluir ou tirar alguém, mexa nestes conjuntos. Sem imports
de propósito — models.py, views.py e a API do app leem daqui sem ciclo.
"""

# Atividade criada por estas pessoas fica com o prazo travado: ninguém muda a
# data depois de criada, nem quem criou, nem o gestor, nem o SUPERADMIN. Vale na
# tela de edição, na API do app e no assistente (todos passam por meta_editar) e,
# por garantia, no Meta.save — que devolve a data gravada se algo tentar trocar.
CRIADORES_COM_PRAZO_TRAVADO = frozenset({41})

# Quando estas pessoas criam uma atividade para um colaborador, o gestor
# responsável é o gestor do Impulso do setor do colaborador
# (impulso.utils.gestor_responsavel), não quem escolheram no formulário.
CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR = frozenset({41})


def prazo_travado_para(criador_id):
    return criador_id in CRIADORES_COM_PRAZO_TRAVADO


def vincula_ao_gestor_do_colaborador(criador_id):
    return criador_id in CRIADORES_VINCULAM_AO_GESTOR_DO_COLABORADOR
