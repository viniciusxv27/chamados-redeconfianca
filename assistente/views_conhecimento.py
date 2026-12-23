"""Telas do conhecimento da Rede (Confi.IA): /assistente/conhecimento/.

Inspiradas no projeto Confi.IA (18/12/2026: "Essa parte de Conhecimento Vivo deve se inspirar nos projeto"):

* **Consultar** abre para todo mundo. O recorte é do servidor: o consultor procura só nas fichas publicadas para ele,
  sem fator; a gestão procura também no acervo (Book, POPs, manual, treinamentos);
* **Revisão**, **Acervo** e **Quem é gestão** são da gestão (SUPERADMIN + AcessoAcervoGestao). Para os outros é 404,
  então nem o ``ler_pagina`` do assistente alcança o acervo por esta porta.

A página de uma ficha abre para o consultor só se a ficha estiver aprovada, para consultor e vigente — é o link que o
assistente cita na resposta.

Desde 21/12/2026 o Book de comissionamento não aparece em lugar nenhum daqui (lista, busca, documento): o assistente
usa o conteúdo sem citar. Fator, remuneração da revenda e extrato só aparecem para o SUPERADMIN que pergunta disso.
Também desde 21/12/2026: o feed de novidades do Conteúdos Vivo / Trade Marketing fica abaixo do chat, e o robô que
as lê tem tela própria (views_robo.py).
"""
import re
from datetime import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import claude_client, conhecimento as con, robo_conteudos
from .comum import Invalido
from .conhecimento_acervo import TAMANHO_MAXIMO
from .conhecimento_busca import conceitos_da_pergunta, tokens
from .models import (AcessoAcervoGestao, ConferenciaVivoLigado, FichaConhecimento as F, FonteConhecimento,
                     TrechoConhecimento, VerificacaoFicha)

ABAS = ('consultar', 'fichas', 'fontes', 'acessos')
ACERVO = '/assistente/conhecimento/?aba=fontes'
CONFIG = '/assistente/conhecimento/configuracoes/#acervo'
SUGESTOES = ['Como identificar uma realta?', 'Quando posso fazer upgrade móvel?', 'Como ativar o combo de SVA?',
             'Quanto tempo esperar no MN?', 'Cliente mudou de endereço, o que eu faço?']
SUGESTOES_GESTAO = ['O que mudou no Conteúdos Vivo esta semana?', 'Quais ofertas estão vigentes?',
                    'O que é baixa prematura?', 'O que conta no TFP?', 'Como identificar uma realta?',
                    'Upgrade de linha dependente conta como MN?']


def _gestao(request):
    if not con.e_gestao(request.user):
        raise Http404


def _data(valor):
    valor = (valor or '').strip()
    if not valor:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(valor, fmt).date()
        except ValueError:
            continue
    raise Invalido(f'Data inválida: {valor}.')


def _realce(texto, pergunta):
    """O texto com as palavras da pergunta marcadas (compara sem acento, mostra o original)."""
    alvo = set()
    for c in conceitos_da_pergunta(pergunta)[0]:
        if c.fator >= 0.5:
            alvo.update(p for p in c.termo.split())
    if not alvo:
        return escape(texto)
    saida = []
    for pedaco in re.split(r'(\w+)', texto or ''):
        igual = pedaco and re.match(r'\w', pedaco) and (tokens(pedaco) or [''])[0] in alvo
        saida.append(f'<mark>{escape(pedaco)}</mark>' if igual else escape(pedaco))
    return mark_safe(''.join(saida))


def _sem_marcas(texto):
    """Markdown em texto corrido, para o recorte da busca: sem **, sem a régua da tabela, colunas separadas por "·"."""
    linhas = []
    for linha in (texto or '').splitlines():
        limpa = linha.strip()
        if re.fullmatch(r'\|[\s:|-]+\|', limpa):
            continue
        if limpa.startswith('|') and limpa.endswith('|'):
            limpa = ' · '.join(c.strip() for c in limpa.strip('|').split('|') if c.strip())
        linhas.append(re.sub(r'^[-*] ', '• ', limpa.replace('**', '')))
    return '\n'.join(linhas)


