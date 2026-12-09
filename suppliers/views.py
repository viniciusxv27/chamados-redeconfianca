import re

from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import Group

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch, Q
from .documento import formatar_documento, so_digitos
from .models import ItemFornecedor, Supplier


def user_can_manage_suppliers(user):
    """Verifica se o usuário pode gerenciar fornecedores"""
    if user.is_superuser:
        return True
    from users.module_access import user_has_module
    return (user.groups.filter(name='Gestores de Fornecedores').exists()
            or user_has_module(user, 'fornecedores'))


@login_required
def supplier_list(request):
    """Lista todos os fornecedores com filtros e paginação"""
    if not user_can_manage_suppliers(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('home')
    
    suppliers = Supplier.objects.filter(is_active=True).prefetch_related(
        Prefetch('itens', queryset=ItemFornecedor.objects.order_by('ordem', 'id')))
    
    # Filtros — a busca também acha pelo item que o fornecedor vende e pelo CPF/CNPJ com ou sem pontuação
    search = (request.GET.get('search') or '').strip()
    if search:
        filtro = (
            Q(name__icontains=search) |
            Q(cnpj__icontains=search) |
            Q(contact__icontains=search) |
            Q(area_of_operation__icontains=search) |
            Q(services__icontains=search) |
            Q(categoria__icontains=search) |
            Q(itens__nome__icontains=search) |
            Q(itens__observacao__icontains=search)
        )
        digitos = so_digitos(search)
        if len(digitos) >= 3 and not re.search(r'[A-Za-zÀ-ÿ]', search):
            filtro |= Q(cnpj__icontains=digitos)
        ids = suppliers.filter(filtro).values('pk')
        suppliers = suppliers.filter(pk__in=ids)
    categoria = (request.GET.get('categoria') or '').strip()
    if categoria:
        suppliers = suppliers.filter(categoria__iexact=categoria)
    
    # Paginação
    paginator = Paginator(suppliers, 10)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)
    
    # Itens no cartão: os que batem com a busca vêm primeiro e marcados.
    termo = _chave_categoria(search)
    for fornecedor in page_obj:
        itens = list(fornecedor.itens.all())
        for item in itens:
            item.bate = bool(termo) and termo in _chave_categoria(item.nome + ' ' + item.observacao)
        itens.sort(key=lambda i: not i.bate)
        fornecedor.itens_cartao = itens[:6]
        fornecedor.itens_a_mais = max(len(itens) - 6, 0)

    context = {
        'page_obj': page_obj,
        'search': search,
        'categoria': categoria,
        'categorias': lista_de_categorias(),
        'total_suppliers': Supplier.objects.filter(is_active=True).count(),
    }
    
    return render(request, 'suppliers/supplier_list.html', context)


@login_required
def supplier_detail(request, pk):
    """Detalhes de um fornecedor específico"""
    if not user_can_manage_suppliers(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('home')
    
    supplier = get_object_or_404(Supplier, pk=pk, is_active=True)
    context = {
        'supplier': supplier,
        'itens': list(supplier.itens.all()),
        'repetidos': list(_mesmo_documento(supplier)),
    }
    
    return render(request, 'suppliers/supplier_detail.html', context)


def _valor_reais(texto):
    """'1.234,56' / '1234.56' / 'R$ 50' → Decimal; vazio → None. Valor ruim levanta ValueError."""
    from decimal import Decimal, InvalidOperation
    t = (texto or '').strip().replace('R$', '').replace(' ', '')
    if not t:
        return None
    if ',' in t:
        t = t.replace('.', '').replace(',', '.')
    try:
        v = Decimal(t).quantize(Decimal('0.01'))
    except (InvalidOperation, ValueError):
        raise ValueError(f'Valor inválido: "{texto}". Use números, como 1.234,56.')
    if v < 0:
        raise ValueError('O valor não pode ser negativo.')
    return v


def _condicoes(request):
    """Preço, frete, tempo de entrega e categoria do POST (todos opcionais).

    Preço sob consulta (25/11/2026) não guarda valor: o que vale é o "referente a".
    """
    sob_consulta = request.POST.get('preco_tipo') == 'consulta'
    return {
        'preco': None if sob_consulta else _valor_reais(request.POST.get('preco')),
        'preco_sob_consulta': sob_consulta,
        'preco_referencia': ' '.join((request.POST.get('preco_referencia') or '').split())[:200],
        'frete': _valor_reais(request.POST.get('frete')),
        'tempo_entrega': (request.POST.get('tempo_entrega') or '').strip()[:120],
        'categoria': padronizar_categoria(request.POST.get('categoria')),
    }


# Categoria (25/11/2026): o mesmo jeito do gasto nos cartões — um select com as que já existem e
# "+ Criar nova". Grafias do mesmo nome ("Manutenção", "manutencao ") viram uma, com a mais usada,
# e a digitada que já existe com outra grafia é gravada com a de sempre.
def _chave_categoria(texto):
    import unicodedata
    texto = unicodedata.normalize('NFKD', str(texto or ''))
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).lower()
    return re.sub(r'[^0-9a-z]', '', texto)


