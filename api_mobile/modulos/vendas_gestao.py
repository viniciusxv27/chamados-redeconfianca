"""Gestão de Vendas no app (/api/mobile/v1/m/vendas/…): acessos, parâmetros, editar/excluir, exportar e tabela de preços.

Cada endpoint confere o gate da web daquela tela (``rota``) e depois roda a própria view/serviço do portal:

- ``acessos/`` — só SUPERADMIN (vendas/views_acessos.py), por pessoa e para todas as lojas de uma vez.
- ``parametros/…`` — ``parametros.gerenciar`` (vendas/views.py ``parametros*``).
- ``vendas/<id>/editar/`` e ``/excluir/`` — só SUPERADMIN (vendas/edicao.py: motivo obrigatório, versão, histórico).
- ``exportar/`` — ``vendas.exportar``: devolve um link assinado; ao abrir, a permissão é conferida de novo.
- ``precos/importar/`` — ``produtos.importar`` (o aviso no WhatsApp só para o SUPERADMIN); ``precos/novo/`` —
  ``produtos.criar``; ``precos/<id>/atualizacoes/`` — ``modulo.ver``.
- ``clientes/sincronizar/`` — ``clientes.sincronizar``; ``lancar/cnpj/`` — ``vendas.lancar``.

A tabela pelo e-mail é configurada na página do portal (abre dentro do app). A senha da caixa não passa por aqui: a
API só diz se existe uma guardada.
"""
import json
import re
from io import BytesIO

from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from vendas.permissions import pode

from .. import dados
from ..arquivos import link, registrar
from .impulso_portal import chamar_view, primeiro_erro, sucesso
from .vendas import _num, _pedido_web
from .vendas_lancar import _da_web
from .vendas_resultado import contexto_da_tela, em_json, rota

SO_SUPER_EDITA = 'Só o SUPERADMIN edita ou exclui vendas.'
SO_SUPER_ACESSOS = 'Só o SUPERADMIN define quem entra em Vendas.'


def _erro(mensagem, codigo=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'erro': mensagem, **extra}, status=codigo)


def _resultado(avisos, padrao='Feito.'):
    """As mensagens que a view deixaria na tela → ok ou erro."""
    erro = primeiro_erro(avisos)
    if erro:
        return _erro(erro)
    info = next((t for n, t in avisos if n == 'info'), None)
    return Response({'ok': True, 'mensagem': sucesso(avisos) or info or padrao})


def _marcado(valor):
    return valor is True or str(valor).lower() in ('1', 'on', 'true', 'sim')


def _lista(valor):
    if isinstance(valor, str):                      # multipart: vem como JSON
        try:
            valor = json.loads(valor)
        except ValueError:
            return []
    return [str(v) for v in valor] if isinstance(valor, (list, tuple)) else []


def _historico(registros):
    return [{'quando': dados.iso(h.quando), 'por': h.usuario_nome or '—', 'registro': h.objeto_rotulo, 'campo': h.rotulo,
             'antes': h.antes, 'depois': h.depois} for h in registros]


# ── Acessos ───────────────────────────────────────────────────────────────────