def _em_markdown(fonte):
    return fonte.caminho.split('@')[0].endswith('.md')


def _achados(user, pergunta):
    """O que a tela Consultar mostra: as fichas da pessoa e, para a gestão, os trechos do acervo (nunca do Book)."""
    gestao = con.e_gestao(user)
    com_fatores = con.pode_ver_fator(user, pergunta)
    qs = F.objects.exclude(status=F.SUBSTITUIDA) if gestao else con.consultaveis()
    fichas = []
    for f in con.buscar_fichas(pergunta, qs, con.MAX_FICHAS):
        texto = f.orientacao if gestao and com_fatores else con._sem_fatores(f.orientacao)
        fichas.append({'f': f, 'titulo': _realce(f.titulo, pergunta), 'texto': _realce(texto, pergunta)})
    trechos = []
    if gestao:
        for t in con.buscar_trechos(pergunta, com_fatores=com_fatores):
            if con.e_book(t.fonte):
                continue
            texto = _sem_marcas(con.texto_limpo(t.texto)) if _em_markdown(t.fonte) else con.texto_limpo(t.texto)
            texto = texto if com_fatores else con._sem_fatores(texto, elegibilidade=True)  # só a gestão chega aqui
            if texto:
                trechos.append({'t': t, 'link': con.link_do_trecho(t), 'texto': _realce(texto, pergunta)})
    em_revisao = (not gestao and not fichas
                  and bool(con.buscar_fichas(pergunta, F.objects.filter(status__in=[F.RASCUNHO, F.CONFLITO],
                                                                        publico=F.CONSULTOR), 1)))
    return {'q': pergunta, 'achou_fichas': fichas, 'achou_trechos': trechos, 'em_revisao': em_revisao,
            'restrito': con.pergunta_restrita(pergunta) and not com_fatores}


def _resumo_do_painel():
    """A faixa do topo: o que o assistente sabe hoje e a última conferência."""
    por_status = dict(F.objects.values_list('status').annotate(n=Count('id')))
    return {'documentos': FonteConhecimento.objects.filter(ativa=True).exclude(tipo=FonteConhecimento.BOOK).count(),
            'trechos': TrechoConhecimento.objects.filter(fonte__ativa=True).count(),
            'vigentes': con.consultaveis().count(), 'em_revisao': por_status.get(F.RASCUNHO, 0),
            'conflitos': por_status.get(F.CONFLITO, 0),
            'importado_em': FonteConhecimento.objects.order_by('-importada_em').values_list('importada_em', flat=True).first(),
            'conferido_em': ConferenciaVivoLigado.objects.order_by('-criada_em').values_list('criada_em', flat=True).first()}


