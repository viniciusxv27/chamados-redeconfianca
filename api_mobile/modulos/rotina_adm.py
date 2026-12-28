"""Módulo Rotina ADM no app (/rotina-adm/ do portal, app Django ``rotina_adm``).

Entrada: a mesma da web — ``rotina_adm.permissoes.papel(user) is not None`` (SUPERADMIN sempre; fora
dele, ``AcessoRotinaAdm`` pela pessoa ou por um grupo de comunicação, Visualizador ou Gestor). É a conta
do item do menu (rotina_adm/context_processors.py) e do ``exige_acesso()`` de todas as views
(rotina_adm/permissoes.py:45). Gestor/SUPERADMIN escolhem a loja (?loja=) e a pessoa (?pessoa=), como na
web (rotina_adm/views.py:27 ``_loja_escolhida``).

O que vem para o celular (tudo nativo):

- central da loja (rotina_adm/views.py:51 ``painel``): chamados abertos da loja, pendências fiscais
  ("Sem NF" da Visão SAP), Renova (avaliações e ZVNB do SAP), check-list do dia, contagem LVUT por
  categoria, Centro de Recuperação LVUT e o link do grupo dos ADMs;
- check-list do dia: marcar/desmarcar pela própria view web (``checklist_marcar``);
- montar o check-list (Gestor): a própria view web ``checklist_editar`` (adicionar, salvar, remover,
  subir, descer, copiar de outra loja);
- agenda semanal (Rotina Gerencial) — servicos.agenda_da_semana;
- acessos (SUPERADMIN): a própria view web ``acessos``;
- contagem LVUT por bipagem e Centro de Recuperação: rotina_adm_lvut.py;
- Missão Guardião (visão, missões, Proteção LVUT, agenda de missões, Guardiões em Destaque):
  rotina_adm_guardiao.py.

Gravação: nada de regra reescrita — as ações chamam as views web (``chamar_portal``) e devolvem as
mensagens que a web mostraria. Nenhuma delas manda WhatsApp/e-mail/push; a leitura do SAP (MySQL) é só
no começar da contagem LVUT (lvut.ler_lvut).
"""
from datetime import timedelta

from django.urls import path, reverse
from django.utils import timezone
from rest_framework.response import Response

from .. import dados
from . import rotina_adm_comum as c
from .rotina_adm_guardiao import urlpatterns as _guardiao
from .rotina_adm_lvut import urlpatterns as _lvut


def pode_entrar(user):
    """Gate do menu e de todas as views web (rotina_adm/context_processors.py, permissoes.exige_acesso)."""
    from rotina_adm.permissoes import papel
    return papel(user) is not None


MODULO = {'rotulo': 'Rotina ADM', 'descricao': 'Central da loja, contagem LVUT e Missão Guardião',
          'icone': 'shield-checkmark-outline', 'cor': '#7C3AED', 'pode_entrar': pode_entrar}

PAPEIS_NOME = {'SUPERADMIN': 'SUPERADMIN', 'GESTOR': 'Gestor', 'VISUALIZADOR': 'Visualizador'}


def _tem_sap(user):
    """``user|tem_acesso:'sap'`` do painel.html (links para a Visão SAP / Visão Renova)."""
    try:
        from users.module_access import tem_acesso
        return bool(tem_acesso(user, 'sap'))
    except Exception:  # noqa: BLE001
        return False