@rota(['GET', 'POST'], superadmin=True, mensagem=SO_SUPER_ACESSOS)
def acessos(request):
    """GET: todo mundo, as funções e a liberação das lojas.

    POST {user, permissoes[], ativo, observacao} ou {user, remover: true}: uma pessoa.
    POST {acao: 'lojas', permissoes[]} ou {acao: 'lojas', remover: true}: todas as lojas de uma vez.
    """
    from vendas import views_acessos
    if request.method == 'POST':
        d = request.data
        post = {'permissoes': _lista(d.get('permissoes') or []), 'user': str(d.get('user') or ''),
                'observacao': str(d.get('observacao') or ''),
                'ativo': 'on' if 'ativo' not in d or _marcado(d.get('ativo')) else 'off'}
        if d.get('acao') == 'lojas':
            post['acao'] = 'lojas'
        if _marcado(d.get('remover')):
            post['remover'] = '1'
        _r, avisos = chamar_view(request, views_acessos.acessos, post=post)
        return _resultado(avisos)

    c = contexto_da_tela(views_acessos.acessos, _pedido_web(request))
    lib = c['liberacao']
    pessoas = []
    for p in c['pessoas']:
        u, a = p['u'], p['acesso']
        pessoas.append({
            'id': u.pk, 'nome': u.get_full_name() or u.get_username(), 'loja': u.sector.name if u.sector_id else None,
            'ativo_no_portal': u.is_active, 'grupo': p['grupo'], 'pela_loja': p['pela_loja'],
            'permissoes': sorted(p['chaves']),
            'acesso': {'ativo': a.ativo, 'observacao': a.observacao, 'em': dados.iso(a.atualizado_em),
                       'por': a.concedido_por.get_full_name() if a.concedido_por_id else None} if a else None,
        })
    return Response({
        'pessoas': pessoas, 'contagem': c['contagem'],
        'funcoes': [{'chave': f[0], 'rotulo': f[1], 'descricao': f[2], 'exige': f[3]} for f in c['funcoes']],
        'lojas': {'ativo': lib is not None, 'permissoes': sorted(c['chaves_lojas']), 'pessoas': c['n_pessoas_lojas'],
                  'lojas': c['n_lojas'], 'em': dados.iso(lib.atualizado_em) if lib else None,
                  'por': lib.concedido_por.get_full_name() if lib and lib.concedido_por_id else None},
        'historico': _historico(c['historico']),
    })


# ── Parâmetros ────────────────────────────────────────────────────────────────

def _fora(p):
    return {'id': p.pk, 'nome': p.nome, 'valor': _num(p.valor), 'segmentacao': p.segmentacao, 'ativo': p.ativo,
            'vendas': p.vendas, 'manual': p.origem == 'MANUAL'}


@rota(['GET'], chave='parametros.gerenciar')
def parametros(request):
    from vendas import views
    from vendas.models import ServicoAdicional
    c = contexto_da_tela(views.parametros, _pedido_web(request))
    return Response({
        'vivo_mais': _num(c['config'].vivo_mais_percentual),
        'segmentacoes': [{'valor': k, 'rotulo': r} for k, r in c['segmentacoes']],
        'tipos_adicional': [{'valor': k, 'rotulo': r} for k, r in ServicoAdicional.TIPOS],
        'grupos': [{'chave': g['chave'], 'rotulo': g['rotulo'],
                    'planos': [{'id': p.pk, 'nome': p.nome, 'valor': _num(p.valor), 'segmentacao': p.segmentacao,
                                'ativo': p.ativo} for p in g['planos']]} for g in c['grupos']],
        'adicionais': [{'id': a.pk, 'tipo': a.tipo, 'nome': a.nome, 'valor': _num(a.valor), 'ativo': a.ativo}
                       for a in c['adicionais']],
        'categorias_serial': c['categorias_serial'],
        'planos_fora': [_fora(p) for p in c['planos_fora']], 'planos_fora_total': c['planos_fora_total'],
        'historico': _historico(c['historico']),
    })


def _parametro(request, view, campos):
    d = request.data
    post = {k: str(d.get(k) if d.get(k) is not None else '') for k in campos}
    if 'ativo' in d:
        post['ativo'] = 'on' if _marcado(d.get('ativo')) else ''
    elif post.get('id'):
        post['ativo'] = 'on'                        # editar sem dizer nada não inativa
    _r, avisos = chamar_view(request, view, post=post)
    return _resultado(avisos)


@rota(['POST'], chave='parametros.gerenciar')
def parametros_plano(request):
    """POST {id?, nome, segmentacao, valor, ativo}."""
    from vendas import views
    return _parametro(request, views.parametros_plano, ('id', 'nome', 'segmentacao', 'valor'))


@rota(['POST'], chave='parametros.gerenciar')
def parametros_adicional(request):
    """POST {id?, tipo, nome, valor, ativo}."""
    from vendas import views
    return _parametro(request, views.parametros_adicional, ('id', 'tipo', 'nome', 'valor'))


@rota(['POST'], chave='parametros.gerenciar')
def parametros_vivo_mais(request):
    from vendas import views
    return _parametro(request, views.parametros_vivo_mais, ('percentual',))


@rota(['POST'], chave='parametros.gerenciar')
def parametros_serial(request):
    """POST {categorias: []} — as que exigem serial (a lista inteira, como na tela)."""
    from vendas import views
    if not isinstance(request.data.get('categorias'), list):
        return _erro('Mande a lista de categorias.')
    _r, avisos = chamar_view(request, views.parametros_serial, post={'categoria': _lista(request.data['categorias'])})
    return _resultado(avisos)


