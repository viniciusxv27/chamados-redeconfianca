"""Editor do formulário de abertura de cada categoria (13/12/2026).

Quem administra as categorias (/users/manage/categories/, ``can_manage_users``) monta aqui os campos
que aparecem em /tickets/create/: rótulo, tipo, obrigatório (ou "obrigatório só quando"), ajuda,
opções e a ordem. Campo que já tem resposta em chamado não é apagado: sai do formulário (inativo).
"""
import json

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render

from core.middleware import log_action

from . import formularios
from .models import CampoFormulario, Category


def _pode_editar(user):
    return bool(user.is_authenticated and user.can_manage_users())


def _campos_para_tela(categoria):
    campos = list(categoria.campos_formulario.filter(ativo=True).order_by('ordem', 'id'))
    por_chave = {c.chave: c.pk for c in campos}
    lista = []
    for c in campos:
        ref, valores = '', ''
        if '=' in (c.obrigatorio_quando or ''):
            chave, valores = c.obrigatorio_quando.split('=', 1)
            ref = str(por_chave.get(chave.strip(), ''))
        lista.append({'id': c.pk, 'ref': str(c.pk), 'rotulo': c.rotulo, 'tipo': c.tipo, 'obrigatorio': c.obrigatorio,
                      'quando_ref': ref, 'quando_valores': valores if ref else '', 'ajuda': c.ajuda,
                      'opcoes': c.lista_opcoes, 'marcar_opcoes': c.marcar_opcoes, 'chave': c.chave})
    return lista


def _sugestao(categoria):
    """Os campos do modelo pronto (tickets.formularios.MODELOS) ou, sem ele, os lidos da Descrição Padrão."""
    campos = formularios.modelo_da_categoria(categoria.sector.name, categoria.name)
    origem = 'modelo'
    if not campos:
        campos, origem = formularios.sugerir_campos(categoria.default_description), 'descricao'
    usadas, refs = set(), {}
    for i, c in enumerate(campos):
        chave = formularios.gerar_chave(c['rotulo'], usadas)
        usadas.add(chave)
        refs[chave] = f'sug-{i}'
    lista = []
    for i, c in enumerate(campos):
        ref, valores = '', ''
        if '=' in c['obrigatorio_quando']:
            chave, valores = c['obrigatorio_quando'].split('=', 1)
            ref = refs.get(chave.strip(), '')
        lista.append({'id': None, 'ref': f'sug-{i}', 'rotulo': c['rotulo'], 'tipo': c['tipo'],
                      'obrigatorio': c['obrigatorio'], 'quando_ref': ref, 'quando_valores': valores if ref else '',
                      'ajuda': c['ajuda'], 'opcoes': c['opcoes'], 'marcar_opcoes': c['marcar_opcoes']})
    orientacoes = formularios.orientacoes_do_modelo(categoria.default_description, campos) if campos else ''
    return {'campos': lista, 'origem': origem, 'orientacoes': orientacoes}


def _ler_envio(dados):
    """Confere o que veio do editor. Devolve (campos limpos, erros)."""
    erros, limpos = [], []
    campos = dados.get('campos') if isinstance(dados, dict) else None
    if not isinstance(campos, list):
        return [], ['Envio inválido.']
    refs = {str(c.get('ref') or '') for c in campos if isinstance(c, dict)}
    for n, c in enumerate(campos, start=1):
        if not isinstance(c, dict):
            erros.append(f'Campo {n}: inválido.')
            continue
        rotulo = str(c.get('rotulo') or '').strip()
        tipo = str(c.get('tipo') or '')
        opcoes = c.get('opcoes') or []
        if isinstance(opcoes, str):
            opcoes = opcoes.splitlines()
        opcoes = [str(o).strip()[:200] for o in opcoes if str(o).strip()]
        if not rotulo:
            erros.append(f'Campo {n}: dê um rótulo.')
        elif len(rotulo) > 200:
            erros.append(f'Campo {n}: rótulo com mais de 200 caracteres.')
        if tipo not in formularios.TIPOS_VALIDOS:
            erros.append(f'Campo {n} ({rotulo or "sem rótulo"}): tipo inválido.')
        if tipo == 'selecao' and not opcoes:
            erros.append(f'Campo {n} ({rotulo or "sem rótulo"}): a seleção precisa de pelo menos uma opção.')
        quando_ref = str(c.get('quando_ref') or '')
        quando_valores = '|'.join(v.strip() for v in str(c.get('quando_valores') or '').split('|') if v.strip())
        if quando_ref and (quando_ref not in refs or quando_ref == str(c.get('ref') or '')):
            erros.append(f'Campo {n} ({rotulo}): "obrigatório só quando" aponta para um campo que não existe.')
        if quando_ref and not quando_valores:
            erros.append(f'Campo {n} ({rotulo}): diga com qual resposta o campo fica obrigatório.')
        try:
            ident = int(c.get('id')) if c.get('id') not in (None, '') else None
        except (TypeError, ValueError):
            ident = None
        limpos.append({
            'id': ident, 'ref': str(c.get('ref') or ''), 'rotulo': rotulo[:200], 'tipo': tipo,
            'obrigatorio': bool(c.get('obrigatorio')) and not quando_ref, 'quando_ref': quando_ref,
            'quando_valores': quando_valores, 'ajuda': str(c.get('ajuda') or '').strip()[:300],
            'opcoes': opcoes, 'marcar_opcoes': bool(c.get('marcar_opcoes')) and tipo == 'selecao',
        })
    return limpos, erros


