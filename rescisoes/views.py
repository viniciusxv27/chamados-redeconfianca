"""Telas das Rescisões (/rescisoes/)."""
import logging
from datetime import timedelta
from decimal import Decimal
from functools import wraps

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.db.models import Prefetch, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import permissoes as perm
from . import prazos, servicos
from .models import AcessoRescisoes, ConfigRescisoes, Documento, Evento, Rescisao, TipoDocumento
from .servicos import Regra

logger = logging.getLogger(__name__)
User = get_user_model()
R = Rescisao
T = TipoDocumento

COLUNAS = [
    ('dp', 'Com o DP', 'fa-user-pen', 'slate', (R.RASCUNHO, R.DEVOLVIDA)),
    ('aprovacao', 'Conferência dos gestores', 'fa-user-check', 'indigo', (R.APROVACAO,)),
    ('pagamento', 'Contas a Pagar', 'fa-money-bill-transfer', 'amber', (R.PAGAMENTO,)),
    ('finalizacao', 'Documentos finais', 'fa-folder-open', 'sky', (R.FINALIZACAO,)),
    ('encerradas', 'Encerradas (30 dias)', 'fa-circle-check', 'emerald', (R.ENCERRADA,)),
]


def acesso(view):
    @login_required
    @wraps(view)
    def _view(request, *args, **kwargs):
        if not perm.pode_ver_modulo(request.user):
            raise Http404('Página não encontrada')
        return view(request, *args, **kwargs)
    return _view


def _ctx(request, **extra):
    u = request.user
    ctx = {'papel': perm.papel(u), 'is_superadmin': perm.e_superadmin(u), 'e_dp': perm.e_dp(u),
           'e_gestor': perm.e_gestor(u), 'e_contas_pagar': perm.e_contas_pagar(u), 've_salario': perm.ve_salario(u),
           'motivos': R.MOTIVOS, 'avisos': R.AVISOS, 'formas': R.FORMAS, 'status_choices': R.STATUS}
    ctx.update(extra)
    return ctx


def _anotar(rescisoes, cfg, hoje):
    for r in rescisoes:
        r.calc = prazos.calcular(r, cfg, hoje)
        r.pend_com, r.pend_lista = servicos.pendencias(r, cfg)
    return rescisoes


def _base(user):
    docs = Prefetch('documentos', queryset=Documento.objects.filter(removido=False))
    return perm.visiveis(user).select_related('filial', 'colaborador', 'criado_por').prefetch_related(docs)