@rota(['GET', 'POST'], chave='parametros.gerenciar')
def parametros_fora(request):
    """GET ?q=: busca (com os inativos). POST {id?, nome, segmentacao, valor, ativo} ou {acao: 'importar'} (VivoGo)."""
    from vendas import views
    if request.method == 'GET':
        r = views.api_planos_fora(_pedido_web(request, q=request.query_params.get('q'), admin='1'))
        itens = json.loads(r.content or b'{}').get('itens') or []
        return Response({'itens': [{'id': i['id'], 'nome': i['nome'], 'valor': float(i['valor']), 'segmentacao': i.get('seg', ''),
                                    'ativo': i.get('ativo', True), 'vendas': i.get('vendas', 0),
                                    'manual': i.get('manual', False)} for i in itens]})
    if request.data.get('acao') == 'importar':
        _r, avisos = chamar_view(request, views.parametros_fora, post={'acao': 'importar'})
        return _resultado(avisos)
    return _parametro(request, views.parametros_fora, ('id', 'nome', 'segmentacao', 'valor'))


# ── Editar e excluir venda ────────────────────────────────────────────────────

_CAMPO_EDICAO = re.compile(
    r'^(versao|motivo|data_venda|loja|vendedor|cliente_nome|cliente_cpf|cliente_telefone|comprovante_fiscal|'
    r'estoque_avancado|observacao|vivo_mais|desconto_pix|total_pagamentos|novos_produtos|(p|s|pg|np)\d+_[a-z_]+)$')


def _formulario(request, pk):
    from vendas import slv, views
    c = contexto_da_tela(views.venda_editar, _pedido_web(request), pk)
    f = c['f']

    def opcoes(pares):
        return [{'valor': str(k), 'rotulo': str(r)} for k, r in pares]

    return {
        'id': c['venda'].pk, 'versao': c['versao'], 'cab': em_json(f['cab']),
        'produtos': [{**em_json({k: v for k, v in p.items() if k != 'obj'}), 'titulo': p['obj'].nome_produto,
                      'categoria': p['obj'].categoria_slv or '', 'calculado': _num(p['obj'].valor_calculado),
                      'editado': p['obj'].valor_editado} for p in f['produtos']],
        'servicos': [{**em_json({k: v for k, v in s.items() if k != 'obj'}),
                      'titulo': (s['obj'].get_tipo_servico_display() if s['obj'].tipo_servico else s['obj'].servico)
                      + (f' · {s["obj"].servico_adicional.nome}' if s['obj'].servico_adicional_id else '')}
                     for s in f['servicos']],
        'pagamentos': em_json(f['pagamentos']), 'total_pagamentos': f['total_pagamentos'],
        'segmentacao_cliente': c['segmentacao_cliente'] or '',
        'bloqueios_exclusao': list(c['bloqueios_exclusao']), 'recebiveis': len(c['recebiveis']),
        'lojas': [{'id': s.pk, 'nome': s.name} for s in c['lojas']],
        'vendedores': [{'id': u.pk, 'nome': u.get_full_name() or u.get_username()} for u in c['vendedores']],
        'planos': [{'id': p.pk, 'nome': f'{p.get_segmentacao_display()} · {p.nome}', 'valor': _num(p.valor), 'ativo': p.ativo}
                   for p in c['planos']],
        'tipos_servico': opcoes(c['tipos_servico']), 'operadoras': opcoes(c['operadoras']),
        'formas': opcoes(c['formas']), 'comprovantes': opcoes(c['comprovantes']),
        # Agora Cred e Vivo Pay levam o número do contrato (pg<n>_contrato, 16/12/2026).
        'formas_contrato': list(slv.FORMAS_COM_CONTRATO),
    }