def categorias_existentes():
    """{chave: grafia} das categorias dos fornecedores ativos."""
    from django.db.models import Count
    contagem = {}
    for nome, n in (Supplier.objects.filter(is_active=True).exclude(categoria='')
                    .values_list('categoria').annotate(n=Count('id'))):
        nome = ' '.join(nome.split())
        if nome:
            contagem[nome] = contagem.get(nome, 0) + n
    por_chave = {}
    for nome, n in contagem.items():
        chave = _chave_categoria(nome)
        if chave:
            por_chave.setdefault(chave, []).append((n, not nome.isupper(), nome))
    return {chave: max(grafias)[2] for chave, grafias in por_chave.items()}


def padronizar_categoria(texto):
    texto = ' '.join(str(texto or '').split())[:120]
    if not texto:
        return ''
    return categorias_existentes().get(_chave_categoria(texto), texto)


def lista_de_categorias():
    return sorted(categorias_existentes().values(), key=_chave_categoria)


def _valores_do_form(supplier=None, post=None):
    """O que o formulário mostra nos campos de categoria, preço, documento e itens
    (cadastro novo, volta com erro/aviso ou edição)."""
    if post is not None:
        return {'categoria': post.get('categoria', ''), 'preco_tipo': post.get('preco_tipo') or 'fixo',
                'preco': post.get('preco', ''), 'preco_referencia': post.get('preco_referencia', ''),
                'frete': post.get('frete', ''), 'tempo_entrega': post.get('tempo_entrega', ''),
                'documento': post.get('cnpj', ''), 'itens': _itens_brutos(post)}
    if supplier is not None:
        fmt = lambda v: '' if v is None else f'{v:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
        return {'categoria': supplier.categoria, 'preco_tipo': 'consulta' if supplier.preco_sob_consulta else 'fixo',
                'preco': fmt(supplier.preco), 'preco_referencia': supplier.preco_referencia,
                'frete': fmt(supplier.frete), 'tempo_entrega': supplier.tempo_entrega,
                'documento': supplier.documento_formatado,
                'itens': [{'nome': i.nome, 'preco': fmt(i.preco), 'observacao': i.observacao}
                          for i in supplier.itens.all()]}
    return {'preco_tipo': 'fixo', 'itens': []}


# Itens que o fornecedor vende (09/12/2026): vêm do formulário em listas paralelas
# (item_nome / item_preco / item_obs), uma linha por item; linha sem nome é ignorada.
MAX_ITENS = 200


def _itens_brutos(post):
    nomes, precos, obs = post.getlist('item_nome'), post.getlist('item_preco'), post.getlist('item_obs')
    linhas = []
    for i, nome in enumerate(nomes[:MAX_ITENS]):
        linhas.append({'nome': nome, 'preco': precos[i] if i < len(precos) else '',
                       'observacao': obs[i] if i < len(obs) else ''})
    return linhas


def _itens_validos(post):
    """[{nome, preco, observacao}] já limpos; nome repetido (sem diferenciar acento/caixa) entra uma vez.
    Preço ruim levanta ValueError com o nome do item."""
    itens, vistos = [], set()
    for linha in _itens_brutos(post):
        nome = ' '.join((linha['nome'] or '').split())[:150]
        if not nome:
            continue
        chave = _chave_categoria(nome) or nome.lower()
        if chave in vistos:
            continue
        vistos.add(chave)
        try:
            preco = _valor_reais(linha['preco'])
        except ValueError as e:
            raise ValueError(f'Item "{nome}": {e}')
        itens.append({'nome': nome, 'preco': preco,
                      'observacao': ' '.join((linha['observacao'] or '').split())[:200]})
    return itens


def _gravar_itens(supplier, itens):
    """Troca a lista de itens do fornecedor pela do formulário."""
    supplier.itens.all().delete()
    ItemFornecedor.objects.bulk_create([ItemFornecedor(fornecedor=supplier, ordem=n, **item)
                                        for n, item in enumerate(itens)])


# CPF/CNPJ repetido (09/12/2026): se outro fornecedor ativo já usa o documento, a tela avisa com o
# nome dele e só grava com a confirmação ("Lançar mesmo assim" põe os dígitos do documento no campo
# oculto documento_repetido_ok; trocar o documento depois exige confirmar de novo). Na edição, só
# pergunta se o documento mudou: o repetido que já foi aceito não volta a pedir confirmação.
def _mesmo_documento(supplier):
    digitos = so_digitos(supplier.cnpj)
    if not digitos:
        return Supplier.objects.none()
    qs = Supplier.objects.filter(is_active=True, cnpj__in={digitos, formatar_documento(digitos)})
    if supplier.pk:
        qs = qs.exclude(pk=supplier.pk)
    return qs.order_by('name')


