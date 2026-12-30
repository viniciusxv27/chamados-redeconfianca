"""PIS/Cofins · várias notas da SEFAZ de uma vez (14/12/2026).

"Coloque para conseguir selecionar vários, e lançar vários de uma vez": a pessoa marca as notas na aba "Notas no CNPJ"
e lança todas juntas. Cada nota entra com o que é dela (competência, número, valor, fornecedor e o XML como arquivo),
do mesmo jeito do "Lançar" de uma só. A tela manda em pedaços (``MAXIMO`` por pedido): o fornecedor novo é consultado
na Receita e o XML sobe para o storage, e 200 notas num pedido só prenderiam o servidor. Cada nota é uma transação:
a que não puder entrar volta com o motivo e as outras seguem.
"""
import logging
from datetime import date

from django.contrib.auth.decorators import login_required
from django.core.files.base import ContentFile
from django.db import transaction
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from . import nota_fiscal
from .models import DocumentoPisCofins, NotaRecebida
from .permissions import lojas
from .views_notas import _pode_lancar_titulos, _registrar
from .views_piscofins import _competencia, _liberado, fornecedor_do_cnpj, numeros_da_despesa

logger = logging.getLogger(__name__)

MAXIMO = 10


class NaoEntra(Exception):
    """A nota não pode ser lançada; a mensagem é o motivo que a pessoa lê."""


def _erro(texto, status=400):
    return JsonResponse({'ok': False, 'erro': texto}, status=status)


def _emissao(nota):
    return timezone.localtime(nota.emissao).date() if nota.emissao else None


def _competencia_da_nota(nota, escolhida):
    """A escolhida para todas ou, sem ela, a da própria nota (NFS-e: a do serviço; NF-e: o mês da emissão)."""
    if escolhida:
        return escolhida
    base = nota.competencia or _emissao(nota)
    if base is None:
        raise NaoEntra('a nota não traz data de emissão: lance sozinha, escolhendo a competência')
    return base.replace(day=1)


def _ler_conta(request, loja):
    """As opções de conta a pagar, iguais para todas. ``None`` = não é para gerar. Levanta ``NaoEntra``."""
    if request.POST.get('gerar_titulos') != '1':
        return None
    if not _pode_lancar_titulos(request.user):
        raise NaoEntra('Lançar contas a pagar no Financeiro não está liberado para o seu usuário.')
    from financeiro.models import PlanoConta, Titulo
    from financeiro.permissoes import ve_loja
    if loja is not None and not ve_loja(request.user, loja.id):
        raise NaoEntra('Conta a pagar: esta loja não está liberada para o seu usuário.')
    plano = request.POST.get('plano') or ''
    plano = PlanoConta.objects.filter(pk=plano, ativa=True, analitica=True, tipo='DESPESA').first() if plano.isdigit() else None
    if plano is None:
        raise NaoEntra('Conta a pagar: escolha o plano de contas, é ele que classifica a despesa.')
    forma = request.POST.get('forma') or ''
    if forma not in dict(Titulo.FORMAS):
        raise NaoEntra('Conta a pagar: escolha a forma de pagamento.')
    try:
        vencimento = parse_date(request.POST.get('vencimento') or '')
    except ValueError:
        vencimento = None
    if vencimento is None:
        raise NaoEntra('Conta a pagar: informe o vencimento das notas que não trazem parcelas.')
    return {'plano': plano, 'forma': forma, 'vencimento': vencimento}


def _parcelas(nota, conta):
    """As duplicatas da NF-e; sem elas, uma parcela só no vencimento informado."""
    if nota.tipo_documento == 'NFE' and nota.xml_completo:
        dados = nota_fiscal.ler_nfe(nota.xml_completo) or {}
        dup = [(d['vencimento'], d['valor']) for d in dados.get('duplicatas') or [] if d['vencimento'] and d['valor']]
        if dup:
            return dup
    return [(conta['vencimento'], nota.valor_liquido or nota.valor)]