@rota(['GET', 'POST'], superadmin=True, mensagem=SO_SUPER_EDITA)
def editar(request, pk):
    """GET: o formulário com os valores de agora. POST {campos: {…}}: os mesmos campos da tela /vendas/<id>/editar/.

    O formulário inteiro precisa vir: na web, campo que não chega é campo em branco. Marcado = 'on', desmarcado = ''.
    """
    from vendas import views
    from vendas.models import Venda
    if not Venda.objects.filter(pk=pk).exists():
        raise Http404
    if request.method == 'GET':
        return Response(_formulario(request, pk))

    campos = request.data.get('campos')
    if not isinstance(campos, dict) or not campos.get('versao') or 'data_venda' not in campos or 'total_pagamentos' not in campos:
        return _erro('O formulário chegou incompleto. Abra a edição de novo.')
    post = {k: ('on' if v is True else '' if v is False or v is None else str(v))
            for k, v in campos.items() if _CAMPO_EDICAO.match(str(k))}
    # A view mostra os erros na própria tela (não em mensagens): o contexto traz a lista.
    saida, avisos = chamar_view(request, lambda dj, pk_: contexto_da_tela(views.venda_editar, dj, pk_), pk, post=post)
    if saida is not None:
        erros = list(saida.get('erros') or []) or ['Não foi possível gravar a edição.']
        return _erro('\n'.join(erros), erros=erros)
    erro = primeiro_erro(avisos)
    if erro:                                        # a venda mudou depois que a tela abriu
        return _erro(erro, status.HTTP_409_CONFLICT, desatualizada=True)
    r = _resultado(avisos, 'Nada mudou na venda.')
    r.data['existe'] = Venda.objects.filter(pk=pk).exists()
    return r


@rota(['POST'], superadmin=True, mensagem=SO_SUPER_EDITA)
def excluir(request, pk):
    """POST {confirmo: true, motivo, versao}. A fotografia completa fica no histórico; não tem volta."""
    from vendas import views
    d = request.data
    if not d.get('versao'):
        return _erro('Abra a venda de novo antes de excluir.')
    _r, avisos = chamar_view(request, views.venda_excluir, pk, post={
        'confirmo': '1' if _marcado(d.get('confirmo')) else '', 'motivo': str(d.get('motivo') or ''),
        'versao': str(d['versao'])})
    return _resultado(avisos)


# ── Exportar ──────────────────────────────────────────────────────────────────

@registrar('vendas_exportar')
def _arquivo_exportado(user, obj_id):
    """O arquivo de /vendas/exportar/ com os filtros do link, no recorte de quem pediu."""
    from django.test import RequestFactory

    from vendas import views
    if not pode(user, 'vendas.exportar'):
        raise PermissionDenied
    pedido = RequestFactory().get('/vendas/exportar/', json.loads(obj_id))
    pedido.user = user
    r = views.venda_export(pedido)
    nome = re.search(r'filename="([^"]+)"', r.get('Content-Disposition', ''))
    return BytesIO(r.content), nome.group(1) if nome else 'vendas.xlsx', r['Content-Type']


@rota(['GET'], chave='vendas.exportar', mensagem='Exportar vendas não está liberado para o seu usuário.')
def exportar(request):
    """GET ?formato=xlsx|csv&tipo=produto|servico + os filtros da lista → {url, nome} (link de 5 minutos)."""
    from .vendas import _filtros_da_web, _vendas_filtradas
    formato = 'csv' if request.query_params.get('formato') == 'csv' else 'xlsx'
    tipo = 'servico' if request.query_params.get('tipo') == 'servico' else 'produto'
    _periodo, _escopo, filtros = _filtros_da_web(request)
    filtros = {k: str(v) for k, v in filtros.items() if v not in (None, '')}
    qs, _p, _e = _vendas_filtradas(request)
    from vendas.views import exportacao_grande
    grande = exportacao_grande(qs, tipo)
    if grande:
        return _erro(grande)
    return Response({
        'url': link(request, 'vendas_exportar', json.dumps({**filtros, 'export': formato, 'tipo': tipo}, sort_keys=True)),
        'nome': f'vendas_{tipo}.{formato}', 'vendas': qs.count(),
    })


# ── Tabela de preços ──────────────────────────────────────────────────────────