def _cabecalho(request):
    """Papel, loja escolhida e as lojas (todas para o Gestor; as da pessoa, se são mais de uma), como o topo de todas as telas da web."""
    from rotina_adm import servicos, views as v
    from rotina_adm.models import ConfiguracaoRotinaAdm
    from rotina_adm.permissoes import e_superadmin, papel, pode_gerir, tem_varias_lojas
    from rotina_adm.lvut import aberta_de
    user = request.user
    gestor = pode_gerir(user)
    escolhida = v._loja_escolhida(c.dj(request))
    minha = aberta_de(user)
    return escolhida, {
        'papel': papel(user), 'papel_nome': PAPEIS_NOME.get(papel(user), ''), 'gestor': gestor,
        'superadmin': e_superadmin(user), 'loja': c.loja(escolhida),
        'lojas': [c.loja(l) for l in (servicos.lojas() if gestor
                                      else servicos.lojas_da_pessoa(user) if tem_varias_lojas(user) else [])],
        'pode_marcar': v._pode_marcar(user, escolhida),
        'link_grupo_adm': ConfiguracaoRotinaAdm.get().link_grupo_whatsapp or '',
        # Contagem por bipagem que a pessoa começou e não finalizou: na web o popup prende o portal nela
        # (rotina_adm/popup_checkers.py); no app a central leva direto para ela.
        'minha_contagem': ({'id': minha.id, 'categoria': minha.get_categoria_display(), 'loja': minha.loja.name}
                           if minha else None),
    }


@c.api()
def inicio(request):
    """A central da loja (rotina_adm/views.py:51 ``painel``, sem a agenda: ver ``agenda``)."""
    from rotina_adm import servicos, views as v
    escolhida, saida = _cabecalho(request)
    hoje = timezone.localdate()
    saida['hoje'] = dados.iso(hoje)
    saida['hoje_extenso'] = f'{v.DIAS[hoje.weekday()]}, {hoje.day} de {v.MESES[hoje.month - 1]} de {hoje.year}'
    if escolhida is None:
        return Response(saida)
    tem_sap = _tem_sap(request.user)
    chamados = servicos.chamados_abertos(escolhida)
    fiscal = servicos.pendencias_fiscais(escolhida)
    renova = servicos.renova_da_loja(escolhida)
    sap_renova = servicos.sap_renova_da_loja(escolhida)
    checklist = servicos.itens_do_dia(escolhida, hoje)
    estoque = servicos.contagem_estoque(escolhida, hoje)
    bloco = v._lvut_do_painel(escolhida, estoque)
    feitos = sum(1 for l in checklist if l['marcacao'])
    sap_lista = reverse('auditoria_sap:lista')
    sap_renova_url = reverse('auditoria_sap:renova')
    saida.update({
        'chamados_total': chamados.count(),
        'chamados': [dados.chamado_resumo(request, t) for t in chamados[:30]],
        'fiscal': {'disponivel': fiscal['disponivel'], 'total': fiscal['total'], 'mes': fiscal['mes'],
                   'tem_pdv': bool(fiscal['pdvs']),
                   'url_web': (f"{sap_lista}?grupo=sem_nf&mes=todos&loja={fiscal['pdv']}"
                               if fiscal['pdv'] and tem_sap else None)},
        'renova': {
            'disponivel': renova['disponivel'],
            **{k: renova.get(k, 0) for k in ('no_mes', 'a_aprovar', 'aguardando', 'nao_chegaram')},
            'recentes': [{'id': r['obj'].pk, 'codigo': r['obj'].codigo, 'aparelho': str(r['obj'].aparelho or ''),
                          'data': dados.iso(r['obj'].criado_em), 'vendedor': getattr(r['obj'], 'vendedor_nome', '') or '',
                          'situacao': r['situacao'], 'tom': r['tom'],
                          'url_web': reverse('renova:detalhe', args=[r['obj'].pk])} for r in renova['recentes']],
            'url_web': f"{reverse('renova:inicio')}?loja={escolhida.id}",
        },
        'sap_renova': {
            'disponivel': sap_renova['disponivel'],
            **{k: sap_renova.get(k, 0) for k in ('sem_chamado', 'sem_chamado_mes', 'mes_total', 'mes_com_chamado')},
            'recentes': [{'ordem': x.ordem, 'cliente': getattr(x, 'cliente_nome', '') or '',
                          'data': dados.iso(x.data_fatura), 'material': getattr(x, 'material', '') or '',
                          'valor': (float(x.valor_faturado) if getattr(x, 'valor_faturado', None) is not None else None),
                          'url_web': f'{sap_renova_url}?loja={escolhida.id}&q={x.ordem}' if tem_sap else None}
                         for x in sap_renova['recentes']],
            'url_web': f'{sap_renova_url}?loja={escolhida.id}' if tem_sap else None,
        },
        'checklist': [c.linha_checklist(l) for l in checklist],
        'checklist_feitos': feitos,
        'checklist_pct': round(feitos * 100 / len(checklist)) if checklist else 0,
        'estoque': c.categorias_estoque(estoque),
        'recuperacao': c.recuperacao(bloco),
    })
    return Response(saida)


