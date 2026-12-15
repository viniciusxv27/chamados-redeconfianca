import datetime
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from core.middleware import log_action
from users.models import User

from . import categorias as cat
from . import guia_word
from .models import EXAMES_PADRAO, ClinicaConveniada, GuiaExameAdmissional
from .permissoes import pode_editar_clinicas, pode_emitir_guia, pode_gerir_categorias
from .servicos import (CAMPOS_COLABORADOR, CAMPOS_EMPRESA, CAMPOS_PROFISSIONAIS, TODOS_OS_CAMPOS,
                       dados_da_clinica, dados_da_emissao, dados_do_colaborador, gerar_pdf, sugerir_clinica)


def _ip(request):
    return (request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip()
            or request.META.get('REMOTE_ADDR') or None)


# ---------------------------------------------------------------- categorias do cadastro

def _sem_permissao_json():
    return JsonResponse({'ok': False, 'erro': 'Só SUPERADMIN e ADMINISTRAÇÃO editam ou excluem estas opções.'},
                        status=403)


@login_required
def categorias_lista_view(request, tipo):
    if not request.user.can_manage_users():
        return _sem_permissao_json()
    try:
        itens = cat.listar(tipo)
    except cat.ErroCategoria as e:
        return JsonResponse({'ok': False, 'erro': str(e)}, status=400)
    return JsonResponse({'ok': True, 'itens': itens, 'pode_editar': pode_gerir_categorias(request.user),
                         'rotulo': cat.CAMPOS[tipo]['rotulo']})


@login_required
@require_POST
def categoria_renomear_view(request, tipo):
    if not pode_gerir_categorias(request.user):
        return _sem_permissao_json()
    k, nome = request.POST.get('chave', ''), request.POST.get('nome', '')
    try:
        antigo = next((i['nome'] for i in cat.listar(tipo) if i['chave'] == k), k)
        novo, n = cat.renomear(tipo, k, nome, request.user, _ip(request))
    except cat.ErroCategoria as e:
        return JsonResponse({'ok': False, 'erro': str(e)}, status=400)
    log_action(request.user, 'USER_UPDATE',
               f'{cat.CAMPOS[tipo]["rotulo"]} renomeada: "{antigo}" → "{novo}" ({n} cadastro(s))', request)
    return JsonResponse({'ok': True, 'nome': novo, 'alterados': n, 'itens': cat.listar(tipo)})


@login_required
@require_POST
def categoria_excluir_view(request, tipo):
    if not pode_gerir_categorias(request.user):
        return _sem_permissao_json()
    k = request.POST.get('chave', '')
    acao, destino = request.POST.get('acao', ''), request.POST.get('destino', '')
    try:
        nome = next((i['nome'] for i in cat.listar(tipo) if i['chave'] == k), k)
        n = cat.excluir(tipo, k, acao, request.user, destino=destino, ip=_ip(request))
    except cat.ErroCategoria as e:
        return JsonResponse({'ok': False, 'erro': str(e)}, status=400)
    detalhe = (f'movidos para "{cat.limpo(destino)}"' if acao == 'mover'
               else 'campo limpo' if acao == 'limpar' else 'só deixou de ser sugerida')
    log_action(request.user, 'USER_UPDATE',
               f'{cat.CAMPOS[tipo]["rotulo"]} excluída: "{nome}" ({n} cadastro(s), {detalhe})', request)
    return JsonResponse({'ok': True, 'alterados': n, 'itens': cat.listar(tipo)})


# ---------------------------------------------------------------- guia do exame admissional

def _clinicas_json(clinicas):
    return {str(c.pk): {**dados_da_clinica(c), 'cidade': c.cidade} for c in clinicas}


def _outra_empresa(colaborador):
    """O cadastro aponta outra empresa que não a Mastercel, que está fixa nos modelos do convênio."""
    digitos = ''.join(x for x in colaborador.branch_cnpj or '' if x.isdigit())
    return bool(digitos and digitos[:8] != '39410478')


def cadastro_permite_guia(colaborador):
    """Com pré-cadastro, só depois de aprovado; quem foi cadastrado direto na gestão não tem o que esperar."""
    return colaborador.pre_registration_status in (User.PRE_REG_APPROVED, User.PRE_REG_NONE)