@acesso
def painel(request):
    u, cfg, hoje = request.user, ConfigRescisoes.atual(), timezone.localdate()
    modo = 'lista' if request.GET.get('modo') == 'lista' else 'kanban'
    f = {k: (request.GET.get(k) or '').strip() for k in ('q', 'filial', 'situacao', 'status')}
    qs = _base(u)
    if f['q']:
        digitos = ''.join(c for c in f['q'] if c.isdigit())
        filtro = Q(nome__icontains=f['q'])
        if digitos:
            filtro |= Q(cpf__contains=digitos)
        qs = qs.filter(filtro)
    if f['filial'].isdigit():
        qs = qs.filter(filial_id=int(f['filial']))
    if modo == 'lista':
        if f['status'] in dict(R.STATUS):
            qs = qs.filter(status=f['status'])
        rescisoes = _anotar(list(qs.order_by('-data_desligamento', '-id')[:300]), cfg, hoje)
    else:
        limite = timezone.now() - timedelta(days=30)
        qs = qs.filter(Q(status__in=R.ABERTAS) | Q(status=R.ENCERRADA, encerrada_em__gte=limite))
        rescisoes = _anotar(list(qs), cfg, hoje)
    if f['situacao'] in ('vencido', 'vencendo'):
        rescisoes = [r for r in rescisoes if r.calc['pior'] == f['situacao']]

    ordem = {'vencido': 0, 'vencendo': 1, 'ok': 2}

    def chave(r):
        etapa = r.calc['etapa']
        return ordem[r.calc['pior']], (etapa.data if etapa else r.data_desligamento), r.pk

    colunas = []
    if modo == 'kanban':
        for cod, rotulo, icone, cor, status in COLUNAS:
            itens = sorted([r for r in rescisoes if r.status in status], key=chave)
            colunas.append({'cod': cod, 'rotulo': rotulo, 'icone': icone, 'cor': cor, 'itens': itens})

    abertas = [r for r in rescisoes if r.aberta]
    resumo = {
        'abertas': len(abertas),
        'vencidas': sum(1 for r in abertas if r.calc['pior'] == 'vencido'),
        'vencendo': sum(1 for r in abertas if r.calc['pior'] == 'vencendo'),
        'a_pagar': sum((r.valor_liquido or Decimal('0')) for r in abertas if r.status == R.PAGAMENTO),
    }
    a_caminho = None
    if perm.papel(u) == 'CONTAS_PAGAR':
        # O Contas a Pagar não abre as que estão antes do pagamento, mas vê o que vem por aí para se programar.
        vindo = list(R.objects.filter(status=R.APROVACAO).prefetch_related('documentos'))
        a_caminho = {'n': len(vindo), 'total': sum((r.valor_liquido or Decimal('0')) for r in vindo),
                     'proximo': min((prazos.calcular(r, cfg, hoje)['pagamento'] for r in vindo), default=None)}
    from users.models import Sector
    lojas_ids = perm.lojas_do_gestor(u)
    filiais = Sector.objects.order_by('name')
    if lojas_ids:
        filiais = filiais.filter(pk__in=lojas_ids)
    return render(request, 'rescisoes/painel.html', _ctx(
        request, modo=modo, colunas=colunas, rescisoes=sorted(rescisoes, key=chave) if modo == 'lista' else [],
        resumo=resumo, a_caminho=a_caminho, f=f, filiais=filiais, cfg=cfg,
        desligamentos_acess=servicos.desligamentos_sem_rescisao() if perm.e_dp(u) else []))


def _form_ctx(request, r=None, inicial=None, erros=None):
    from users.models import Sector
    cfg = ConfigRescisoes.atual()
    exigidos_envio = cfg.docs_envio or []
    return _ctx(request, r=r, inicial=inicial or {}, erros=erros or [], filiais=Sector.objects.order_by('name'),
                tipos_doc=[(c, n) for c, n in T.CHOICES if c in T.DO_DP], exigidos_envio=exigidos_envio, cfg=cfg)


def _inicial_de(r):
    campos = ['cpf', 'cargo', 'cnpj_filial', 'empresa', 'motivo', 'tipo_aviso', 'forma_pagamento',
              'dados_pagamento', 'observacao']
    ini = {c: getattr(r, c) for c in campos}
    ini.update({'colaborador': r.colaborador_id or '', 'colaborador_nome': r.nome, 'filial': r.filial_id,
                'admissao': r.admissao.isoformat() if r.admissao else '',
                'data_aviso': r.data_aviso.isoformat() if r.data_aviso else '',
                'data_desligamento': r.data_desligamento.isoformat() if r.data_desligamento else '',
                'salario': r.salario if r.salario is not None else '',
                'valor_liquido': r.valor_liquido if r.valor_liquido is not None else '',
                'pedido_acess': r.pedido_acess_id or ''})
    return ini


def _inicial_do_post(post):
    ini = {k: post.get(k, '') for k in post.keys()}
    if str(ini.get('colaborador') or '').isdigit():
        u = User.objects.filter(pk=int(ini['colaborador'])).first()
        ini['colaborador_nome'] = (u.get_full_name() or u.username) if u else ''
    if str(ini.get('filial') or '').isdigit():
        ini['filial'] = int(ini['filial'])
    return ini