@c.api()
def agenda(request):
    """Agenda semanal da Rotina Gerencial de quem vê; Gestor/SUPERADMIN olham a de outra pessoa
    (rotina_adm/views.py:85-103)."""
    from rotina_adm import servicos, views as v
    from rotina_adm.permissoes import pode_gerir
    from users.models import User
    gestor = pode_gerir(request.user)
    pessoa = request.user
    pedido = request.query_params.get('pessoa') or ''
    if gestor and pedido.isdigit():
        pessoa = User.objects.filter(pk=int(pedido), is_active=True).first() or request.user
    segunda = v._segunda(c.dj(request))
    hoje = timezone.localdate()
    saida = {
        'pessoa': {'id': pessoa.id, 'nome': c.nome(pessoa)}, 'propria': pessoa.id == request.user.id,
        'gestor': gestor, 'segunda': dados.iso(segunda),
        'semana_anterior': dados.iso(segunda - timedelta(days=7)), 'semana_seguinte': dados.iso(segunda + timedelta(days=7)),
        'semana_atual': segunda == hoje - timedelta(days=hoje.weekday()),
        'agenda': c.agenda(servicos.agenda_da_semana(pessoa, segunda)),
        'url_rotina': reverse('rotina:minha'),
    }
    if gestor:
        saida['pessoas'] = [{'id': u.id, 'nome': c.nome(u), 'detalhe': u.sector.name if u.sector_id else ''}
                            for u in User.objects.filter(rotina_gerencial__ativa=True, is_active=True)
                            .select_related('sector').order_by('first_name', 'last_name')]
    return Response(saida)


# ── Check-list ───────────────────────────────────────────────────────────────
@c.api(['POST'])
def checklist_marcar(request, item_id):
    """Marca/desmarca um item do check-list de hoje: a própria view web (rotina_adm/views.py:156)."""
    from rotina_adm import views as v
    feito = bool(request.data.get('feito'))
    resposta, _textos = c.chamar_portal(request, v.checklist_marcar, item_id, corpo_json={'feito': feito})
    j = c.json_da_resposta(resposta)
    if resposta.status_code != 200 or not j.get('ok'):
        return c.erro(j.get('erro') or 'Não deu para salvar.', resposta.status_code if resposta.status_code >= 400 else 400)
    return Response(j)


def _checklist_editar_dados(request, escolhida):
    """O que a tela "Montar check-list" mostra (rotina_adm/views.py:225-231)."""
    from django.db.models import Count

    from rotina_adm import servicos
    from rotina_adm.models import ItemChecklist
    contagem = dict(ItemChecklist.objects.filter(ativo=True).values_list('loja').annotate(n=Count('id')))
    return {
        'loja': c.loja(escolhida),
        'lojas': [{'id': l.id, 'nome': l.name, 'itens': contagem.get(l.id, 0)} for l in servicos.lojas()],
        'itens': [{'id': i.id, 'titulo': i.titulo, 'horario': c.hora(i.horario), 'ordem': i.ordem}
                  for i in ItemChecklist.objects.filter(loja=escolhida, ativo=True)],
    }


