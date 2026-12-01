"""Vini Renova no app — Visão Renova do SAP (/sap/renova/ do portal): ordem ZVNB × chamado pelo CPF.

Só lê o ESPELHO no Postgres (auditoria_sap.models.VendaRenova, gravado pela leitura do SAP no
servidor): nada aqui toca o MySQL do SAP nem o WhatsApp.

- Acesso: ``so_auditoria`` da web (auditoria_sap/views.py:50 → permissions.pode_ver: SUPERADMIN
  e quem foi liberado em ``sap``/``sap.gestor``).
- Lista: o mesmo recorte e os mesmos filtros de ``auditoria_sap.views.renova`` (views.py:688-740):
  ``_renovas_visiveis``, situação (sem chamado / em andamento / concluídos / não precisam / todas),
  mês da fatura, loja e busca (cliente, aparelho, loja; números em ordem, NF, CPF, IMEI, venda do
  Vivo Go e nº do chamado). Concluídos vêm do mais recente para o mais antigo.
- Marcar (ligar a um chamado, "não precisa", voltar a cobrar/desligar): a PRÓPRIA view da web
  ``renova_marcar`` (views.py:785).
- A cobrança das 15h (ligar/desligar, janela, reler o SAP, cobrar agora no WhatsApp) é da gestão
  e fica no portal (abre dentro do app em /sap/renova/).
"""
from django.db.models import F, Q
from django.db.models.functions import Coalesce, TruncMonth
from django.urls import path
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from .. import dados
from .renova import AUTH, PERM, num, paginar, postar_na_web, resposta_das_mensagens, ve_visao_sap

POR_PAGINA = 50          # auditoria_sap/views.py POR_PAGINA


def _exige_sap(user):
    if not ve_visao_sap(user):
        raise PermissionDenied('A Visão Renova é liberada pelo SUPERADMIN (Visão SAP → Acessos e gestores).')