@acesso
def nova(request):
    if not perm.e_dp(request.user):
        raise Http404('Página não encontrada')
    if request.method == 'POST':
        dados, erros = servicos.ler_formulario(request.POST)
        if not erros:
            documentos = [(tipo, request.FILES.get(f'doc_{tipo}')) for tipo in T.DO_DP]
            try:
                r = servicos.criar(request.user, dados, documentos)
            except Regra as e:
                erros = [str(e)]
            else:
                messages.success(request, 'Rescisão lançada. Confira as pendências e envie para aprovação.')
                return redirect('rescisoes:detalhe', pk=r.pk)
        return render(request, 'rescisoes/form.html', _form_ctx(request, inicial=_inicial_do_post(request.POST),
                                                                 erros=erros))
    inicial = {}
    pedido_id = request.GET.get('pedido') or ''
    if pedido_id.isdigit():
        from acess.models import PedidoDesligamento
        pedido = PedidoDesligamento.objects.filter(pk=int(pedido_id), colaborador__user__isnull=False) \
            .select_related('colaborador__user__sector', 'colaborador__loja_vinculo', 'colaborador__local').first()
        if pedido:
            dados = servicos.sugestao_do_pedido(pedido)
            inicial = {'colaborador': dados['id'], 'colaborador_nome': dados['nome'], 'filial': dados['filial'],
                       'data_desligamento': dados['data_desligamento'], 'observacao': dados['observacao'],
                       'pedido_acess': dados['pedido_acess']}
    return render(request, 'rescisoes/form.html', _form_ctx(request, inicial=inicial))


def _rescisao(request, pk):
    r = get_object_or_404(R.objects.select_related('filial', 'colaborador', 'criado_por', 'pedido_acess'), pk=pk)
    if not perm.pode_ver(request.user, r):
        raise Http404('Página não encontrada')
    return r


@acesso
def editar(request, pk):
    r = _rescisao(request, pk)
    if not perm.e_dp(request.user) or r.status not in (R.RASCUNHO, R.DEVOLVIDA):
        raise Http404('Página não encontrada')
    if request.method == 'POST':
        dados, erros = servicos.ler_formulario(request.POST)
        if not erros:
            try:
                mudancas = servicos.editar(r, request.user, dados)
            except Regra as e:
                erros = [str(e)]
            else:
                messages.success(request, 'Rescisão atualizada.' if mudancas else 'Nada mudou.')
                return redirect('rescisoes:detalhe', pk=r.pk)
        return render(request, 'rescisoes/form.html', _form_ctx(request, r=r, inicial=_inicial_do_post(request.POST),
                                                                 erros=erros))
    return render(request, 'rescisoes/form.html', _form_ctx(request, r=r, inicial=_inicial_de(r)))


@acesso
def detalhe(request, pk):
    r = _rescisao(request, pk)
    u, cfg = request.user, ConfigRescisoes.atual()
    calc = prazos.calcular(r, cfg)
    com, pend = servicos.pendencias(r, cfg)
    docs = list(r.documentos.filter(removido=False).select_related('enviado_por'))
    tem = {d.tipo for d in docs}
    exig_envio = [(t, T.ROTULOS[t], t in tem) for t in servicos.docs_exigidos(r, cfg, 'envio')]
    exig_fim = [(t, T.ROTULOS[t], t in tem) for t in servicos.docs_exigidos(r, cfg, 'encerramento')]
    aprovacoes = servicos.aprovacoes_da_rodada(r)
    ja_aprovou = any(e.autor_id == u.pk for e in aprovacoes)
    pode = {
        'editar': perm.e_dp(u) and r.status in (R.RASCUNHO, R.DEVOLVIDA),
        'anexar': perm.e_dp(u) and r.aberta,
        'remover_doc': perm.e_dp(u) and r.status in R.COM_DP,
        'enviar': perm.e_dp(u) and r.status in (R.RASCUNHO, R.DEVOLVIDA),
        'aprovar': r.status == R.APROVACAO and perm.pode_aprovar(u, r) and not ja_aprovou,
        'devolver': (r.status == R.APROVACAO and perm.pode_aprovar(u, r))
                    or (r.status == R.PAGAMENTO and perm.e_contas_pagar(u)),
        'pagar': r.status == R.PAGAMENTO and perm.e_contas_pagar(u),
        'encerrar': perm.e_dp(u) and r.status == R.FINALIZACAO,
        'cancelar': perm.e_dp(u) and r.status in (R.RASCUNHO, R.DEVOLVIDA, R.APROVACAO, R.PAGAMENTO),
        'reabrir': perm.e_superadmin(u) and r.status in (R.ENCERRADA, R.CANCELADA),
    }
    eventos = list(r.eventos.select_related('autor').order_by('-em', '-id'))
    rotulos_status = dict(R.STATUS)
    for e in eventos:
        e.de_rotulo = rotulos_status.get(e.de_status, '')
        e.para_rotulo = rotulos_status.get(e.para_status, '')
    return render(request, 'rescisoes/detalhe.html', _ctx(
        request, r=r, calc=calc, pend_com=com, pend=pend, docs=docs, exig_envio=exig_envio, exig_fim=exig_fim,
        aprovacoes=aprovacoes, cfg=cfg, pode=pode, eventos=eventos, hoje=timezone.localdate(),
        tipos_doc=[(c, n) for c, n in T.CHOICES if c in T.DO_DP]))