@login_required
def painel(request):
    gestao = con.e_gestao(request.user)
    aba = request.GET.get('aba') if request.GET.get('aba') in ABAS else 'consultar'
    # Endereço antigo com filtro de ficha (/conhecimento/?status=...) continua abrindo as fichas.
    if 'aba' not in request.GET and gestao and any(k in request.GET for k in ('status', 'conferencia', 'publico')):
        aba = 'fichas'
    if aba != 'consultar':
        _gestao(request)
    ctx = {'aba': aba, 'gestao': gestao, 'e_super': con.e_superadmin(request.user), 'STATUS': F.STATUS,
           'CONFERENCIAS': F.CONFERENCIAS, 'PUBLICOS': F.PUBLICOS}
    if aba == 'consultar':
        q = request.GET.get('q', '').strip()[:1500]
        ctx.update(_achados(request.user, q) if q else {'q': ''})
        if request.GET.get('parcial'):
            return render(request, 'assistente/conhecimento/_achados.html', ctx)
        ctx.update(sugestoes=SUGESTOES_GESTAO if gestao else SUGESTOES, pode_ia=claude_client.pode_usar(request.user))
        # Feed das novidades abaixo do chat (21/12/2026).
        from .views_robo import novidades_para_tela
        ctx['novidades'] = novidades_para_tela(request.user, robo_conteudos.novidades_visiveis(request.user)[:6])
        if not gestao:
            ctx['publicadas'] = con.consultaveis().order_by('titulo')
    if gestao:
        ctx['resumo'] = _resumo_do_painel()
    if aba == 'fichas':
        qs = F.objects.all()
        q, status, conf, publico = (request.GET.get(k, '').strip() for k in ('q', 'status', 'conferencia', 'publico'))
        if not status:
            qs = qs.exclude(status=F.SUBSTITUIDA)
        elif status != 'TODAS':
            qs = qs.filter(status=status)
        if conf:
            qs = qs.filter(conferencia=conf)
        if publico:
            qs = qs.filter(publico=publico)
        fichas = list(qs.order_by('status', 'titulo'))
        if q:
            fichas = con.buscar_fichas(q, fichas, 200)
        # O que a última leitura do Conteúdos Vivo achou para cada ficha em revisão (não muda a ficha).
        verificacoes = {x.ficha_id: x for x in VerificacaoFicha.objects.filter(ficha__in=[f.pk for f in fichas])
                        .select_related('item')}
        for f in fichas:      # o que impede de publicar aparece antes de a pessoa tentar
            f.travas = con.termos_restritos(f'{f.titulo} {f.orientacao} {f.excecoes}') if f.publico == F.CONSULTOR else []
            f.publicavel = f.status in (F.RASCUNHO, F.CONFLITO)
            f.vivo = verificacoes.get(f.pk) if f.status == F.RASCUNHO else None
        contagem = dict(F.objects.values_list('status').annotate(n=Count('id')))
        ctx.update(fichas=fichas, filtro={'q': q, 'status': status, 'conferencia': conf, 'publico': publico},
                   contagem=[(k, rot, contagem.get(k, 0)) for k, rot in F.STATUS],
                   publicaveis=sum(1 for f in fichas if f.publicavel), consultaveis=con.consultaveis().count())
    elif aba == 'fontes':
        # O Book não aparece no acervo (21/12/2026): o assistente usa o conteúdo, mas ninguém o abre.
        fontes = list(FonteConhecimento.objects.exclude(tipo=FonteConhecimento.BOOK).annotate(n=Count('trechos'))
                      .order_by('-ativa', 'tipo', 'titulo'))
        if not ctx['e_super']:     # o que o robô marcou como remuneração fica só para o SUPERADMIN
            fontes = [f for f in fontes if not con.e_restrito_do_robo(f)]
        ctx['book_oculto'] = FonteConhecimento.objects.filter(tipo=FonteConhecimento.BOOK, ativa=True).count()
        rotulos = dict(FonteConhecimento.TIPOS)
        grupos = {}
        for fonte in fontes:
            if fonte.ativa:
                grupos.setdefault(fonte.tipo, []).append(fonte)
        ctx.update(grupos=[(rotulos[t], ICONES.get(t, 'fa-file-lines'), grupos[t])
                           for t, _r in FonteConhecimento.TIPOS if t in grupos],
                   anteriores=[f for f in fontes if not f.ativa], TIPOS=FonteConhecimento.TIPOS)
    elif aba == 'acessos':
        if not ctx['e_super']:
            raise Http404
        ctx['acessos'] = AcessoAcervoGestao.objects.select_related('user', 'liberado_por').order_by('user__first_name')
    return render(request, 'assistente/conhecimento/painel.html', ctx)


ICONES = {FonteConhecimento.BOOK: 'fa-book', FonteConhecimento.POP: 'fa-list-ol',
          FonteConhecimento.TREINAMENTO: 'fa-circle-play', FonteConhecimento.CASO: 'fa-briefcase',
          FonteConhecimento.MEMORIA: 'fa-brain', FonteConhecimento.REFERENCIA: 'fa-link', FonteConhecimento.OUTRO: 'fa-file-lines',
          FonteConhecimento.VIVO: 'fa-tower-broadcast', FonteConhecimento.TRADE: 'fa-store'}