def contexto_da_guia(request, colaborador, clinicas=None, form=None, erros=()):
    """O que ``admissional/_guia_form.html`` precisa: a tela da guia e o perfil do colaborador usam o mesmo."""
    if clinicas is None:
        clinicas = list(ClinicaConveniada.objects.filter(ativa=True))
    sugerida, motivo = sugerir_clinica(colaborador, clinicas)
    if form is None:
        form = {**dados_do_colaborador(colaborador), **dados_da_clinica(sugerida),
                **dados_da_emissao(request.user, colaborador), 'tipo_exame': 'Admissional',
                'clinica': str(sugerida.pk) if sugerida else '', 'data': '', 'hora': ''}
        if not form['exames']:
            form['exames'] = EXAMES_PADRAO
    rot = dict(TODOS_OS_CAMPOS)
    return {
        'colaborador': colaborador, 'clinicas': clinicas, 'sugerida': sugerida, 'motivo': motivo,
        'form': form, 'erros': erros,
        'campos_word': [(k, r, form.get(k, '')) for k, r, _m in guia_word.CAMPOS],
        'empresa_diferente': _outra_empresa(colaborador), 'cnpj_modelo': guia_word.CNPJ_DO_MODELO,
        'grupos': [('Empresa', 'fa-building', [(k, rot[k], form.get(k, '')) for k, _ in CAMPOS_EMPRESA]),
                   ('Dados pessoais', 'fa-id-card', [(k, rot[k], form.get(k, '')) for k, _ in CAMPOS_COLABORADOR]),
                   ('Dados profissionais', 'fa-briefcase',
                    [(k, rot[k], form.get(k, '')) for k, _ in CAMPOS_PROFISSIONAIS])],
        'clinicas_dados': _clinicas_json(clinicas),
        'guias': list(colaborador.guias_exame_admissional.select_related('emitida_por')[:10]),
        'pode_editar_clinicas': pode_editar_clinicas(request.user),
    }


@login_required
def guia_view(request, user_id):
    if not pode_emitir_guia(request.user):
        messages.error(request, 'Você não tem permissão para emitir a guia de exame admissional.')
        return redirect('dashboard')
    colaborador = get_object_or_404(User.objects.select_related('sector'), pk=user_id)
    if not cadastro_permite_guia(colaborador):
        messages.error(request, f'A guia sai depois que o pré-cadastro de {colaborador.get_full_name()} é aprovado.')
        return redirect('pre_register_user')

    clinicas = list(ClinicaConveniada.objects.filter(ativa=True))
    erros, form = [], None

    if request.method == 'POST':
        valores = {k: (request.POST.get(k) or '').strip()
                   for k in dict.fromkeys([k for k, _ in TODOS_OS_CAMPOS] + [k for k, _r, _m in guia_word.CAMPOS])}
        clinica = next((c for c in clinicas if str(c.pk) == request.POST.get('clinica')), None)
        data_txt, hora_txt = request.POST.get('data', ''), request.POST.get('hora', '')
        data = hora = None
        try:
            data = datetime.date.fromisoformat(data_txt)
        except ValueError:
            erros.append('Informe a data de comparecimento.')
        modelo = clinica.modelo if clinica else ''
        if modelo:   # o modelo já traz a clínica, o tipo de exame e o horário (ordem de chegada)
            valores.update(dados_da_clinica(clinica), tipo_exame='Admissional')
            hora_txt = ''
        if hora_txt:
            try:
                hora = datetime.time.fromisoformat(hora_txt)
            except ValueError:
                erros.append('Hora inválida.')
        if not valores['clinica_nome']:
            erros.append('Escolha (ou digite) a clínica.')
        if not valores['nome']:
            erros.append('O nome do colaborador não pode ficar vazio.')
        if not erros:
            valores.update({'data': data.isoformat(), 'data_br': data.strftime('%d/%m/%Y'),
                            'hora': hora.strftime('%H:%M') if hora else '',
                            'tipo_exame': valores['tipo_exame'] or 'Admissional', 'modelo': modelo})
            guia = GuiaExameAdmissional.objects.create(
                colaborador=colaborador, clinica=clinica, clinica_nome=valores['clinica_nome'][:150],
                data_comparecimento=data, hora_comparecimento=hora, tipo_exame=valores['tipo_exame'][:40],
                dados=valores, emitida_por=request.user)
            log_action(request.user, 'USER_UPDATE',
                       f'Guia de exame admissional {guia.numero} emitida: {colaborador.get_full_name()} — '
                       f'{guia.clinica_nome}, {valores["data_br"]} {valores["hora"]}'.strip(), request)
            return redirect('admissional_guia_pdf', guia_id=guia.pk)
        form = {**valores, 'data': data_txt, 'hora': hora_txt, 'clinica': request.POST.get('clinica', '')}

    return render(request, 'admissional/guia.html', contexto_da_guia(request, colaborador, clinicas, form, erros))


