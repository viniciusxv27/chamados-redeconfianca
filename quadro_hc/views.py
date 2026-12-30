"""Telas do Quadro de HC (só SUPERADMIN)."""
import functools
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from users.models import Sector, User

from . import metas_mes, miniatura, servicos
from .dias_uteis import dias_uteis_do_mes
from .models import FUNCOES, AjusteHC, Carteira, FotoQuadroHC, MovimentacaoHC, ObservacaoHC, VagaHC
from .servicos import ErroQuadro

logger = logging.getLogger(__name__)


def _ip(request):
    enc = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip()
    return enc or request.META.get('REMOTE_ADDR') or None


def _api(fn):
    """Só quem gerencia o quadro; JSON no corpo; erros viram {erro}."""
    @functools.wraps(fn)
    @login_required
    @require_POST
    def envolto(request, *args, **kwargs):
        if not servicos.pode_gerenciar(request.user):
            return JsonResponse({'erro': 'Seu acesso ao Quadro de HC é só para ver.'}, status=403)
        try:
            dados = json.loads(request.body or b'{}') if request.content_type == 'application/json' else request.POST
            return fn(request, dados, *args, **kwargs)
        except ErroQuadro as e:
            return JsonResponse({'erro': str(e)}, status=400)
        except Exception as e:  # noqa: BLE001
            logger.exception('Erro no Quadro de HC')
            return JsonResponse({'erro': f'{type(e).__name__}: {e}'}, status=500)
    return envolto


@login_required
def quadro(request):
    if not servicos.pode_acessar(request.user):
        messages.error(request, 'O Quadro de HC é só para quem o SUPERADMIN liberou.')
        return redirect('dashboard')
    hoje = timezone.localdate()
    e_super = servicos.e_superadmin(request.user)
    fotos = _fotos_salvas()
    if request.GET.get('dia') or request.GET.get('mes'):
        foto, pedido = _foto_pedida(request.GET)
        if foto:
            return render(request, 'quadro_hc/foto.html', {
                'foto': foto, 'q': servicos.ler_foto(foto, com_desligados=e_super), 'e_superadmin': e_super,
                'hoje': hoje, 'fotos': fotos, 'pedido': pedido})
        messages.error(request, f'Não há quadro salvo {pedido}. O quadro é salvo todo dia às 23h (desde 18/12/2026).')
    dados = servicos.montar_quadro(hoje, com_desligados=e_super)
    # Competência do mês fechada no Gerenciamento de metas: a meta de cada consultor por pilar (01/12/2026).
    metas_do_mes = metas_mes.montar(dados, hoje)
    futuras = list(MovimentacaoHC.objects.filter(situacao=MovimentacaoHC.AGENDADA)
                   .select_related('colaborador', 'criado_por', 'novo_setor', 'setor_origem').order_by('data', 'id'))
    historico = list(MovimentacaoHC.objects.filter(situacao__in=(MovimentacaoHC.APLICADA, MovimentacaoHC.CANCELADA))
                     .select_related('colaborador', 'aplicado_por', 'cancelado_por', 'criado_por')
                     .order_by('-criado_em')[:200])
    setores = list(Sector.objects.order_by('name'))
    pessoas = [{'id': p['id'], 'nome': p['nome'], 'cargo': p['cargo'], 'setor': p['setor_id'], 'foto': p['foto']}
               for c in dados['carteiras'] for b in c['lojas'] for p in b['pessoas']] + \
              [{'id': p['id'], 'nome': p['nome'], 'cargo': p['cargo'], 'setor': None, 'foto': p['foto']} for p in dados['sem_loja']]
    gerencia = servicos.pode_gerenciar(request.user)
    return render(request, 'quadro_hc/quadro.html', {
        'pode_gerenciar': gerencia,
        'e_superadmin': e_super, 'fotos': fotos,
        'q': dados, 'hoje': hoje, 'futuras': futuras, 'historico': historico,
        'para_hoje': sum(1 for m in futuras if m.data <= hoje),
        'cargos': servicos.cargos_disponiveis(), 'setores': setores,
        'carteiras': Carteira.objects.prefetch_related('lojas').select_related('coordenador'),
        'coordenadores': User.objects.filter(is_active=True).filter(job_title__icontains='COORDENADOR')
        .order_by('first_name'),
        'funcoes': [f for f, _r in FUNCOES],
        'afastamentos': AjusteHC.AFASTAMENTOS,
        'du_do_mes': dias_uteis_do_mes(hoje.year, hoje.month),
        'metas_do_mes': metas_do_mes,
        'json_js': {'eu': request.user.pk,
                    'rascunhos': [servicos.rascunho_json(m, request.user) for m in servicos.rascunhos()] if gerencia else [],
                    'versao': servicos.versao_do_quadro() if gerencia else '',
                    'setores': [{'id': s.id, 'nome': s.name} for s in setores], 'pessoas': pessoas,
                    'funcoes': [f for f, _r in FUNCOES],
                    'cargos': servicos.cargos_disponiveis(), 'hoje': hoje.isoformat()},
        'aba': request.GET.get('aba') or 'quadro',
    })


