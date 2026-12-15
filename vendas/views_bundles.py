"""Aba Bundle de /vendas/ (14/12/2026): o SUPERADMIN importa a imagem, confere, põe a vigência e publica.

A regra mora em vendas/bundles.py; aqui ficam as telas e as rotas (todas só do SUPERADMIN, menos a sugestão da
venda, que é de quem lança).
"""
import json
import logging
import mimetypes
from datetime import date

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import bundles, slv
from .models import BundleCampanha, ItemPreco
from .permissions import pode, so_superadmin

logger = logging.getLogger(__name__)

IMAGENS = ('image/jpeg', 'image/png', 'image/webp')
TAMANHO_MAXIMO = 12 * 1024 * 1024
POR_VEZ = 8


def _json(request):
    try:
        return json.loads(request.body or b'{}')
    except (ValueError, UnicodeDecodeError):
        return {}


def _data(valor):
    try:
        return date.fromisoformat(str(valor or '')[:10])
    except ValueError:
        return None


def _resumo(c):
    dados = c.dados or {}
    return {'grupos': len(dados.get('grupos') or []), 'ofertas': len(dados.get('ofertas') or []),
            'vendidos': c.itens_vendidos.count()}


def _registrar(c, usuario, mudancas):
    slv.registrar_alteracoes('BUNDLE', c, mudancas, usuario, rotulo=f'Bundle #{c.pk} — {c.titulo}')


@login_required
@so_superadmin
def lista(request):
    campanhas = list(BundleCampanha.objects.select_related('criado_por').order_by('-criado_em')[:200])
    for c in campanhas:
        c.resumo = _resumo(c)
    return render(request, 'vendas/bundles.html', {
        'aba': 'bundles', 'campanhas': campanhas,
        'valendo': sum(1 for c in campanhas if c.vigente),
        'ia_ligada': bool(getattr(settings, 'OPENAI_API_KEY', '')),
    })


@login_required
@require_POST
@so_superadmin
def importar(request):
    """Cada imagem vira uma campanha em conferência — lida pela IA quando der, senão em branco para montar à mão."""
    arquivos = request.FILES.getlist('imagens')
    if not arquivos and request.POST.get('manual'):
        c = BundleCampanha.objects.create(titulo='Bundle novo', criado_por=request.user, atualizado_por=request.user,
                                          dados={'grupos': [], 'ofertas': []})
        _registrar(c, request.user, [('criado', 'Criado', '', 'montado à mão')])
        return redirect('vendas:bundle_conferir', pk=c.pk)
    if not arquivos:
        messages.error(request, 'Escolha a imagem da campanha.')
        return redirect('vendas:bundles')
    criadas, recusadas = [], []
    for arquivo in arquivos[:POR_VEZ]:
        mime = (arquivo.content_type or mimetypes.guess_type(arquivo.name)[0] or '').lower()
        if mime not in IMAGENS:
            recusadas.append(f'{arquivo.name}: envie JPG, PNG ou WEBP')
            continue
        if arquivo.size > TAMANHO_MAXIMO:
            recusadas.append(f'{arquivo.name}: passa de 12 MB')
            continue
        conteudo = arquivo.read()
        arquivo.seek(0)
        aviso, lido, dados = '', False, {'grupos': [], 'ofertas': []}
        titulo, marca, fim = arquivo.name.rsplit('.', 1)[0][:120], '', None
        try:
            leitura = bundles.ler_imagem(conteudo, mime)
            dados = bundles.ligar({'grupos': leitura['grupos'], 'ofertas': leitura['ofertas']})
            titulo = leitura['titulo'] or titulo
            marca = leitura['marca']
            fim = _data(leitura['vigencia_ate'])
            lido = True
        except ValueError as exc:
            aviso = str(exc)[:300]
        except Exception as exc:  # noqa: BLE001 — a imagem fica guardada para montar à mão
            logger.exception('Bundle: falha ao ler %s', arquivo.name)
            aviso = f'A leitura falhou ({str(exc)[:200]}). Monte a campanha à mão.'
        c = BundleCampanha(titulo=titulo, marca=marca, fim=fim, dados=dados, lido_por_ia=lido, aviso_leitura=aviso,
                           criado_por=request.user, atualizado_por=request.user)
        c.imagem.save(arquivo.name[-90:], arquivo, save=False)
        c.save()
        _registrar(c, request.user, [('criado', 'Criado', '', 'imagem lida pela IA' if lido else 'imagem sem leitura')])
        criadas.append(c)
    if len(arquivos) > POR_VEZ:
        recusadas.append(f'só {POR_VEZ} imagens por vez — envie as outras depois')
    for r in recusadas:
        messages.error(request, r)
    if len(criadas) == 1:
        return redirect('vendas:bundle_conferir', pk=criadas[0].pk)
    if criadas:
        messages.success(request, f'{len(criadas)} campanhas lidas — confira cada uma antes de publicar.')
    return redirect('vendas:bundles')