@login_required
def guia_pdf_view(request, guia_id):
    if not pode_emitir_guia(request.user):
        messages.error(request, 'Você não tem permissão para ver a guia de exame admissional.')
        return redirect('dashboard')
    guia = get_object_or_404(GuiaExameAdmissional.objects.select_related('emitida_por'), pk=guia_id)
    if guia.dados.get('modelo'):
        resposta = HttpResponse(guia_word.gerar(guia.dados), content_type=guia_word.CONTENT_TYPE)
        resposta['Content-Disposition'] = f'attachment; filename="{guia_word.nome_do_arquivo(guia.dados)}"'
        return resposta
    pdf = gerar_pdf(guia.dados, numero=guia.numero, emitida_em=guia.emitida_em,
                    emitida_por=guia.emitida_por.get_full_name() if guia.emitida_por else '')
    nome = cat.chave(guia.dados.get('nome', 'colaborador')).replace(' ', '_') or 'colaborador'
    resposta = HttpResponse(pdf, content_type='application/pdf')
    resposta['Content-Disposition'] = f'inline; filename="guia_exame_admissional_{nome}_{guia.numero}.pdf"'
    return resposta


# ---------------------------------------------------------------- clínicas conveniadas

CAMPOS_CLINICA_FORM = ['nome', 'cidade', 'bairros_atendidos', 'endereco', 'telefone', 'horario', 'exames',
                       'observacoes', 'modelo', 'ordem']


@login_required
def clinicas_view(request):
    if not pode_editar_clinicas(request.user):
        messages.error(request, 'Você não tem permissão para editar as clínicas conveniadas.')
        return redirect('dashboard')
    if request.method == 'POST':
        pk = request.POST.get('id')
        clinica = get_object_or_404(ClinicaConveniada, pk=pk) if pk else ClinicaConveniada()
        if request.POST.get('acao') == 'alternar' and clinica.pk:
            clinica.ativa = not clinica.ativa
            clinica.atualizada_por = request.user
            clinica.save(update_fields=['ativa', 'atualizada_por', 'atualizada_em'])
            messages.success(request, f'{clinica.nome} {"reativada" if clinica.ativa else "desativada"}.')
            destino = _local(request.POST.get('next'))
            return redirect(f"{reverse('admissional_clinicas')}?next={quote(destino)}" if destino else 'admissional_clinicas')
        for campo in CAMPOS_CLINICA_FORM:
            valor = (request.POST.get(campo) or '').strip()
            if campo == 'ordem':
                valor = int(valor) if valor.isdigit() else 0
            elif campo == 'modelo' and valor not in guia_word.ROTULOS:
                valor = ''
            setattr(clinica, campo, valor)
        if not clinica.nome or not clinica.cidade:
            messages.error(request, 'A clínica precisa de nome e cidade.')
        else:
            clinica.atualizada_por = request.user
            clinica.save()
            log_action(request.user, 'USER_UPDATE', f'Clínica conveniada salva: {clinica}', request)
            messages.success(request, f'{clinica.nome} salva.')
        destino = _local(request.POST.get('next'))
        return redirect(f"{reverse('admissional_clinicas')}?next={quote(destino)}" if destino else 'admissional_clinicas')
    return render(request, 'admissional/clinicas.html', {
        'clinicas': ClinicaConveniada.objects.all(), 'modelos_guia': guia_word.MODELOS,
        'voltar': _local(request.GET.get('next')) or reverse('pre_register_user'),
    })


def _local(url):
    url = (url or '').strip()
    return url if url.startswith('/') and not url.startswith('//') and '\\' not in url else ''