def _venda(v, concluidos):
    chamado = None
    if v.chamado_id:
        c = v.chamado
        quando = c.closed_at or c.resolved_at
        chamado = {'id': c.pk, 'status': c.status, 'status_nome': c.get_status_display(),
                   'concluido': c.status in concluidos, 'concluido_em': dados.iso(quando),
                   'atendente': c.assigned_to.first_name if c.assigned_to_id and c.assigned_to else None,
                   'como': v.get_chamado_como_display() if v.chamado_como else None,
                   'manual': v.chamado_como == v.COMO_MANUAL}
    return {
        'id': v.pk,
        'ordem': v.ordem,
        'nota': v.num_fat or None,
        'data_fatura': v.data_fatura.isoformat() if v.data_fatura else None,
        'loja': v.setor.name if v.setor_id and v.setor else (v.loja or None),
        'sem_loja': not v.setor_id and not v.loja,
        'escritorio': v.escritorio or None,
        'cliente': (v.cliente_nome or '').title() or None,
        'cpf': v.cpf_mascarado or None,               # a tela mostra o CPF mascarado
        'vendas_vivogo': list(v.vendas_vivogo or []),
        'aparelho': v.material or None,
        'imei': v.imei or None,
        'valor_faturado': num(v.valor_faturado),
        'desconto': num(v.desconto),
        'chamado': chamado,
        'dispensada': v.dispensada,
        'dispensada_por': v.dispensada_por.first_name if v.dispensada_por_id and v.dispensada_por else None,
        'dispensada_em': dados.iso(v.dispensada_em),
        'observacao': v.observacao or None,
        'cobrancas': v.cobrancas,
        'ultima_cobranca_em': dados.iso(v.ultima_cobranca_em),
        'pendente': v.pendente,
    }


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def lista(request):
    """?situacao=sem_chamado|com_chamado|concluidas|dispensadas|todas &mes=AAAA-MM &loja=<id>|sem &q= &pagina="""
    from auditoria_sap import views as sap
    from auditoria_sap.permissions import e_gestor, lojas_visiveis
    from users.models import Sector

    user = request.user
    _exige_sap(user)
    p = request.query_params
    base = sap._renovas_visiveis(user)
    situacao = p.get('situacao') or 'sem_chamado'
    if situacao not in dict(sap.SITUACOES_RENOVA):
        situacao = 'sem_chamado'
    mes = (p.get('mes') or '').strip()
    loja = (p.get('loja') or '').strip()
    busca = (p.get('q') or '').strip()

    qs = base.filter(ativa=True)
    if sap._mes_valido(mes):
        ano, m = (int(x) for x in mes.split('-'))
        qs = qs.filter(data_fatura__year=ano, data_fatura__month=m)
    if loja:
        qs = qs.filter(setor_id=loja) if loja.isdigit() else qs.filter(setor__isnull=True)
    if busca:
        digitos_busca = ''.join(c for c in busca if c.isdigit())
        filtro = Q(cliente_nome__icontains=busca) | Q(material__icontains=busca) | Q(loja__icontains=busca)
        if digitos_busca:
            filtro |= (Q(ordem__icontains=digitos_busca) | Q(num_fat__icontains=digitos_busca)
                       | Q(cpf__icontains=digitos_busca) | Q(imei__icontains=digitos_busca)
                       | Q(vendas_vivogo__icontains=digitos_busca) | Q(chamado_id=int(digitos_busca[:9])))
        qs = qs.filter(filtro)
    concluido = Q(chamado__status__in=sap.STATUS_CHAMADO_CONCLUIDO)
    em_andamento = Q(chamado__isnull=False) & ~concluido
    ordem = ('-data_fatura', '-ordem')
    contagem = None
    if (p.get('pagina') or '1') == '1':
        contagem = {
            'sem_chamado': qs.filter(chamado__isnull=True, dispensada=False).count(),
            'com_chamado': qs.filter(em_andamento).count(),
            'concluidas': qs.filter(concluido).count(),
            'dispensadas': qs.filter(chamado__isnull=True, dispensada=True).count(),
            'todas': qs.count(),
        }
    if situacao == 'sem_chamado':
        qs = qs.filter(chamado__isnull=True, dispensada=False)
    elif situacao == 'com_chamado':
        qs = qs.filter(em_andamento)
    elif situacao == 'concluidas':
        qs = qs.filter(concluido).annotate(concluido_em=Coalesce('chamado__closed_at', 'chamado__resolved_at'))
        ordem = (F('concluido_em').desc(nulls_last=True), '-data_fatura', '-ordem')
    elif situacao == 'dispensadas':
        qs = qs.filter(chamado__isnull=True, dispensada=True)

    itens, meta = paginar(request, qs.select_related('setor', 'chamado', 'chamado__assigned_to', 'dispensada_por')
                          .order_by(*ordem), POR_PAGINA)
    saida = {'resultados': [_venda(v, sap.STATUS_CHAMADO_CONCLUIDO) for v in itens], **meta}
    if contagem is not None:
        meses = sorted({d.strftime('%Y-%m') for d in base.exclude(data_fatura__isnull=True)
                        .annotate(m=TruncMonth('data_fatura')).values_list('m', flat=True) if d}, reverse=True)
        lojas_ids = base.exclude(setor__isnull=True).values_list('setor_id', flat=True).distinct()
        lojas = Sector.objects.filter(
            Q(id__in=lojas_ids)
            | Q(id__in=[x.id for x in sap._setores_das_lojas(sap._lojas_de_sp_visiveis(user))])).order_by('name')
        ultima = sap.ultima_sincronizacao()
        saida.update({
            'situacao': situacao,
            'situacoes': [{'valor': c, 'rotulo': r, 'n': contagem[c]} for c, r in sap.SITUACOES_RENOVA],
            'meses': [{'valor': c, 'rotulo': sap.rotulo_mes(c)} for c in meses],
            'lojas': [{'id': s.pk, 'nome': s.name} for s in lojas],
            'tem_sem_loja': base.filter(setor__isnull=True).exists() and lojas_visiveis(user) is None,
            'tem_espelho': base.exists(),
            'atualizado_em': dados.iso(ultima.quando) if ultima else None,
            'e_gestor': bool(e_gestor(user)),
            'caminho_web': '/sap/renova/',
        })
    return Response(saida)


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def marcar(request, venda_id):
    """{acao: ligar|dispensar|reabrir, chamado?, observacao?} pela view da web ``renova_marcar``:
    ligar pede o nº do chamado; "não precisa" pede o motivo; reabrir volta para "sem chamado"."""
    from auditoria_sap import views as sap

    _exige_sap(request.user)
    corpo = request.data if hasattr(request.data, 'get') else {}
    campos = {k: str(corpo.get(k) or '') for k in ('acao', 'chamado', 'observacao')}
    if campos['acao'] not in ('ligar', 'dispensar', 'reabrir'):
        return Response({'erro': 'Escolha ligar, não precisa ou voltar a cobrar.'}, status=400)
    _r, mensagens = postar_na_web(request, sap.renova_marcar, campos, venda_id)
    v = (sap._renovas_visiveis(request.user).select_related('setor', 'chamado', 'chamado__assigned_to', 'dispensada_por')
         .filter(pk=venda_id).first())
    return resposta_das_mensagens(mensagens, {'venda': _venda(v, sap.STATUS_CHAMADO_CONCLUIDO) if v else None},
                                  'Pronto.')


urlpatterns = [
    path('', lista, name='m_renova_sap'),
    path('<int:venda_id>/marcar/', marcar, name='m_renova_sap_marcar'),
]