@transaction.atomic
def _salvar(categoria, campos, usar, permitir_antigo, orientacoes):
    existentes = {c.pk: c for c in categoria.campos_formulario.all()}
    usadas = {c.chave for c in existentes.values()}
    chave_do_ref, salvos = {}, []
    for c in campos:
        campo = existentes.get(c['id']) if c['id'] else None
        if campo is None:
            chave = formularios.gerar_chave(c['rotulo'], usadas)
            usadas.add(chave)
            campo = CampoFormulario(categoria=categoria, chave=chave)
        chave_do_ref[c['ref']] = campo.chave
        salvos.append((campo, c))
    manter = set()
    for ordem, (campo, c) in enumerate(salvos, start=1):
        campo.rotulo, campo.tipo, campo.obrigatorio = c['rotulo'], c['tipo'], c['obrigatorio']
        campo.ajuda, campo.opcoes, campo.marcar_opcoes = c['ajuda'], '\n'.join(c['opcoes']), c['marcar_opcoes']
        campo.obrigatorio_quando = (f"{chave_do_ref[c['quando_ref']]}={c['quando_valores']}"
                                    if c['quando_ref'] in chave_do_ref else '')
        campo.ordem, campo.ativo = ordem * 10, True
        campo.save()
        manter.add(campo.pk)
    for pk, campo in existentes.items():
        if pk in manter:
            continue
        if campo.respostas.exists():
            if campo.ativo:
                campo.ativo = False
                campo.save(update_fields=['ativo'])
        else:
            campo.delete()
    categoria.usar_formulario = bool(usar and salvos)
    categoria.permitir_modelo_antigo = permitir_antigo
    categoria.orientacoes_formulario = orientacoes
    categoria.save(update_fields=['usar_formulario', 'permitir_modelo_antigo', 'orientacoes_formulario'])
    return len(salvos)


@login_required
def editar_formulario_view(request, category_id):
    if not _pode_editar(request.user):
        messages.error(request, 'Você não tem permissão para acessar esta área.')
        return redirect('dashboard')
    categoria = get_object_or_404(Category.objects.select_related('sector'), pk=category_id)

    if request.method == 'POST':
        try:
            dados = json.loads(request.POST.get('dados') or '{}')
        except ValueError:
            dados = {}
        campos, erros = _ler_envio(dados)
        usar = request.POST.get('usar_formulario') == 'on'
        permitir_antigo = request.POST.get('permitir_modelo_antigo') == 'on'
        orientacoes = (request.POST.get('orientacoes_formulario') or '').strip()[:20000]
        if erros:
            for erro in erros[:6]:
                messages.error(request, erro)
        else:
            n = _salvar(categoria, campos, usar, permitir_antigo, orientacoes)
            if usar and not n:
                messages.warning(request, 'Sem nenhum campo o formulário fica desligado: a categoria segue no texto livre.')
            log_action(request.user, 'CATEGORY_UPDATE',
                       f'Formulário de abertura: {categoria.name} - {categoria.sector.name} ({n} campos)', request)
            messages.success(request, f'Formulário de "{categoria.name}" salvo ({n} campo{"s" if n != 1 else ""}).')
            return redirect('formulario_categoria', category_id=categoria.pk)
        estado = {'campos': [dict(c, id=c['id']) for c in campos], 'usar': usar,
                  'permitir_antigo': permitir_antigo, 'orientacoes': orientacoes}
    else:
        estado = {'campos': _campos_para_tela(categoria), 'usar': categoria.usar_formulario,
                  'permitir_antigo': categoria.permitir_modelo_antigo,
                  'orientacoes': categoria.orientacoes_formulario}

    disciplinar = False
    try:
        from advertencias.servicos import categorias_disciplinares
        disciplinar = categoria.pk in categorias_disciplinares()
    except Exception:  # noqa: BLE001
        pass
    return render(request, 'tickets/formulario_categoria.html', {
        'categoria': categoria,
        'estado': estado,
        'sugestao': _sugestao(categoria),
        'tipos': [{'valor': v, 'nome': n} for v, n in CampoFormulario.TIPOS],
        'disciplinar': disciplinar,
        'respostas': categoria.campos_formulario.filter(respostas__isnull=False).distinct().count(),
    })
