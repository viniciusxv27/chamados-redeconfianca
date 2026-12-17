"""Módulo Financeiro no app (/api/mobile/v1/m/financeiro/): o /financeiro/ do portal no celular.

- Entrada: ``financeiro.permissoes.pode_entrar`` — SUPERADMIN, quem tem ``AcessoFinanceiro`` (área.ação e lojas),
  quem só tem o Fechamento de caixa (``AcessoFechamento``) ou o PIS/Cofins. Cada endpoint confere a ação com
  ``pode(user, 'área.ação')``, como o ``exige`` das views da web.
- Menu: o MESMO menu lateral da web (``financeiro/views.py:_MENU`` + ``_menu_grupos``): só aparece o que a pessoa
  pode abrir. Cada item diz se abre nativo no app ou a página do portal dentro do app.
- Painel: as contas de ``financeiro/views.py:painel`` (vencidos, hoje, 7 dias, saldos, pendências, últimos
  registros), com o mesmo recorte por loja.
- Gravar sempre pela view da web (ver financeiro_apoio.py): mesmos serviços e o mesmo LogFinanceiro.

Partes: ``financeiro_titulos.py`` (títulos, baixas, caixa), ``financeiro_bancos.py`` (bancos, plano, auditoria,
fechamento), ``financeiro_notas.py`` (NF-e) e ``financeiro_receber.py`` (Vendas: Agora Cred e Renova).
"""
from datetime import timedelta

from django.db.models import Count, Sum
from django.urls import path
from django.utils import timezone
from rest_framework.response import Response

from financeiro import views as web
from financeiro.models import ContaBancaria, ExtratoLinha, LogFinanceiro, RecebivelCartao
from financeiro.permissoes import AREAS, chaves_de, e_superadmin, filtrar_por_loja, pode, pode_piscofins
from financeiro.permissoes import pode_entrar as regra_de_entrada

from .financeiro_apoio import ZERO, api, dia, log, loja, num
from .financeiro_bancos import urlpatterns as rotas_bancos
from .financeiro_notas import urlpatterns as rotas_notas
from .financeiro_receber import urlpatterns as rotas_receber
from .financeiro_titulos import titulo_resumo
from .financeiro_titulos import urlpatterns as rotas_titulos


def pode_entrar(user):
    return regra_de_entrada(user)


MODULO = {'rotulo': 'Financeiro', 'descricao': 'Contas, baixas, bancos e notas fiscais',
          'icone': 'cash-outline', 'cor': '#0EA5E9', 'pode_entrar': pode_entrar}

# Aba do menu da web → (ícone Ionicons, tela nativa do app ou None = página do portal dentro do app).
DESTINOS = {
    'painel': ('pie-chart-outline', '/modulo/financeiro'),
    'pagar': ('arrow-up-circle-outline', '/modulo/financeiro/titulos?tipo=PAGAR'),
    'pagas': ('checkmark-done-outline', '/modulo/financeiro/baixas?tipo=PAGAR'),
    'recorrentes': ('repeat-outline', None),
    'receber': ('arrow-down-circle-outline', '/modulo/financeiro/titulos?tipo=RECEBER'),
    'recebidas': ('checkmark-done-circle-outline', '/modulo/financeiro/baixas?tipo=RECEBER'),
    'baixas': ('list-outline', '/modulo/financeiro/titulos?lote=1'),
    'caixa': ('storefront-outline', '/modulo/financeiro/caixa'),
    'fechamento': ('calculator-outline', '/modulo/financeiro/fechamento'),
    'bancos': ('business-outline', '/modulo/financeiro/bancos'),
    'conciliacao': ('git-compare-outline', None),
    'cartoes': ('card-outline', None),
    'notas': ('document-text-outline', '/modulo/financeiro/notas'),
    'piscofins': ('receipt-outline', None),
    'plano': ('git-network-outline', '/modulo/financeiro/plano'),
    'auditoria': ('finger-print-outline', '/modulo/financeiro/auditoria'),
    'acessos': ('shield-checkmark-outline', None),
}