@acesso
@require_POST
def acao(request, pk):
    r = _rescisao(request, pk)
    u, a, p = request.user, request.POST.get('acao') or '', request.POST
    try:
        if a == 'enviar':
            servicos.enviar(r, u)
            messages.success(request, 'Enviada para a conferência dos gestores.')
        elif a == 'aprovar':
            liberou = servicos.aprovar(r, u, p.get('texto', ''))
            messages.success(request, 'Aprovada: seguiu para o Contas a Pagar.' if liberou
                             else 'Aprovação registrada; falta a de outro gestor.')
        elif a == 'devolver':
            servicos.devolver(r, u, p.get('motivo', ''))
            messages.success(request, 'Devolvida ao DP para correção.')
        elif a == 'pagar':
            servicos.pagar(r, u, p.get('pago_em'), p.get('valor_pago'), request.FILES.get('comprovante'))
            messages.success(request, 'Pagamento registrado.')
        elif a == 'encerrar':
            servicos.encerrar(r, u)
            messages.success(request, 'Rescisão encerrada.')
        elif a == 'cancelar':
            servicos.cancelar(r, u, p.get('motivo', ''))
            messages.success(request, 'Rescisão cancelada.')
        elif a == 'reabrir':
            servicos.reabrir(r, u, p.get('motivo', ''))
            messages.success(request, 'Rescisão reaberta.')
        elif a == 'comentar':
            servicos.comentar(r, u, p.get('texto', ''))
            messages.success(request, 'Observação registrada.')
        elif a == 'anexar':
            servicos.anexar(r, u, p.get('tipo', ''), request.FILES.get('arquivo'))
            messages.success(request, 'Documento anexado.')
        elif a == 'remover_doc':
            doc = get_object_or_404(Documento, pk=p.get('documento') or 0, rescisao=r, removido=False)
            servicos.remover_documento(r, u, doc)
            messages.success(request, 'Documento retirado (continua no histórico).')
        else:
            raise Regra('Ação desconhecida.')
    except Regra as e:
        messages.error(request, str(e))
    return redirect('rescisoes:detalhe', pk=r.pk)


@acesso
def documento(request, pk, doc_pk):
    r = _rescisao(request, pk)
    doc = get_object_or_404(Documento, pk=doc_pk, rescisao=r)
    try:
        conteudo = doc.arquivo.open('rb')
    except Exception:  # noqa: BLE001
        raise Http404('Arquivo não encontrado')
    return FileResponse(conteudo, as_attachment=request.GET.get('baixar') == '1',
                        filename=doc.nome_original or 'documento', content_type=doc.content_type or None)