@login_required
def documento(request, pk):
    """Um documento do acervo inteiro, com busca dentro dele. Só a gestão."""
    _gestao(request)
    fonte = get_object_or_404(FonteConhecimento, pk=pk)
    if con.e_book(fonte):          # o Book é para usar, não para ver (21/12/2026)
        raise Http404
    if con.e_restrito_do_robo(fonte) and not con.e_superadmin(request.user):   # remuneração: só o SUPERADMIN
        raise Http404
    q = request.GET.get('q', '').strip()[:300]
    partes = list(fonte.trechos.order_by('ordem'))
    if q:
        achados = con.buscar_trechos(q, limite=30, fonte=fonte) if fonte.ativa else []
        ids = {t.pk for t in achados}
        partes = [t for t in partes if t.pk in ids]
    em_markdown = _em_markdown(fonte)
    for t in partes:
        limpo = con.texto_limpo(t.texto) if not em_markdown else t.texto
        t.mostrar = _realce(_sem_marcas(limpo) if em_markdown else limpo, q) if q else limpo
    return render(request, 'assistente/conhecimento/documento.html', {
        'fonte': fonte, 'partes': partes, 'total': fonte.trechos.count(), 'q': q,
        'markdown': em_markdown and not q, 'icone': ICONES.get(fonte.tipo, 'fa-file-lines'),
        'e_super': con.e_superadmin(request.user)})


@login_required
@require_POST
def documento_na_busca(request, pk):
    """SUPERADMIN: tira um documento da busca do assistente, ou põe de volta. Nada é apagado."""
    if not con.e_superadmin(request.user):
        raise Http404
    fonte = get_object_or_404(FonteConhecimento, pk=pk)
    if '@' in fonte.caminho:
        messages.error(request, 'Esta é uma versão anterior, guardada no histórico: suba o arquivo de novo para usá-la.')
    else:
        fonte.ativa = not fonte.ativa
        fonte.save(update_fields=['ativa', 'atualizada_em'])
        messages.success(request, f'"{fonte.titulo}" ' + ('voltou para a busca.' if fonte.ativa else 'saiu da busca do assistente.'))
    return redirect('assistente:conhecimento_documento', pk=fonte.pk)


@login_required
def ficha(request, pk):
    f = get_object_or_404(F, pk=pk)
    if not con.pode_ver_ficha(request.user, f):
        raise Http404
    gestao = con.e_gestao(request.user)
    ctx = {'f': f, 'gestao': gestao, 'CONFERENCIAS': [c for c in F.CONFERENCIAS if c[0] != F.PENDENTE],
           'PUBLICOS': F.PUBLICOS}
    if gestao:
        ctx.update(versoes=con.historico(f), conferencias=f.conferencias.select_related('autor'),
                   restritos=con.termos_restritos(f'{f.titulo} {f.orientacao} {f.excecoes}'))
    else:
        ctx['orientacao'] = con._sem_fatores(f.orientacao)
        ctx['excecoes'] = con._sem_fatores(f.excecoes)
    return render(request, 'assistente/conhecimento/ficha.html', ctx)


def _campos(post):
    return {
        'titulo': post.get('titulo', '').strip()[:200], 'orientacao': post.get('orientacao', '').strip(),
        'termos': post.get('termos', '').strip()[:500], 'fonte': post.get('fonte', '').strip()[:300],
        'publico': post.get('publico') if post.get('publico') in dict(F.PUBLICOS) else F.CONSULTOR,
        'vigencia_inicio': _data(post.get('vigencia_inicio')), 'vigencia_fim': _data(post.get('vigencia_fim')),
        'excecoes': post.get('excecoes', '').strip(),
    }