MESES = ['janeiro', 'fevereiro', 'março', 'abril', 'maio', 'junho', 'julho', 'agosto', 'setembro', 'outubro',
         'novembro', 'dezembro']


def _fotos_salvas():
    """Dias com o quadro salvo, por mês (mais recente primeiro), para o filtro de dia e mês."""
    meses = {}
    try:
        with transaction.atomic():  # savepoint: servidor sem a tabela (migrate pendente) não derruba a página
            dias = list(FotoQuadroHC.objects.order_by('-dia').values_list('dia', flat=True))
    except DatabaseError:
        dias = []
    for d in dias:
        chave = f'{d:%Y-%m}'
        meses.setdefault(chave, {'valor': chave, 'rotulo': f'{MESES[d.month - 1]}/{d.year}', 'dias': []})
        meses[chave]['dias'].append(d.isoformat())
    return {'meses': list(meses.values()), 'tem': bool(dias)}


def _foto_pedida(get):
    """(foto, texto do pedido): ?dia=AAAA-MM-DD é aquele dia; ?mes=AAAA-MM é o último dia salvo do mês."""
    from datetime import date
    dia, mes = (get.get('dia') or '').strip(), (get.get('mes') or '').strip()
    try:
        if dia:
            d = date.fromisoformat(dia)
            return FotoQuadroHC.objects.filter(dia=d).first(), f'em {d:%d/%m/%Y}'
        ano, m = (int(x) for x in mes.split('-'))
        return (FotoQuadroHC.objects.filter(dia__year=ano, dia__month=m).order_by('-dia').first(),
                f'em {MESES[m - 1]}/{ano}')
    except (ValueError, IndexError):
        return None, 'nessa data'