def _lancar(request, pk, escolhida, loja, conta):
    """Lança uma nota. Devolve a nota, a competência e as contas a pagar que nasceram."""
    nota = NotaRecebida.objects.filter(pk=pk).first()
    if nota is None:
        raise NaoEntra('nota não encontrada')
    # Fora da transação: a consulta à Receita pode demorar.
    if nota.situacao != 'AUTORIZADA':
        raise NaoEntra(f'a nota está {nota.get_situacao_display().lower()}')
    if nota.documento_id:
        raise NaoEntra('já estava lançada')
    if nota.valor <= 0:
        raise NaoEntra('a nota está sem valor')
    hoje = timezone.localdate()
    competencia = _competencia_da_nota(nota, escolhida)
    if competencia > date(hoje.year, hoje.month, 1):
        raise NaoEntra(f'a competência {competencia:%m/%Y} ainda não começou')
    fornecedor, erro = fornecedor_do_cnpj(nota.emitente_cnpj, nota.emitente_nome)
    if erro:
        raise NaoEntra(erro)
    titulos = []
    with transaction.atomic():
        # Dois cliques (ou duas pessoas) na mesma nota: o segundo espera e encontra a nota já lançada.
        nota = NotaRecebida.objects.select_for_update().get(pk=pk)
        if nota.documento_id:
            raise NaoEntra('já estava lançada')
        if conta and nota.titulos.exclude(status='CANCELADO').exists():
            raise NaoEntra('já tem conta a pagar no Financeiro')
        numero = (nota.numero or '').strip()
        if numero:
            repetido = DocumentoPisCofins.objects.filter(
                fornecedor=fornecedor, tipo='NF', numero__regex=rf'^0*{numero.lstrip("0") or "0"}$').first() \
                if numero.isdigit() else \
                DocumentoPisCofins.objects.filter(fornecedor=fornecedor, tipo='NF', numero__iexact=numero).first()
            if repetido:
                raise NaoEntra(f'nº {numero} deste fornecedor já foi lançado em {repetido.competencia:%m/%Y} (R$ {repetido.valor})')
        prefixo = 'NFSe' if nota.tipo_documento == 'NFSE' else 'NFe'
        arquivo = ContentFile((nota.xml_completo or nota.xml_resumo).encode('utf-8'), name=f'{prefixo}{nota.chave}.xml')
        documento = DocumentoPisCofins(
            tipo='NF', competencia=competencia, fornecedor=fornecedor, valor=nota.valor, numero=numero[:60],
            data_documento=_emissao(nota), loja=loja, descricao=nota.descricao[:255], registrado_por=request.user,
            nome_arquivo=arquivo.name)
        documento.arquivo = arquivo
        documento.save()
        nota.documento, nota.ignorada = documento, False
        nota.save(update_fields=['documento', 'ignorada', 'atualizada_em'])
        if conta:
            from financeiro import servicos
            from financeiro.models import Titulo
            parcelas = _parcelas(nota, conta)
            titulos = servicos.criar_titulos(
                {'tipo': 'PAGAR', 'descricao': f'NF {numero} — {fornecedor.razao_social}'[:200],
                 'pessoa_nome': fornecedor.razao_social[:200], 'pessoa_documento': fornecedor.cnpj,
                 'numero_documento': numero, 'emissao': documento.data_documento or hoje, 'vencimento': parcelas[0][0],
                 'competencia': competencia, 'valor': sum(v for _d, v in parcelas), 'plano': conta['plano'], 'loja': loja,
                 'forma': conta['forma'], 'origem': 'NFE', 'nota': nota},
                usuario=request.user, request=request,
                vencimentos=[d for d, _v in parcelas], valores=[v for _d, v in parcelas])
            Titulo.objects.filter(pk__in=[t.pk for t in titulos]).update(
                anexo=documento.arquivo.name, anexo_nome=documento.nome_arquivo[:255])
        _registrar(request, 'CRIAR', f'Lançou no PIS/Cofins, em lote, a NF {numero} de {fornecedor.razao_social}'
                   + (f' e gerou {len(titulos)} conta(s) a pagar' if titulos else ''), obj=documento, valor=nota.valor)
    return nota, competencia, titulos


def _ids(request):
    return [int(i) for i in dict.fromkeys(request.POST.getlist('notas')) if i.isdigit()]


@login_required
@_liberado
@require_POST
def lancar_varias(request):
    """Lança até ``MAXIMO`` notas e responde, nota a nota, o que entrou e o que não (e por quê)."""
    ids = _ids(request)
    if not ids:
        return _erro('Selecione ao menos uma nota.')
    if len(ids) > MAXIMO:
        return _erro(f'Mande até {MAXIMO} notas por vez.')
    escolhida = None
    if request.POST.get('competencia'):
        escolhida = _competencia(request.POST['competencia'])
        hoje = timezone.localdate()
        if escolhida is None or escolhida > date(hoje.year, hoje.month, 1):
            return _erro('Informe um mês de competência que já começou.')
    loja = request.POST.get('loja') or ''
    if loja:
        loja = lojas().filter(pk=loja).first() if loja.isdigit() else None
        if loja is None:
            return _erro('Escolha uma loja da lista.')
    loja = loja or None
    try:
        conta = _ler_conta(request, loja)
    except NaoEntra as exc:
        return _erro(str(exc))
    resultados = []
    for pk in ids:
        try:
            nota, competencia, titulos = _lancar(request, pk, escolhida, loja, conta)
            resultados.append({'id': pk, 'ok': True, 'competencia': f'{competencia:%m/%Y}', 'titulos': len(titulos),
                               'despesa': numeros_da_despesa(titulos), 'valor': str(nota.valor)})
        except NaoEntra as exc:
            resultados.append({'id': pk, 'ok': False, 'motivo': str(exc)})
        except Exception:  # noqa: BLE001 — uma nota com problema não pode travar as outras
            logger.exception('Lançar em lote: nota %s', pk)
            resultados.append({'id': pk, 'ok': False, 'motivo': 'erro ao lançar — tente esta nota sozinha'})
    return JsonResponse({'ok': True, 'resultados': resultados})


@login_required
@_liberado
@require_POST
def fora_varias(request):
    """Marca as notas escolhidas como fora do PIS/Cofins (só as que ainda estão a lançar)."""
    ids = _ids(request)
    if not ids:
        return _erro('Selecione ao menos uma nota.')
    n = NotaRecebida.objects.filter(pk__in=ids, documento__isnull=True, ignorada=False).update(
        ignorada=True, ignorada_por=request.user, atualizada_em=timezone.now())
    _registrar(request, 'EDITAR', f'Marcou {n} nota(s) como fora do PIS/Cofins, em lote')
    return JsonResponse({'ok': True, 'marcadas': n})