@c.api(['GET', 'POST'])
def checklist_editar(request):
    """Gestor/SUPERADMIN montam o check-list da loja ou copiam o de outra (rotina_adm/views.py:176)."""
    from rotina_adm import views as v
    from rotina_adm.permissoes import pode_gerir
    if not pode_gerir(request.user):
        return c.erro('A Rotina ADM não está liberada para você.', 403)
    if request.method == 'GET':
        escolhida = v._loja_escolhida(c.dj(request))
        if escolhida is None:
            return c.erro('Nenhuma loja cadastrada.', 404)
        return Response(_checklist_editar_dados(request, escolhida))
    campos = {k: request.data.get(k) for k in ('acao', 'loja', 'item', 'titulo', 'horario', 'origem')}
    if request.data.get('substituir') in (True, 'on', 'true', '1', 1):
        campos['substituir'] = 'on'
    _resposta, textos = c.chamar_portal(request, v.checklist_editar, post=campos)
    problema, mensagem = c.separar(textos)
    # A loja que a view usou: a do formulário (Gestor), senão a regra de _loja_escolhida.
    from rotina_adm import servicos
    loja_id = str(campos.get('loja') or '')
    escolhida = (servicos.lojas().filter(pk=int(loja_id)).first() if loja_id.isdigit() else None) \
        or v._loja_escolhida(c.dj(request))
    corpo = _checklist_editar_dados(request, escolhida) if escolhida is not None else {}
    if problema:
        return c.erro(problema, **corpo)
    return Response({'mensagem': mensagem or 'Feito.', **corpo})


# ── Acessos (SUPERADMIN) ─────────────────────────────────────────────────────
def _acessos_dados():
    """O que a tela de acessos mostra (rotina_adm/views.py:281-293)."""
    from communications.models import CommunicationGroup
    from rotina_adm.models import AcessoRotinaAdm, ConfiguracaoRotinaAdm
    from users.models import User
    lista = list(AcessoRotinaAdm.objects.select_related('user', 'user__sector', 'grupo').order_by('-papel', 'id'))
    saida = []
    for a in lista:
        item = {'id': a.id, 'papel': a.papel, 'papel_nome': a.get_papel_display()}
        if a.grupo_id:
            item.update({'tipo': 'grupo', 'nome': a.grupo.name,
                         'detalhe': f'{a.grupo.members.filter(is_active=True).count()} pessoa(s) no grupo'})
        else:
            item.update({'tipo': 'pessoa', 'nome': c.nome(a.user),
                         'detalhe': a.user.sector.name if a.user and a.user.sector_id else ''})
        saida.append(item)
    usados_u = {a.user_id for a in lista if a.user_id}
    usados_g = {a.grupo_id for a in lista if a.grupo_id}
    return {
        'acessos': saida, 'papeis': [{'valor': v, 'nome': n} for v, n in AcessoRotinaAdm.PAPEIS],
        'link_grupo_adm': ConfiguracaoRotinaAdm.get().link_grupo_whatsapp or '',
        'usuarios': [{'id': u.id, 'nome': c.nome(u), 'detalhe': u.sector.name if u.sector_id else ''}
                     for u in User.objects.filter(is_active=True).exclude(pk__in=usados_u).select_related('sector')
                     .order_by('first_name', 'last_name')],
        'grupos': [{'id': g.id, 'nome': g.name} for g in CommunicationGroup.objects.exclude(pk__in=usados_g).order_by('name')],
    }


@c.api(['GET', 'POST'])
def acessos(request):
    """SUPERADMIN libera grupos ou pessoas como Visualizador ou Gestor e cola o link do grupo dos ADMs
    (rotina_adm/views.py:235, a própria view)."""
    from rotina_adm import views as v
    from rotina_adm.permissoes import e_superadmin
    if not e_superadmin(request.user):
        return c.erro('Só o SUPERADMIN libera a Rotina ADM.', 403)
    if request.method == 'GET':
        return Response(_acessos_dados())
    campos = {k: request.data.get(k) for k in ('acao', 'papel', 'alvo', 'acesso', 'link_grupo_whatsapp')}
    _resposta, textos = c.chamar_portal(request, v.acessos, post=campos)
    problema, mensagem = c.separar(textos)
    if problema:
        return c.erro(problema, **_acessos_dados())
    return Response({'mensagem': mensagem or 'Feito.', **_acessos_dados()})


urlpatterns = [
    path('inicio/', inicio),
    path('agenda/', agenda),
    path('checklist/<int:item_id>/marcar/', checklist_marcar),
    path('checklist/editar/', checklist_editar),
    path('acessos/', acessos),
    *_lvut,
    *_guardiao,
]