def _menu(user):
    areas = {a[0] for a in AREAS if a[0] != 'baixas' and pode(user, a[0])}
    from financeiro.fechamento import pode_ver as pode_ver_fechamento
    grupos, _atual = web._menu_grupos(user, 'painel', areas, pode(user, 'baixas'), pode_ver_fechamento(user),
                                      pode_piscofins(user))
    saida = []
    for titulo, itens in grupos:
        lista = []
        for item in itens:
            icone, rota = DESTINOS.get(item['aba'], ('ellipse-outline', None))
            lista.append({'chave': item['aba'], 'rotulo': item['rotulo'], 'icone': icone, 'rota': rota,
                          'caminho_web': item['url']})
        saida.append({'titulo': titulo, 'itens': lista})
    # Atalhos da web que moram dentro de outras telas (botões do topo / configuração).
    extras = []
    if pode(user, 'pagar.editar'):
        extras.append({'chave': 'importar', 'rotulo': 'Importar contas a pagar (CSV)', 'icone': 'cloud-upload-outline',
                       'rota': None, 'caminho_web': '/financeiro/pagar/importar/'})
    if pode(user, 'notas.emitir'):
        extras.append({'chave': 'nota_nova', 'rotulo': 'Nova NF-e (rascunho)', 'icone': 'add-circle-outline',
                       'rota': None, 'caminho_web': '/financeiro/notas/nova/'})
    if pode(user, 'bancos.editar'):
        extras.append({'chave': 'conta_nova', 'rotulo': 'Cadastrar ou editar conta bancária', 'icone': 'create-outline',
                       'rota': None, 'caminho_web': '/financeiro/bancos/'})
    if e_superadmin(user):
        extras.append({'chave': 'notas_configuracao', 'rotulo': 'Configuração da NF-e (certificado, emitentes)',
                       'icone': 'settings-outline', 'rota': None, 'caminho_web': '/financeiro/notas/configuracao/'})
        extras.append({'chave': 'fechamento_acessos', 'rotulo': 'Fechamento: prazo e acessos', 'icone': 'key-outline',
                       'rota': None, 'caminho_web': '/financeiro/fechamento/acessos/'})
    if extras:
        saida.append({'titulo': 'Mais no portal', 'itens': extras})
    return saida


@api()
def painel(request):
    user = request.user
    hoje = timezone.localdate()
    semana = hoje + timedelta(days=7)
    so_extra = not e_superadmin(user) and not chaves_de(user)
    saida = {'menu': _menu(user), 'hoje': dia(hoje), 'e_superadmin': e_superadmin(user),
             # Quem só tem o Fechamento ou o PIS/Cofins: a web pula o painel (views.py:194).
             'somente': None}
    if so_extra:
        from financeiro.fechamento import pode_ver
        saida['somente'] = 'fechamento' if pode_ver(user) else 'piscofins'
        return Response(saida)
    titulos = web._titulos_visiveis(user).filter(status__in=('ABERTO', 'PARCIAL'))

    def resumo(tipo):
        qs = titulos.filter(tipo=tipo)

        def soma(q):
            agg = q.aggregate(v=Sum('valor'), b=Sum('valor_baixado'), n=Count('id'))
            return {'valor': num((agg['v'] or ZERO) - (agg['b'] or ZERO)), 'n': agg['n'] or 0}
        return {'vencidos': soma(qs.filter(vencimento__lt=hoje)), 'hoje': soma(qs.filter(vencimento=hoje)),
                'semana': soma(qs.filter(vencimento__gt=hoje, vencimento__lte=semana)), 'total': soma(qs)}

    saida.update({
        'pagar': resumo('PAGAR') if pode(user, 'pagar') else None,
        'receber': resumo('RECEBER') if pode(user, 'receber') else None,
        'proximos': [titulo_resumo(t) for t in titulos.filter(vencimento__lte=semana)
                     .select_related('loja', 'plano').prefetch_related('rateios__loja').order_by('vencimento')[:12]],
        'contas': None, 'saldo_total': None, 'extrato_pendente': None, 'cartoes_pendentes': None, 'ultimos': None,
    })
    if pode(user, 'bancos'):
        contas = list(filtrar_por_loja(ContaBancaria.objects.filter(ativa=True), user).select_related('loja'))
        saldos = [(c, c.saldo()) for c in contas]
        saida['contas'] = [{'id': c.pk, 'nome': c.nome, 'loja': loja(c.loja), 'saldo': num(s)} for c, s in saldos]
        saida['saldo_total'] = num(sum((s for _c, s in saldos), ZERO))
    if pode(user, 'conciliacao'):
        saida['extrato_pendente'] = filtrar_por_loja(
            ExtratoLinha.objects.filter(movimento__isnull=True, ignorada=False), user, 'conta__loja').count()
    if pode(user, 'cartoes'):
        saida['cartoes_pendentes'] = filtrar_por_loja(RecebivelCartao.objects.all(), user).filter(
            status__in=('PENDENTE', 'DIVERGENTE')).count()
    if pode(user, 'auditoria'):
        saida['ultimos'] = [log(r) for r in LogFinanceiro.objects.select_related('loja')[:8]]
    return Response(saida)


urlpatterns = [path('', painel, name='m_financeiro'), *rotas_titulos, *rotas_bancos, *rotas_notas, *rotas_receber]