@acesso
def colaboradores(request):
    """Busca para o formulário: os dados vêm do cadastro do portal (só o DP)."""
    if not perm.e_dp(request.user):
        raise Http404('Página não encontrada')
    q = (request.GET.get('q') or '').strip()
    if len(q) < 2:
        return JsonResponse({'resultados': []})
    filtro = Q(first_name__icontains=q) | Q(last_name__icontains=q) | Q(username__icontains=q)
    digitos = ''.join(c for c in q if c.isdigit())
    if len(digitos) >= 3:
        filtro |= Q(cpf__contains=digitos)
    partes = q.split()
    if len(partes) > 1:
        filtro |= Q(first_name__icontains=partes[0], last_name__icontains=partes[-1])
    usuarios = User.objects.filter(filtro).select_related('sector').order_by('-is_active', 'first_name')[:15]
    return JsonResponse({'resultados': [servicos.dados_do_colaborador(x) for x in usuarios]})


@acesso
def configuracoes(request):
    if not perm.pode_configurar(request.user):
        raise Http404('Página não encontrada')
    from users.models import Sector
    cfg = ConfigRescisoes.atual()
    if request.method == 'POST':
        o_que = request.POST.get('o_que')
        if o_que == 'prazos':
            def numero(nome, minimo, maximo, padrao):
                try:
                    return max(minimo, min(maximo, int(request.POST.get(nome, padrao))))
                except (TypeError, ValueError):
                    return padrao
            cfg.dias_envio_dp = numero('dias_envio_dp', 0, 30, cfg.dias_envio_dp)
            cfg.antecedencia_contas_pagar = numero('antecedencia_contas_pagar', 0, 9, cfg.antecedencia_contas_pagar)
            cfg.dias_alerta = numero('dias_alerta', 0, 15, cfg.dias_alerta)
            cfg.aprovacoes_necessarias = numero('aprovacoes_necessarias', 1, 5, cfg.aprovacoes_necessarias)
            cfg.antecipar_dia_util = request.POST.get('antecipar_dia_util') == '1'
            cfg.docs_envio = [t for t in request.POST.getlist('docs_envio') if t in T.DO_DP]
            cfg.docs_encerramento = [t for t in request.POST.getlist('docs_encerramento') if t in T.DO_DP]
            cfg.atualizado_por = request.user
            cfg.save()
            messages.success(request, 'Prazos e documentos salvos.')
        elif o_que == 'acesso':
            alvo = User.objects.filter(pk=request.POST.get('user') or 0, is_active=True).first()
            papel = request.POST.get('papel')
            if alvo is None or papel not in dict(AcessoRescisoes.PAPEIS):
                messages.error(request, 'Escolha a pessoa e o papel.')
            else:
                a, _ = AcessoRescisoes.objects.update_or_create(user=alvo, defaults={'papel': papel,
                                                                                     'liberado_por': request.user})
                lojas = [int(x) for x in request.POST.getlist('lojas') if x.isdigit()] if papel == 'GESTOR' else []
                a.lojas.set(Sector.objects.filter(pk__in=lojas))
                messages.success(request, f'{alvo.get_full_name() or alvo.username}: {a.get_papel_display()}.')
        elif o_que == 'remover':
            AcessoRescisoes.objects.filter(pk=request.POST.get('acesso') or 0).delete()
            messages.success(request, 'Acesso removido.')
        return redirect('rescisoes:configuracoes')
    acessos = AcessoRescisoes.objects.select_related('user').prefetch_related('lojas')
    pessoas = User.objects.filter(is_active=True).order_by('first_name', 'last_name').only(
        'id', 'first_name', 'last_name', 'username')
    return render(request, 'rescisoes/configuracoes.html', _ctx(
        request, cfg=cfg, acessos=acessos, pessoas=pessoas, filiais=Sector.objects.order_by('name'),
        papeis=AcessoRescisoes.PAPEIS, tipos_doc=[(c, n) for c, n in T.CHOICES if c in T.DO_DP],
        prazo_pagamento=prazos.DIAS_PAGAMENTO, prazo_esocial=prazos.DIAS_ESOCIAL))
