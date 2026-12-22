"""Contatos do ADM: a tela (todos) e a edição sem recarregar (SUPERADMIN e gestores)."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Max
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST

from users.models import Sector, User

from .carga import norm
from .models import Contato, GestorContatos, SetorContato
from .permissoes import e_superadmin, pode_editar


class Recusado(Exception):
    """Dado que não dá para gravar; a mensagem vai para a tela."""


def _erro(mensagem, status=400):
    return JsonResponse({'ok': False, 'erro': mensagem}, status=status)


def _so(regra):
    def decorador(view):
        @wraps(view)
        @login_required
        def dentro(request, *args, **kwargs):
            if not regra(request.user):
                return _erro('Você não tem permissão para editar os contatos.', 403)
            try:
                return view(request, *args, **kwargs)
            except Recusado as e:
                return _erro(str(e))
        return dentro
    return decorador


so_editor, so_superadmin = _so(pode_editar), _so(e_superadmin)


# ── A tela ───────────────────────────────────────────────────────────────────
def montar(user):
    """Supervisão separada e os setores com quem não é supervisor. Quem saiu da empresa só aparece para quem edita."""
    editor = pode_editar(user)
    setores = list(SetorContato.objects.all())
    por_id = {s.id: s for s in setores}
    supervisao = []
    for s in setores:
        s.pessoas, s.chefia = [], []
    for c in Contato.objects.select_related('user').prefetch_related('lidera'):
        if c.saiu and not editor:
            continue
        c.setor = por_id[c.setor_id]
        c.responde = list(c.lidera.all())
        c.setores_ids = ' '.join(str(i) for i in {c.setor_id, *(s.id for s in c.responde)})
        c.busca = norm(' '.join([c.nome, c.cargo, c.setor.nome, c.regiao, c.responsabilidades,
                                 *(s.nome for s in c.responde)]))
        (supervisao if c.supervisor else c.setor.pessoas).append(c)
        for s in c.responde or ([c.setor] if c.supervisor else []):
            por_id[s.id].chefia.append(c)
    contexto = {'editor': editor, 'superadmin': e_superadmin(user), 'supervisao': supervisao,
                'setores': [s for s in setores if editor or s.pessoas or s.chefia]}
    contexto['total'] = len(supervisao) + sum(len(s.pessoas) for s in setores)
    if editor:
        todos = supervisao + [c for s in setores for c in s.pessoas]
        contexto['dados'] = {
            'contatos': {c.id: {
                'pk': c.id, 'user': c.user_id or '', 'foto': c.foto, 'nome': c.nome, 'cargo': c.cargo, 'setor': c.setor_id,
                'regiao': c.regiao, 'responsabilidades': c.responsabilidades, 'telefone': c.telefone_formatado,
                'email': c.email, 'supervisor': c.supervisor, 'lidera': [s.id for s in c.responde],
                'ligado': c.user.get_full_name() if c.user_id else ''} for c in todos},
            'setores': [{'pk': s.id, 'nome': s.nome, 'cor': s.cor, 'icone': s.icone, 'rgb': s.rgb,
                         'gente': sum(1 for c in todos if c.setor_id == s.id)} for s in setores],
            'lojas': [{'pk': f'{PREFIXO_LOJA}{s.id}', 'nome': s.name} for s in lojas_fora(setores)]}
    return contexto


# ── Lojas como setor (22/12/2026) ────────────────────────────────────────────
# Pedido: "Permita Selecionar Setor com "Loja" tambem". O setor do contato também pode ser uma loja do cadastro
# (setor com "Loja" no nome). Escolhida a primeira vez, ela vira um setor da tela, com o mesmo nome e o ícone de
# loja; daí em diante é um setor como os outros (cor, ícone e ordem mudam em "Setores").
PREFIXO_LOJA = 'loja:'


def lojas_do_cadastro():
    return Sector.objects.filter(name__icontains='loja').order_by('name')


def lojas_fora(setores):
    """As lojas do cadastro que ainda não são setor da tela (pelo nome, sem acento e caixa)."""
    ja = {norm(s.nome) for s in setores}
    return [s for s in lojas_do_cadastro() if norm(s.name) not in ja]


def _setor_escolhido(valor):
    """O setor do formulário: o id de um setor da tela ou ``loja:<id>`` de uma loja do cadastro."""
    valor = str(valor or '')
    if not valor.startswith(PREFIXO_LOJA):
        return _achar(SetorContato, valor, 'Escolha o setor.')
    loja = _achar(Sector, valor[len(PREFIXO_LOJA):], 'Esta loja não existe mais. Atualize a página.', name__icontains='loja')
    nome = ' '.join(loja.name.split())[:60]
    for s in SetorContato.objects.all():
        if norm(s.nome) == norm(nome):
            return s
    return SetorContato.objects.create(nome=nome, cor='orange', icone='fa-store',
                                       ordem=(SetorContato.objects.aggregate(m=Max('ordem'))['m'] or 0) + 1)


@login_required
@require_GET
def inicio(request):
    contexto = montar(request.user)
    if contexto['editor']:
        contexto.update(cores=[(k, n, SetorContato.RGB[k]) for k, n in SetorContato.CORES], icones=SetorContato.ICONES)
    if contexto['superadmin']:
        contexto['gestores'] = GestorContatos.objects.select_related('user', 'user__sector', 'liberado_por')
    return render(request, 'contatos_adm/inicio.html', contexto)


def _lista(request, **extra):
    return JsonResponse({'ok': True, 'html': render_to_string('contatos_adm/_lista.html', montar(request.user)),
                         **extra})


# ── Contatos ─────────────────────────────────────────────────────────────────
def _texto(request, campo, limite):
    return ' '.join(request.POST.get(campo, '').split())[:limite]


def _ids(texto):
    partes = [p for p in (texto or '').split(',') if p]
    if not partes or not all(p.isdecimal() for p in partes):
        raise Recusado('Ordem inválida. Atualize a página e tente de novo.')
    return [int(p) for p in partes]


def _achar(modelo, valor, mensagem, **filtro):
    objeto = modelo.objects.filter(pk=int(valor), **filtro).first() if str(valor or '').isdecimal() else None
    if objeto is None:
        raise Recusado(mensagem)
    return objeto


def _telefone(texto):
    texto = (texto or '').strip()
    if not texto:
        return ''
    numeros = ''.join(c for c in texto if c.isdecimal())
    if len(numeros) in (12, 13) and numeros.startswith('55'):
        numeros = numeros[2:]
    if len(numeros) not in (10, 11):
        raise Recusado('Informe o WhatsApp com DDD, por exemplo (27) 99999-0000.')
    return numeros


@so_editor
@require_POST
@transaction.atomic
def salvar(request):
    pk = request.POST.get('pk')
    contato = _achar(Contato, pk, 'Este contato não existe mais. Atualize a página.') if pk else Contato()
    contato.nome = _texto(request, 'nome', 120)
    if not contato.nome:
        raise Recusado('Informe o nome.')
    setor = _setor_escolhido(request.POST.get('setor'))
    if contato.setor_id != setor.id:
        contato.ordem = (Contato.objects.aggregate(m=Max('ordem'))['m'] or 0) + 1
    contato.setor = setor
    contato.cargo, contato.regiao = _texto(request, 'cargo', 120), _texto(request, 'regiao', 80)
    linhas = [' '.join(linha.split())[:200] for linha in request.POST.get('responsabilidades', '').splitlines()]
    contato.responsabilidades = '\n'.join([linha for linha in linhas if linha][:30])
    contato.telefone = _telefone(request.POST.get('telefone'))
    contato.email = request.POST.get('email', '').strip().lower()
    if contato.email:
        try:
            validate_email(contato.email)
        except ValidationError:
            raise Recusado('Confira o e-mail.')
    escolhido = request.POST.get('user')
    contato.user = _achar(User, escolhido, 'Esta pessoa não foi encontrada no cadastro.') if escolhido else None
    contato.supervisor = bool(request.POST.get('supervisor'))
    contato.atualizado_por = request.user
    contato.save()
    contato.lidera.set(SetorContato.objects.filter(
        pk__in=[int(i) for i in request.POST.getlist('lidera') if i.isdecimal()]))
    return _lista(request, id=contato.id)


@so_editor
@require_POST
def excluir(request, pk):
    get_object_or_404(Contato, pk=pk).delete()
    return _lista(request)


@so_editor
@require_POST
@transaction.atomic
def ordem(request):
    """``setor`` vazio = tópico Supervisão (só a ordem muda); com setor, quem foi arrastado passa a ser dele."""
    ids = _ids(request.POST.get('ids'))
    setor = _achar(SetorContato, request.POST['setor'], 'Este setor não existe mais.') if request.POST.get('setor') else None
    contatos = Contato.objects.in_bulk(ids)
    for posicao, pk in enumerate(ids):
        contato = contatos.get(pk)
        if contato is None:
            continue
        contato.ordem = posicao
        if setor:
            contato.setor = setor
        contato.save(update_fields=['ordem', 'setor'])
    return _lista(request)


# ── Setores ──────────────────────────────────────────────────────────────────
@so_editor
@require_POST
def setor_salvar(request):
    pk = request.POST.get('pk')
    setor = _achar(SetorContato, pk, 'Este setor não existe mais.') if pk else SetorContato(
        ordem=(SetorContato.objects.aggregate(m=Max('ordem'))['m'] or 0) + 1)
    setor.nome = _texto(request, 'nome', 60)
    if not setor.nome:
        raise Recusado('Informe o nome do setor.')
    if any(norm(s.nome) == norm(setor.nome) for s in SetorContato.objects.exclude(pk=setor.pk)):
        raise Recusado('Já existe um setor com esse nome.')
    cor, icone = request.POST.get('cor'), request.POST.get('icone')
    setor.cor = cor if cor in SetorContato.RGB else 'blue'
    setor.icone = icone if icone in SetorContato.ICONES else 'fa-users'
    setor.save()
    return _lista(request)


@so_editor
@require_POST
def setor_excluir(request, pk):
    setor = get_object_or_404(SetorContato, pk=pk)
    if setor.contatos.exists():
        raise Recusado(f'Mude as pessoas de "{setor.nome}" para outro setor antes de excluir.')
    setor.delete()
    return _lista(request)


@so_editor
@require_POST
@transaction.atomic
def setor_ordem(request):
    for posicao, pk in enumerate(_ids(request.POST.get('ids'))):
        SetorContato.objects.filter(pk=pk).update(ordem=posicao)
    return _lista(request)


# ── Cadastro do portal e gestores ────────────────────────────────────────────
@so_editor
@require_GET
def pessoas(request):
    """Busca para ligar o contato ao cadastro. O telefone é pessoal: só o SUPERADMIN recebe, para aproveitar se quiser."""
    termos = request.GET.get('q', '').split()[:5]
    if sum(map(len, termos)) < 2:
        return JsonResponse({'pessoas': []})
    achados = User.objects.filter(is_active=True).select_related('sector')
    for termo in termos:
        achados = achados.filter(first_name__icontains=termo) | achados.filter(last_name__icontains=termo)
    saida = []
    for pessoa in achados.order_by('first_name', 'last_name')[:8]:
        dados = {'id': pessoa.id, 'nome': pessoa.get_full_name() or pessoa.username, 'cargo': pessoa.job_title or '',
                 'setor': pessoa.sector.name if pessoa.sector else '', 'foto': Contato(user=pessoa).foto}
        if e_superadmin(request.user):
            dados['telefone'] = pessoa.phone or ''
        saida.append(dados)
    return JsonResponse({'pessoas': saida})


def _gestores(request):
    gestores = GestorContatos.objects.select_related('user', 'user__sector', 'liberado_por')
    return JsonResponse({'ok': True, 'html': render_to_string('contatos_adm/_gestores.html', {'gestores': gestores})})


@so_superadmin
@require_POST
def gestor_incluir(request):
    pessoa = _achar(User, request.POST.get('user'), 'Escolha a pessoa.', is_active=True)
    if e_superadmin(pessoa):
        raise Recusado('Esta pessoa é SUPERADMIN e já edita os contatos.')
    GestorContatos.objects.get_or_create(user=pessoa, defaults={'liberado_por': request.user})
    return _gestores(request)


@so_superadmin
@require_POST
def gestor_remover(request, pk):
    GestorContatos.objects.filter(pk=pk).delete()
    return _gestores(request)