@login_required
@so_superadmin
def conferir(request, pk):
    c = get_object_or_404(BundleCampanha, pk=pk)
    return render(request, 'vendas/bundle_conferir.html', {
        'aba': 'bundles', 'c': c, 'dados_json': json.dumps(c.dados or {'grupos': [], 'ofertas': []}),
        'pendencias': bundles.pendencias(c) if c.status != BundleCampanha.ENCERRADA else [],
        'vendidos': c.itens_vendidos.count(),
    })


@login_required
@require_POST
@so_superadmin
def salvar(request, pk):
    """Guarda a conferência. ``acao``: salvar (fica como está), publicar ou voltar para conferência."""
    c = get_object_or_404(BundleCampanha, pk=pk)
    corpo = _json(request)
    antes = {'titulo': c.titulo, 'marca': c.marca, 'inicio': c.inicio, 'fim': c.fim, 'status': c.get_status_display(),
             'dados': json.dumps(c.dados or {}, sort_keys=True, ensure_ascii=False)}
    titulo = str(corpo.get('titulo') or '').strip()[:120]
    if not titulo:
        return JsonResponse({'ok': False, 'erros': ['Dê um título para o bundle.']}, status=400)
    c.titulo = titulo
    c.marca = str(corpo.get('marca') or '').strip()[:60]
    if 'inicio' in corpo:
        c.inicio = _data(corpo.get('inicio')) or c.inicio
    if 'fim' in corpo:
        c.fim = _data(corpo.get('fim'))
    if 'dados' in corpo:
        c.dados = bundles.limpar_dados(corpo.get('dados'))
    acao = corpo.get('acao') or 'salvar'
    if acao == 'publicar':
        faltas = bundles.pendencias(c)
        if faltas:
            return JsonResponse({'ok': False, 'erros': faltas}, status=400)
        c.status = BundleCampanha.PUBLICADA
    elif acao == 'rascunho':
        c.status = BundleCampanha.RASCUNHO
    elif acao == 'encerrar':
        c.status = BundleCampanha.ENCERRADA
    elif c.status == BundleCampanha.PUBLICADA:
        faltas = bundles.pendencias(c)
        if faltas:     # publicada não volta a valer pela metade
            return JsonResponse({'ok': False, 'erros': faltas}, status=400)
    c.atualizado_por = request.user
    with transaction.atomic():
        c.save()
        depois = {'titulo': c.titulo, 'marca': c.marca, 'inicio': c.inicio, 'fim': c.fim,
                  'status': c.get_status_display(), 'dados': json.dumps(c.dados or {}, sort_keys=True, ensure_ascii=False)}
        rotulos = {'titulo': 'Título', 'marca': 'Marca', 'inicio': 'Vale a partir de', 'fim': 'Vale até',
                   'status': 'Situação', 'dados': 'Aparelhos, acessórios e preços'}
        _registrar(c, request.user, [(k, rotulos[k], '(antes)' if k == 'dados' and antes[k] != depois[k] else antes[k],
                                      '(conferência alterada)' if k == 'dados' and antes[k] != depois[k] else depois[k])
                                     for k in rotulos])
    return JsonResponse({'ok': True, 'status': c.status, 'situacao': c.situacao, 'dados': c.dados,
                         'pendencias': bundles.pendencias(c)})