@login_required
@require_POST
def ficha_salvar(request, pk=None):
    """Sem pk: ficha nova. Rascunho: edita no lugar. Publicada: vira versão nova (a anterior fica no histórico)."""
    _gestao(request)
    try:
        dados = _campos(request.POST)
        motivo = request.POST.get('motivo', '').strip()
        if pk is None:
            chave = con.chave_normal(request.POST.get('chave', ''))
            if not chave:
                raise Invalido('Informe a chave (produto / regra / região / canal).')
            if F.objects.filter(chave=chave).exists():
                raise Invalido('Já existe ficha com essa chave: abra a ficha e crie uma versão nova.')
            if not dados['titulo'] or not dados['orientacao']:
                raise Invalido('Tema e orientação são obrigatórios.')
            f = F.objects.create(chave=chave, origem='Manual', criada_por=request.user, motivo=motivo, **dados)
        else:
            atual = get_object_or_404(F, pk=pk)
            if atual.status == F.RASCUNHO:
                for k, v in dados.items():
                    setattr(atual, k, v)
                if motivo:
                    atual.motivo = motivo
                atual.save()
                f = atual
            else:
                f = con.nova_versao(atual, dados, request.user, motivo)
        if request.POST.get('publicar'):
            con.publicar(f, request.user)
            messages.success(request, f'Ficha "{f.titulo}" (v{f.versao}) publicada.')
        else:
            messages.success(request, f'Ficha "{f.titulo}" (v{f.versao}) salva em revisão.')
        return redirect('assistente:conhecimento_ficha', pk=f.pk)
    except Invalido as exc:
        messages.error(request, str(exc))
        return redirect(request.META.get('HTTP_REFERER') or '/assistente/conhecimento/?aba=fichas')


@login_required
@require_POST
def ficha_acao(request, pk):
    _gestao(request)
    f = get_object_or_404(F, pk=pk)
    acao = request.POST.get('acao')
    try:
        if acao == 'publicar':
            con.publicar(f, request.user, vigencia_inicio=_data(request.POST.get('vigencia_inicio')))
            messages.success(request, 'Ficha publicada.')
        elif acao == 'retirar':
            con.retirar(f, request.user, request.POST.get('motivo', ''))
            messages.success(request, 'Ficha retirada da consulta (fica no histórico).')
        elif acao == 'conferir':
            con.registrar_conferencia(f, request.POST.get('resultado'), request.POST.get('publicacao', ''), request.user,
                                      data_publicacao=_data(request.POST.get('data_publicacao')),
                                      link=request.POST.get('link', ''), observacao=request.POST.get('observacao', ''))
            messages.success(request, 'Conferência no Vivo Ligado registrada.')
        else:
            raise Invalido('Ação desconhecida.')
    except Invalido as exc:
        messages.error(request, str(exc))
    return redirect('assistente:conhecimento_ficha', pk=f.pk)


@login_required
@require_POST
def publicar_lote(request):
    """Publica as fichas marcadas. Quem não tem início de vigência recebe a data informada no lote."""
    _gestao(request)
    try:
        inicio = _data(request.POST.get('vigencia_inicio'))
    except Invalido as exc:
        messages.error(request, str(exc))
        return redirect('/assistente/conhecimento/?aba=fichas')
    feitas, erros = 0, []
    for f in F.objects.filter(pk__in=request.POST.getlist('ficha'), status__in=[F.RASCUNHO, F.CONFLITO]):
        try:
            con.publicar(f, request.user, vigencia_inicio=f.vigencia_inicio or inicio)
            feitas += 1
        except Invalido as exc:
            erros.append(f'{f.titulo}: {exc}')
    if feitas:
        messages.success(request, f'{feitas} ficha(s) publicada(s).')
    for e in erros[:8]:
        messages.error(request, e)
    if not feitas and not erros:
        messages.info(request, 'Marque as fichas em revisão que quer publicar.')
    return redirect('/assistente/conhecimento/?aba=fichas')