@login_required
def exportar(request):
    """Baixa o quadro em .xlsx com os filtros que estão na tela (mesma permissão de quem vê o quadro)."""
    from . import exportar as exp

    if not servicos.pode_acessar(request.user):
        messages.error(request, 'O Quadro de HC é só para quem o SUPERADMIN liberou.')
        return redirect('dashboard')
    hoje = timezone.localdate()
    conteudo, _contagem = exp.montar_planilha(servicos.montar_quadro(hoje), exp.ler_filtros(request.GET), request.user)
    resposta = HttpResponse(
        conteudo, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resposta['Content-Disposition'] = f'attachment; filename="quadro-hc-{timezone.localtime():%Y-%m-%d_%H%M}.xlsx"'
    return resposta


@_api
def simular(request, dados):
    m = servicos.ler_movimentacao(dict(dados), request.user)
    # Só a tela do portal manda ``com_rascunhos``: o app simula contra o quadro oficial.
    lista = list(servicos.rascunhos().exclude(pk=dados.get('id') or 0)) if dados.get('com_rascunhos') else ()
    return JsonResponse(servicos.simular(m, lista))


@login_required
def rascunho_lista(request):
    """Os rascunhos de todos, para a tela aberta se atualizar. Só para quem gerencia o quadro."""
    if not servicos.pode_gerenciar(request.user):
        return JsonResponse({'erro': 'Sem permissão.'}, status=403)
    resposta = JsonResponse({'itens': [servicos.rascunho_json(m, request.user) for m in servicos.rascunhos()],
                             'versao': servicos.versao_do_quadro()})
    resposta['Cache-Control'] = 'no-store'
    return resposta


@_api
def rascunho_salvar(request, dados):
    m = servicos.salvar_rascunho(dict(dados), request.user, dados.get('id') or None)
    return JsonResponse({'ok': True, 'item': servicos.rascunho_json(m, request.user)})


@_api
def rascunho_confirmar(request, dados, pk):
    m = servicos.confirmar_rascunho(pk, request.user, ip=_ip(request))
    msg = (f'Agendada para {m.data:%d/%m/%Y}: {m.resumo}' if m.situacao == MovimentacaoHC.AGENDADA
           else f'Aplicada no cadastro: {m.resumo}')
    return JsonResponse({'ok': True, 'msg': msg, 'situacao': m.situacao})


@_api
def rascunho_recusar(request, dados, pk):
    servicos.recusar_rascunho(pk, request.user)
    return JsonResponse({'ok': True, 'msg': 'Recusada: nada mudou no cadastro.'})


@_api
def rascunho_descartar(request, dados):
    n = servicos.descartar_rascunhos(request.user)
    return JsonResponse({'ok': True, 'n': n})


@login_required
def pessoa(request, pk):
    """A ficha que abre ao clicar no nome: atingimento, receita, remuneração e histórico (HTML da gaveta)."""
    from . import pessoa as ficha
    if not servicos.pode_acessar(request.user):
        return HttpResponseForbidden('O Quadro de HC é só para quem o SUPERADMIN liberou.')
    alvo = get_object_or_404(User.objects.select_related('sector'), pk=pk)
    resposta = render(request, 'quadro_hc/_pessoa.html', ficha.montar(alvo, request.user, request.GET.get('mes') or ''))
    resposta['Cache-Control'] = 'no-store'
    return resposta


@login_required
def foto_pessoa(request, pk):
    """A miniatura da foto para a lista (quadro_hc/miniatura.py)."""
    if not servicos.pode_acessar(request.user):
        return HttpResponseForbidden('O Quadro de HC é só para quem o SUPERADMIN liberou.')
    dados = miniatura.de(get_object_or_404(User.objects.only('pk', 'profile_picture'), pk=pk))
    if not dados:
        raise Http404('Sem foto.')
    resposta = HttpResponse(dados, content_type='image/jpeg')
    resposta['Cache-Control'] = f'private, max-age={miniatura.DIAS * 86400}, immutable'
    return resposta


@_api
def movimentar(request, dados):
    m, sim = servicos.registrar_movimentacao(dict(dados), request.user, ip=_ip(request))
    msg = (f'Agendada para {m.data:%d/%m/%Y}: {m.resumo}' if m.situacao == MovimentacaoHC.AGENDADA
           else f'Aplicada no cadastro: {m.resumo}')
    return JsonResponse({'ok': True, 'msg': msg, 'situacao': m.situacao, 'id': m.pk})


@_api
def mov_aplicar(request, dados, pk):
    m = get_object_or_404(MovimentacaoHC.objects.select_related('colaborador'), pk=pk)
    servicos.aplicar_agendada(m, request.user, ip=_ip(request))
    return JsonResponse({'ok': True, 'msg': f'Aplicada no cadastro: {m.resumo}'})


@_api
def mov_cancelar(request, dados, pk):
    m = get_object_or_404(MovimentacaoHC, pk=pk)
    servicos.cancelar(m, request.user)
    return JsonResponse({'ok': True, 'msg': 'Movimentação cancelada.'})


@_api
def observacao(request, dados):
    pessoa = User.objects.filter(pk=dados.get('colaborador') or 0).first()
    if not pessoa:
        raise ErroQuadro('Colaborador não encontrado.')
    texto = str(dados.get('texto') or '').strip()[:500]
    ObservacaoHC.objects.update_or_create(colaborador=pessoa, defaults={'texto': texto, 'atualizado_por': request.user})
    return JsonResponse({'ok': True, 'texto': texto})


@_api
def vaga_abrir(request, dados):
    setor = Sector.objects.filter(pk=dados.get('setor') or 0).first()
    cargo = ' '.join(str(dados.get('cargo') or '').split())[:100]
    if not setor or not cargo:
        raise ErroQuadro('Escolha a loja e o cargo da vaga.')
    VagaHC.objects.create(setor=setor, cargo=cargo, observacao=str(dados.get('observacao') or '').strip()[:300],
                          criado_por=request.user)
    return JsonResponse({'ok': True, 'msg': f'Vaga de {cargo} aberta na {setor.name}.'})


@_api
def vaga_fechar(request, dados, pk):
    vaga = get_object_or_404(VagaHC, pk=pk, fechada_em__isnull=True)
    vaga.fechada_em = timezone.now()
    vaga.fechada_por = request.user
    vaga.save(update_fields=['fechada_em', 'fechada_por'])
    return JsonResponse({'ok': True, 'msg': 'Vaga fechada.'})


@_api
def carteira_salvar(request, dados):
    carteira = servicos.salvar_carteira(dados, request.user)
    return JsonResponse({'ok': True, 'msg': f'Carteira {carteira.nome} salva.'})


@_api
def carteira_excluir(request, dados, pk):
    carteira = get_object_or_404(Carteira, pk=pk)
    carteira.delete()
    return JsonResponse({'ok': True, 'msg': 'Carteira excluída (as lojas voltam para "sem carteira").'})


@_api
def ajuste(request, dados):
    """Ajuste manual de uma pessoa no quadro (função, loja, contar ou não) — o cadastro não muda."""
    feito = servicos.salvar_ajuste(dict(dados), request.user)
    msg = 'Ajuste manual salvo.' if feito else 'Ajuste manual retirado: a pessoa volta a seguir o cadastro.'
    return JsonResponse({'ok': True, 'msg': msg})


@_api
def previsto(request, dados):
    """HC previsto da loja por função (o quadro ideal), digitado à mão."""
    total = servicos.salvar_previsto(dados.get('setor'), dados.get('quantidades') or {}, request.user)
    return JsonResponse({'ok': True, 'msg': f'HC previsto salvo: {total} pessoa(s).' if total else 'HC previsto zerado.'})


@_api
def meta_proporcional(request, dados):
    """Select "Meta" do consultor: 100/80/60%, Proporcional (dias úteis) ou Sem meta (usado ao dividir a meta da loja)."""
    m = servicos.salvar_meta_proporcional(dict(dados), request.user)
    nome = servicos.nome_completo(m.colaborador)
    meta = servicos.dados_da_meta(m)
    # 03/12/2026: com a competência do mês fechada, a meta da loja é dividida de novo pela regra nova
    # (quem virou Sem meta sai, a parte dele vai para os outros) e o mês vai para o Power BI.
    refeito = metas_mes.depois_da_regra(m.colaborador, request.user)
    saiu = m.colaborador.demission_date if not servicos.esta_no_quadro(m.colaborador) else None
    msg = f'{nome} (desligado em {saiu:%d/%m}): {m.rotulo}.' if saiu else f'{nome}: {m.rotulo}.'
    if saiu and m.fator and not refeito and not metas_mes.na_divisao_do_mes(m.colaborador):
        msg += ' Entra quando a meta da loja deste mês for dividida.'
    if refeito:
        partes = []
        for c in refeito.get('competencias') or []:
            onde = ('Gerenciamento de metas e Power BI' if c['fechada']
                    else 'Gerenciamento de metas (o Power BI recebe ao fechar a competência)')
            partes.append(f"{c['mes']}: {c['refeitas']} pilar(es) — {onde}")
        msg += ' Meta dividida de novo pela regra nova e sincronizada. ' + '; '.join(partes) + '.'
    return JsonResponse({'ok': True, 'percentual': m.percentual, 'escolha': meta['meta_escolha'],
                         'fator': meta['meta_pct'], 'rotulo': meta['meta_rotulo'],
                         'dias_uteis': m.dias_uteis, 'dias_uteis_mes': m.dias_uteis_mes, 'msg': msg,
                         'metas_mes': refeito})


@_api
def meta_do_mes(request, dados):
    """Meta de um consultor num pilar, editada à mão no quadro (só a do mês, com a competência fechada)."""
    return JsonResponse({'ok': True, **metas_mes.salvar(dict(dados), request.user)})


@login_required
def acessos(request):
    """SUPERADMIN escolhe quem vê e quem gerencia o quadro."""
    from django.contrib.auth import get_user_model
    from .models import AcessoQuadroHC
    if not servicos.e_superadmin(request.user):
        messages.error(request, 'Só o SUPERADMIN libera o Quadro de HC.')
        return redirect('dashboard')
    if request.method == 'POST':
        acao = request.POST.get('acao')
        if acao in ('adicionar', 'salvar'):
            papel = request.POST.get('papel') if request.POST.get('papel') in dict(AcessoQuadroHC.PAPEIS) else AcessoQuadroHC.VER
            alvo = get_user_model().objects.filter(pk=request.POST.get('user') or 0, is_active=True).first()
            if alvo is None:
                messages.error(request, 'Escolha a pessoa.')
            else:
                a, _ = AcessoQuadroHC.objects.update_or_create(user=alvo, defaults={'papel': papel, 'liberado_por': request.user})
                messages.success(request, f'{alvo.get_full_name() or alvo.username}: {a.get_papel_display()}.')
        elif acao == 'remover':
            AcessoQuadroHC.objects.filter(pk=request.POST.get('acesso') or 0).delete()
            messages.success(request, 'Acesso removido.')
        return redirect('quadro_hc:acessos')
    lista = list(AcessoQuadroHC.objects.select_related('user', 'user__sector', 'liberado_por').order_by('papel', 'user__first_name'))
    return render(request, 'quadro_hc/acessos.html', {
        'acessos': lista, 'papeis': AcessoQuadroHC.PAPEIS,
        'usuarios': (get_user_model().objects.filter(is_active=True).exclude(pk__in=[a.user_id for a in lista])
                     .select_related('sector').order_by('first_name', 'last_name')),
    })


# ---------------------------------------------------------------------------
# Importar planilha (em lote): entrada → prévia (nada gravado) → aplicar
# ---------------------------------------------------------------------------
SESSAO_IMPORTACAO = 'quadro_hc_importacao'
PREVIA_DURA = 12 * 3600  # segundos que a planilha lida fica guardada para a prévia


def _chave_previa(user, token):
    return f'quadro_hc:importacao:{user.pk}:{token}'


@login_required
def importar(request):
    """Importa a planilha do quadro. Só quem gerencia.

    O que foi lido (JSON, ~80 KB na planilha real) fica no cache por 12 h; a
    sessão guarda só o token e as lojas escolhidas — a sessão é gravada a cada
    pedido e não deve carregar a planilha.
    """
    import uuid

    from django.core.cache import cache
    from django.core.exceptions import PermissionDenied

    from . import importacao

    if not servicos.pode_gerenciar(request.user):
        raise PermissionDenied('Importar a planilha do Quadro de HC é só para quem gerencia o quadro.')
    sessao = request.session.get(SESSAO_IMPORTACAO)
    dados = cache.get(_chave_previa(request.user, sessao.get('token'))) if sessao else None
    contexto = {'etapa': 'entrada', 'link': ''}
    if request.method == 'POST':
        acao = request.POST.get('acao')
        if acao == 'ler':
            contexto['link'] = (request.POST.get('link') or '').strip()
            try:
                lidos = importacao.ler_entrada(arquivo=request.FILES.get('arquivo'), link=contexto['link'])
            except ErroQuadro as e:
                contexto['erro'] = str(e)
                return render(request, 'quadro_hc/importar.html', contexto, status=400)
            if sessao:
                cache.delete(_chave_previa(request.user, sessao.get('token')))
            token = uuid.uuid4().hex
            cache.set(_chave_previa(request.user, token), lidos, PREVIA_DURA)
            request.session[SESSAO_IMPORTACAO] = {'token': token, 'escolhas': {}}
            return redirect('quadro_hc:importar')
        if acao == 'descartar':
            if sessao:
                cache.delete(_chave_previa(request.user, sessao.get('token')))
            request.session.pop(SESSAO_IMPORTACAO, None)
            return redirect('quadro_hc:importar')
        if not sessao or dados is None or request.POST.get('token') != sessao.get('token'):
            messages.error(request, 'Esta prévia não vale mais (foi aplicada, trocada ou passou de 12 horas). '
                                    'Leia a planilha de novo.')
            return redirect('quadro_hc:importar')
        escolhas = {k[len('setor_'):]: v for k, v in request.POST.items() if k.startswith('setor_')}
        sessao['escolhas'] = escolhas
        request.session.modified = True
        if acao == 'aplicar':
            # Sai antes de aplicar: um segundo clique (ou reenvio) não aplica duas vezes.
            cache.delete(_chave_previa(request.user, sessao['token']))
            request.session.pop(SESSAO_IMPORTACAO, None)
            resumo = importacao.aplicar_importacao(dados, escolhas, request.POST.getlist('item'),
                                                   request.user, ip=_ip(request))
            return render(request, 'quadro_hc/importar.html', {'etapa': 'resumo', 'resumo': resumo,
                                                               'origem': dados.get('origem', '')})
        return redirect('quadro_hc:importar')  # recalcular com as lojas escolhidas
    if dados is not None and request.GET.get('novo') != '1':
        previa = importacao.montar_previa(dados, sessao.get('escolhas'))
        contexto.update(etapa='previa', previa=previa, token=sessao['token'], lido_em=dados.get('lido_em'))
    elif sessao and dados is None:
        request.session.pop(SESSAO_IMPORTACAO, None)
    return render(request, 'quadro_hc/importar.html', contexto)