@login_required
@require_POST
@so_superadmin
def religar(request, pk):
    """Liga de novo os nomes (grupos e ofertas) à tabela de preços — não salva; a tela decide."""
    get_object_or_404(BundleCampanha, pk=pk)
    corpo = _json(request)
    dados = bundles.limpar_dados(corpo.get('dados'))
    so_vazios = bool(corpo.get('so_vazios'))
    ligado = bundles.ligar(json.loads(json.dumps(dados)))
    if so_vazios:
        for bloco in ('grupos', 'ofertas'):
            for original, novo in zip(dados[bloco], ligado[bloco]):
                if original.get('itens'):
                    novo['itens'] = original['itens']
    return JsonResponse({'ok': True, 'dados': ligado})


@login_required
@require_POST
@so_superadmin
def excluir(request, pk):
    c = get_object_or_404(BundleCampanha, pk=pk)
    if c.itens_vendidos.exists():
        messages.error(request, 'Este bundle já saiu em venda: encerre em vez de excluir (o histórico das vendas fica).')
        return redirect('vendas:bundle_conferir', pk=c.pk)
    _registrar(c, request.user, [('excluido', 'Excluído', c.titulo, '')])
    if c.imagem:
        try:
            c.imagem.delete(save=False)
        except Exception:  # noqa: BLE001 — a campanha sai mesmo que o arquivo não
            logger.warning('Bundle: não apagou a imagem de #%s', c.pk)
    c.delete()
    messages.success(request, 'Bundle excluído.')
    return redirect('vendas:bundles')


@login_required
@so_superadmin
def produtos(request):
    """Busca de produtos para a conferência: ``tipo=aparelho`` (smartphones) ou ``acessorio`` (o resto, sem capa)."""
    from .busca import buscar
    q = (request.GET.get('q') or '').strip()
    if len(q) < 2:
        return JsonResponse({'results': []})
    achados = buscar(q, limite=40)
    por_id = ItemPreco.objects.in_bulk(achados)
    tipo = request.GET.get('tipo')
    saida = []
    for i in achados:
        it = por_id.get(i)
        if it is None or not it.ativo:
            continue
        e_aparelho = str((it.extra or {}).get('CATEGORIA') or '').strip().lower() == 'smartphone'
        if (tipo == 'aparelho') != e_aparelho:
            continue
        saida.append({'id': it.id, 'nome': it.nome, 'valor': str(it.valor) if it.valor is not None else ''})
    return JsonResponse({'results': saida[:20]})


@login_required
def sugestoes(request):
    """Na venda: os bundles valendo para os aparelhos do carrinho (``ids`` = ids da tabela, um por aparelho)."""
    if not pode(request.user, 'modulo.ver'):
        return JsonResponse({'results': {}}, status=403)
    from .views import item_json
    ids = [int(i) for i in (request.GET.get('ids') or '').split(',') if i.strip().isdigit()][:30]
    principais = list(ItemPreco.objects.filter(pk__in=set(ids)))
    if not principais:
        return JsonResponse({'results': {}})
    por_principal = bundles.sugestoes(principais)
    com_serial = slv.categorias_com_serial()
    produtos_json = {}
    for linhas in por_principal.values():
        for s in linhas:
            produtos_json.setdefault(s['preco_id'], None)
    for it in ItemPreco.objects.filter(pk__in=produtos_json):
        produtos_json[it.id] = item_json(it, request.GET.get('segmentacao', ''), '', '', com_serial)
    resultado = {}
    for pid, linhas in por_principal.items():
        resultado[str(pid)] = [dict(s, produto=produtos_json.get(s['preco_id'])) for s in linhas
                               if produtos_json.get(s['preco_id'])]
    return JsonResponse({'results': resultado, 'hoje': timezone.localdate().isoformat()})