@login_required
@require_POST
def importar(request):
    """SUPERADMIN: sobe o acervo (.zip), um documento solto (PDF, Word, .txt, .md) ou um texto colado.
    Texto igual é pulado; texto mudado guarda a versão anterior. O formulário das configurações (22/12/2026) manda
    ``voltar=config`` e ``quem``: TODOS grava como conteúdo aberto ao consultor, menos o que o título diz ser de fator,
    comissionamento ou remuneração da revenda, que fica só com a gestão."""
    if not con.e_superadmin(request.user):
        raise Http404
    p = request.POST
    dados = {k: p.get(k, '').strip() for k in ('titulo', 'tipo', 'edicao')}
    arquivos = request.FILES.getlist('pacote')
    destino = CONFIG if p.get('voltar') == 'config' else ACERVO
    para_todos = p.get('quem') == 'TODOS'
    feito = {'nova': 'entrou no acervo', 'atualizada': 'foi atualizado (a versão anterior ficou guardada)',
             'igual': 'já estava no acervo, com o mesmo texto'}
    if p.get('texto', '').strip():
        try:
            como, fonte, _aviso = con.importar_texto(dados['titulo'], p['texto'], request.user, dados['tipo'], dados['edicao'])
            messages.success(request, f'"{fonte.titulo}" {feito[como]}.')
        except Invalido as exc:
            messages.error(request, str(exc))
        return redirect(destino)
    if not arquivos:
        messages.error(request, 'Escolha um arquivo (PDF, Word, .txt, .md ou .zip) ou cole o texto.')
        return redirect(destino)
    for a in arquivos:
        try:
            if a.size > TAMANHO_MAXIMO:
                raise Invalido('passa de 60 MB.')
            if a.name.lower().endswith('.zip'):
                r = con.importar([a.read()], autor=request.user)
                messages.success(request, f'{a.name}: {r["fontes_novas"]} documento(s) novo(s), {r["fontes_atualizadas"]} '
                                          f'atualizado(s), {r["fontes_iguais"]} igual(is) e {r["fichas_novas"]} ficha(s) '
                                          'nova(s) em revisão.')
                for caminho, onde in r['ja_em_texto']:
                    messages.info(request, f'{caminho}: o conteúdo já está em "{onde}".')
                for aviso in r['avisos'][:8]:
                    messages.warning(request, aviso)
            else:
                unico = len(arquivos) == 1
                titulo, tipo = dados['titulo'] if unico else '', dados['tipo']
                fechado = para_todos and (con.fala_de_ic_do_dono(titulo, a.name) or con.pergunta_restrita(f'{titulo} {a.name}'))
                if para_todos:
                    tipo = FonteConhecimento.OUTRO if fechado else FonteConhecimento.VIVO
                como, fonte, aviso = con.importar_arquivo(a.name, a.read(), request.user, titulo, tipo, dados['edicao'])
                messages.success(request, f'"{fonte.titulo}" {feito[como]}.')
                if fechado:
                    messages.warning(request, f'{fonte.titulo}: fala de comissionamento ou remuneração, então ficou só com a gestão.')
                if aviso and como != 'igual':
                    messages.warning(request, f'{fonte.titulo}: {aviso}')
        except Invalido as exc:
            messages.error(request, f'{a.name}: {exc}')
        except Exception as exc:  # noqa: BLE001 — zip quebrado vira aviso
            messages.error(request, f'Não consegui ler {a.name}: {exc}')
    return redirect(destino)


@login_required
@require_POST
def acessos(request):
    """SUPERADMIN: quem mais vê o acervo da gestão."""
    if not con.e_superadmin(request.user):
        raise Http404
    from users.models import User
    if request.POST.get('remover'):
        AcessoAcervoGestao.objects.filter(pk=request.POST['remover']).delete()
        messages.success(request, 'Acesso removido.')
    else:
        busca = request.POST.get('pessoa', '').strip()
        achados = list(User.objects.filter(is_active=True).filter(
            Q(email__iexact=busca) | Q(username__iexact=busca) | Q(pk=busca if busca.isdigit() else 0))[:2])
        if len(achados) != 1:
            messages.error(request, 'Não achei essa pessoa: use o e-mail, o usuário ou o id do cadastro.')
        else:
            AcessoAcervoGestao.objects.get_or_create(user=achados[0], defaults={'liberado_por': request.user})
            messages.success(request, f'{achados[0].get_full_name() or achados[0].username} agora vê o acervo da gestão.')
    return redirect('/assistente/conhecimento/?aba=acessos')