@rota(['GET', 'POST'], chave='produtos.importar', mensagem='Importar a tabela não está liberado para o seu usuário.')
def precos_importar(request):
    """GET: últimas importações e, para o SUPERADMIN, quem recebe o aviso. POST multipart: arquivo (.xlsx), popup,
    destinatarios (JSON [id]) e grupos (JSON ["jid|nome"]) — os dois últimos só valem para o SUPERADMIN."""
    from vendas import views
    if request.method == 'POST':
        d = request.data
        post = {'aviso_popup': 'on' if 'popup' not in d or _marcado(d.get('popup')) else 'off'}
        if 'destinatarios' in d or 'grupos' in d:
            post.update(aviso_form='1', aviso_destinatarios=_lista(d.get('destinatarios') or '[]'),
                        aviso_grupos=_lista(d.get('grupos') or '[]'))
        _r, avisos = chamar_view(request, views.precos_import, post=post, arquivos={'arquivo': request.FILES.get('arquivo')})
        # O resumo que a web guarda na sessão para a próxima tela: aqui ele volta já na resposta.
        resultado = request._request.session.pop(views.SESSAO_RESULTADO_IMPORTACAO, None)
        erro = primeiro_erro(avisos)
        if erro:
            return _erro(erro)
        return Response({'ok': True, 'mensagem': sucesso(avisos, 'Tabela importada.'), 'resultado': em_json(resultado)})

    c = contexto_da_tela(views.precos_import, _pedido_web(request, grupos=request.query_params.get('grupos')))
    saida = {
        'pode_avisar': c['pode_avisar'],
        'importacoes': [{'id': i.pk, 'quando': dados.iso(i.quando), 'por': i.usuario.get_full_name() if i.usuario_id else None,
                         'origem': i.get_origem_display(), 'arquivo': i.arquivo, 'incluidos': i.incluidos,
                         'alterados': i.alterados, 'sem_mudanca': i.sem_mudanca, 'removidos': i.removidos,
                         'rejeitados': len(i.rejeitados or []), 'erro': i.erro or None} for i in c['importacoes']],
    }
    if c['pode_avisar']:
        t = c['tabela_email']
        estado = t['estado'] or {}
        saida.update(
            pessoas=[{'id': p.pk, 'nome': p.get_full_name() or p.get_username(), 'loja': p.sector.name if p.sector_id else None,
                      'tem_telefone': p.tem_telefone, 'escolhido': p.escolhido} for p in c['aviso_pessoas']],
            grupos=[{'id': g['id'], 'nome': g['nome'], 'escolhido': bool(g.get('escolhido'))} for g in c['aviso_grupos']],
            grupos_erro=c['aviso_grupos_erro'] or None,
            email={'configurado': bool(t['conta'] and t['tem_senha']), 'ativo': t['ativo'],
                   'ultima_busca': estado.get('checado_em') or None, 'detalhe': estado.get('detalhe') or None})
    return Response(saida)


@rota(['GET', 'POST'], chave='produtos.criar', mensagem='Criar produto não está liberado para o seu usuário.')
def precos_novo(request):
    from vendas import views
    if request.method == 'GET':
        return Response({'categorias': contexto_da_tela(views.precos_create, _pedido_web(request))['categorias']})
    campos = ('categoria', 'nome', 'plano', 'sistema', 'grupamento', 'cod_sap', 'cod_sistema', 'valor')
    _r, avisos = chamar_view(request, views.precos_create, post={k: str(request.data.get(k) or '') for k in campos})
    return _resultado(avisos)


@rota(['GET'], chave='modulo.ver')
def precos_atualizacoes(request, pk):
    """"Ver atualizações": o comparativo da tabela do produto a cada importação."""
    from vendas import views
    c = contexto_da_tela(views.precos_atualizacoes, _pedido_web(request), pk)
    return Response(em_json({
        'produto': c['item'].nome, 'atualizacoes': c['atualizacoes'], 'antigas': c['antigas'], 'desde': c['desde']}))


# ── Clientes e CNPJ ───────────────────────────────────────────────────────────

@rota(['POST'], chave='clientes.sincronizar')
def clientes_sincronizar(request):
    from vendas import views_clientes
    _r, avisos = chamar_view(request, views_clientes.clientes_sincronizar, post={})
    return _resultado(avisos, 'Base do Vivo GO atualizada.')


@rota(['GET'], chave='vendas.lancar', mensagem='Lançar venda não está liberado para o seu usuário.')
def cnpj(request):
    """GET ?cnpj= — os dados da empresa, pela mesma consulta da tela de venda (vendas/cnpj.py)."""
    from vendas import views
    return _da_web(views.api_cnpj(_pedido_web(request, cnpj=request.query_params.get('cnpj'))))