def _repetidos(supplier, post):
    """Fornecedores ativos com o mesmo documento que ainda precisam de confirmação ([] = pode gravar)."""
    if not supplier.documento_mudou:
        return []
    if so_digitos(post.get('documento_repetido_ok')) == so_digitos(supplier.cnpj):
        return []
    return list(_mesmo_documento(supplier))


def _mensagens_de_erro(erro):
    if isinstance(erro, ValidationError) and hasattr(erro, 'message_dict'):
        rotulos = {'cnpj': 'CPF/CNPJ', 'name': 'Nome', 'contact': 'Contato', 'area_of_operation': 'Onde atua',
                   'services': 'Descrição'}
        return [m if campo not in rotulos or 'CPF' in m or 'CNPJ' in m else f'{rotulos[campo]}: {m}'
                for campo, msgs in erro.message_dict.items() for m in msgs]
    if isinstance(erro, ValidationError):
        return list(erro.messages)
    return [str(erro)]


def _salvar(request, supplier, template, contexto):
    """Valida, confere o documento repetido e grava fornecedor + itens. Devolve a resposta."""
    try:
        itens = _itens_validos(request.POST)
        supplier.full_clean()
        repetidos = _repetidos(supplier, request.POST)
        if repetidos:
            return render(request, template, dict(
                contexto, v=_valores_do_form(post=request.POST), categorias=lista_de_categorias(),
                repetidos=repetidos, documento_repetido=so_digitos(supplier.cnpj),
                documento_repetido_fmt=supplier.documento_formatado))
        with transaction.atomic():
            supplier.save()
            _gravar_itens(supplier, itens)
    except (ValidationError, ValueError) as e:
        for m in _mensagens_de_erro(e):
            messages.error(request, m)
        return render(request, template, dict(contexto, v=_valores_do_form(post=request.POST),
                                              categorias=lista_de_categorias()))
    return None


@login_required
def supplier_create(request):
    """Criar novo fornecedor"""
    if not user_can_manage_suppliers(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('home')
    
    if request.method == 'POST':
        try:
            supplier = Supplier(
                name=request.POST.get('name'),
                cnpj=request.POST.get('cnpj'),
                contact=request.POST.get('contact'),
                area_of_operation=request.POST.get('area_of_operation'),
                services=request.POST.get('services'),
                created_by=request.user,
                **_condicoes(request),
            )
            resposta = _salvar(request, supplier, 'suppliers/supplier_create.html', {'form_data': request.POST})
            if resposta is not None:
                return resposta

            messages.success(request, f'Fornecedor "{supplier.name}" criado com sucesso!')
            return redirect('suppliers:supplier_detail', pk=supplier.pk)
        
        except Exception as e:
            messages.error(request, f'Erro ao criar fornecedor: {str(e)}')
            # Preservar dados do formulário
            context = {
                'form_data': request.POST, 'v': _valores_do_form(post=request.POST),
                'categorias': lista_de_categorias(),
            }
            return render(request, 'suppliers/supplier_create.html', context)
    
    return render(request, 'suppliers/supplier_create.html', {'v': _valores_do_form(),
                                                              'categorias': lista_de_categorias()})


@login_required
def supplier_edit(request, pk):
    """Editar fornecedor existente"""
    if not user_can_manage_suppliers(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('home')
    
    supplier = get_object_or_404(Supplier, pk=pk, is_active=True)
    
    if request.method == 'POST':
        try:
            supplier.name = request.POST.get('name')
            supplier.cnpj = request.POST.get('cnpj')
            supplier.contact = request.POST.get('contact')
            supplier.area_of_operation = request.POST.get('area_of_operation')
            supplier.services = request.POST.get('services')
            for campo, valor in _condicoes(request).items():
                setattr(supplier, campo, valor)

            resposta = _salvar(request, supplier, 'suppliers/supplier_edit.html', {'supplier': supplier})
            if resposta is not None:
                return resposta

            messages.success(request, f'Fornecedor "{supplier.name}" atualizado com sucesso!')
            return redirect('suppliers:supplier_detail', pk=supplier.pk)
        
        except Exception as e:
            messages.error(request, f'Erro ao atualizar fornecedor: {str(e)}')
            return render(request, 'suppliers/supplier_edit.html', {
                'supplier': supplier, 'v': _valores_do_form(post=request.POST), 'categorias': lista_de_categorias()})
    
    context = {
        'supplier': supplier, 'v': _valores_do_form(supplier), 'categorias': lista_de_categorias(),
    }
    
    return render(request, 'suppliers/supplier_edit.html', context)


@login_required
def supplier_delete(request, pk):
    """Desativar fornecedor (soft delete)"""
    if not user_can_manage_suppliers(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('home')
    
    supplier = get_object_or_404(Supplier, pk=pk, is_active=True)
    
    if request.method == 'POST':
        supplier.is_active = False
        supplier.save()
        
        messages.success(request, f'Fornecedor "{supplier.name}" removido com sucesso!')
        return redirect('suppliers:supplier_list')
    
    context = {
        'supplier': supplier
    }
    
    return render(request, 'suppliers/supplier_delete.html', context)