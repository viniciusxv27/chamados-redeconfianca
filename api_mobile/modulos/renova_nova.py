"""Vini Renova no app — nova avaliação, tabela de avaliação e passo a passo.

- ``formulario/``: o que a tela /renova/nova/ monta (renova/views.py ``nova``): lojas, modelos e
  preços da tabela ativa (só Apple), itens do checklist com a ajuda do passo a passo, fotos,
  dados do contrato de cada loja e os padrões que abrem preenchidos (vendedor, CPF, loja, data).
- ``previa/``: padrão e valor de troca calculados no servidor pelo MESMO ``calcular_padrao``
  (renova/padrao.py) e o mesmo casamento com a tabela (validacao.linha_da_tabela) — o app não
  reimplementa a regra.
- ``nova/``: multipart com os MESMOS nomes de campo do formulário da web, gravado por
  ``renova.views.registrar_avaliacao`` (o envio da tela: ler_checklist + ler_fotos + gravar_fotos +
  aviso aos gerentes e ao financeiro). Assinaturas vão como data URL PNG, como o quadro da web.
- ``tabela/`` e ``passo-a-passo/``: renova/views.py ``tabela`` e ``passo_a_passo``.
"""
from django.urls import path
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from renova import checklist, conteudo
from renova import views as web
from renova.models import formatar_cpf
from renova.padrao import calcular_padrao, regras_para_tela
from renova.permissoes import configuracao, pode_fazer
from renova.validacao import NUMERO_VENDA_MAX, OBSERVACAO_ITEM_MAX, linha_da_tabela, so_digitos

from .. import dados
from .renova import AUTH, PERM, exige_renova, num


def _url(request, caminho):
    if not caminho:
        return None
    return caminho if caminho.startswith('http') else dados.absoluta(request, caminho)


def _exige_fazer(user, cfg):
    exige_renova(user, cfg)
    if not pode_fazer(user, cfg):
        # renova/views.py ``nova``: quem vê o módulo sem estar habilitado volta com este aviso.
        raise PermissionDenied('Só quem o SUPERADMIN habilitou pode fazer a avaliação.')


def _item(chave, titulo, descricao, _icone):
    return {'chave': chave, 'titulo': titulo, 'descricao': descricao,
            'passos': list(conteudo.PASSOS_DO_ITEM.get(chave, []))}


def _passos():
    saida = []
    for p in conteudo.PASSO_A_PASSO:
        faixas = []
        for f in p.get('faixas', []):
            if isinstance(f, (list, tuple)):
                faixas.append({'cor': f[0], 'faixa': f[1], 'texto': f[2]})
            else:
                faixas.append({'cor': None, 'faixa': None, 'texto': str(f)})
        saida.append({'chave': p['chave'], 'titulo': p['titulo'], 'itens': list(p.get('itens', [])),
                      'numerado': bool(p.get('numerado')), 'alerta': p.get('alerta') or None, 'faixas': faixas})
    return saida


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def formulario(request):
    cfg = configuracao()
    user = request.user
    _exige_fazer(user, cfg)
    lojas, outros = web._setores()
    hoje = timezone.localdate().isoformat()
    return Response({
        'padroes': {
            'data_avaliacao': hoje,
            'data_responsavel': hoje,
            'vendedor_nome': user.full_name,
            'vendedor_cpf': formatar_cpf(so_digitos(getattr(user, 'cpf', ''))),
            'loja': user.sector_id,
        },
        'lojas': [{'id': s.pk, 'nome': s.name} for s in lojas],
        'outros_setores': [{'id': s.pk, 'nome': s.name} for s in outros],
        'modelos': web._modelos_da_tabela(),
        'precos': web._precos_para_tela(cfg),
        'padroes_avaliacao': [{'letra': l, 'nome': n} for l, n in checklist.PADROES],
        'regras_padrao': regras_para_tela(),
        'itens_obrigatorios': [_item(*i) for i in checklist.ITENS_OBRIGATORIOS],
        'funcionalidades': [_item(*i) for i in checklist.FUNCIONALIDADES],
        'estetica': [_item(*i) for i in checklist.ESTETICA],
        'opcoes_funcionalidade': [{'valor': v, 'rotulo': r} for v, r in checklist.OPCOES_FUNCIONALIDADE],
        'opcoes_estetica': [{'valor': v, 'rotulo': r} for v, r in checklist.OPCOES_ESTETICA],
        'fotos': [{'chave': c, 'titulo': t, 'descricao': d, 'obrigatoria': o} for c, t, d, _i, o in checklist.FOTOS],
        'foto_consulta': {'chave': checklist.FOTO_CONSULTA[0], 'titulo': checklist.FOTO_CONSULTA[1],
                          'descricao': checklist.FOTO_CONSULTA[2]},
        'fotos_avaria_max': checklist.FOTOS_AVARIA_MAX,
        'etapas': [{'numero': n, 'titulo': t} for n, t, _i in web.ETAPAS],
        'etapa_do_erro': web.ETAPA_DO_ERRO,
        'passos': _passos(),
        'lojas_contrato': web._lojas_no_contrato(cfg, lojas + outros),
        'contrato_empresa': cfg.contrato_empresa,
        'consulta_imei_url': conteudo.CONSULTA_IMEI_URL,
        'observacao_item_max': OBSERVACAO_ITEM_MAX,
        'numero_venda_max': NUMERO_VENDA_MAX,
        'sem_categoria': cfg.categoria_id is None or not cfg.categoria.is_active,
    })


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def previa(request):
    """{funcionalidades: {chave: OK|OBS|NAO}, estetica: {...}, saude_bateria, modelo, armazenamento}
    → {padrao, motivos, valor}: a etapa "Valor" da web, com a regra do servidor."""
    cfg = configuracao()
    _exige_fazer(request.user, cfg)
    corpo = request.data if hasattr(request.data, 'get') else {}
    validas_f = dict(checklist.OPCOES_FUNCIONALIDADE)
    validas_e = dict(checklist.OPCOES_ESTETICA)
    func = {k: v for k, v in (corpo.get('funcionalidades') or {}).items() if v in validas_f}
    est = {k: v for k, v in (corpo.get('estetica') or {}).items() if v in validas_e}
    bateria_txt = str(corpo.get('saude_bateria') or '').strip().rstrip('%')
    bateria = int(bateria_txt) if bateria_txt.isdigit() and int(bateria_txt) <= 100 else None
    padrao, motivos = calcular_padrao(func, est, bateria)
    from renova.models import PrecoAparelho
    linha = linha_da_tabela('APPLE', str(corpo.get('modelo') or ''), str(corpo.get('armazenamento') or ''),
                            {str(p.pk): p for p in PrecoAparelho.objects.filter(ativo=True)})
    valor = cfg.valor_do_padrao(linha.valor_excelente, padrao) if linha else None
    return Response({'padrao': padrao, 'padrao_nome': dict(checklist.PADROES).get(padrao), 'motivos': motivos,
                     'valor': num(valor), 'na_tabela': linha is not None,
                     'valores': ({letra: num(v) for letra, _n, v in linha.valores(cfg)} if linha else None)})


@api_view(['POST'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def nova(request):
    """Multipart com os campos do formulário da web (aparelho_liga, modelo, imei1…, func_<item>,
    obs_func_<item>, est_<item>, obrig_<item>=on, assinatura, assinatura_cliente…) e as fotos
    (foto_frente, foto_traseira, foto_laterais, foto_tela_ligada, foto_avaria várias, foto_consulta_imei)."""
    cfg = configuracao()
    user = request.user
    _exige_fazer(user, cfg)
    lojas, outros = web._setores()
    sem_categoria = cfg.categoria_id is None or not cfg.categoria.is_active
    renova, gerentes, erros = web.registrar_avaliacao(user, cfg, request.data, request.FILES, lojas + outros,
                                                      sem_categoria)
    if erros:
        etapa = min((web.ETAPA_DO_ERRO.get(c, 8) for c in erros), default=1)
        # ``campos``: o app lê os erros por campo daqui (services/api.ts ErroApi.campos).
        return Response({'erro': 'Confira o que falta na avaliação.', 'erros': erros, 'campos': erros, 'etapa': etapa},
                        status=status.HTTP_400_BAD_REQUEST)
    # As mesmas mensagens da web (renova/views.py ``nova``).
    if gerentes:
        nomes = ', '.join(g.full_name or g.get_username() for g in gerentes)
        mensagem = (f'Avaliação {renova.codigo} enviada para o gerente da loja aprovar ({nomes}). '
                    'A etiqueta e o contrato já podem ser impressos; o chamado abre na aprovação.')
        aviso = None
    else:
        mensagem = f'Avaliação {renova.codigo} salva.'
        aviso = (f'Avaliação {renova.codigo} salva, mas não há gerente do grupo GERENTES na loja '
                 f'{renova.loja.name if renova.loja else ""} para aprovar. Avise o SUPERADMIN.')
    return Response({'id': renova.pk, 'codigo': renova.codigo, 'mensagem': mensagem, 'aviso': aviso,
                     'etiqueta': f'/renova/{renova.pk}/etiqueta/', 'contrato': f'/renova/{renova.pk}/contrato/'},
                    status=status.HTTP_201_CREATED)


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def tabela(request):
    """A tabela de avaliação (renova/views.py ``tabela``): padrões com o desconto e os preços."""
    cfg = configuracao()
    exige_renova(request.user, cfg)
    descontos = cfg.descontos()
    from renova.models import PrecoAparelho
    precos, atualizado_em = [], None
    for p in PrecoAparelho.objects.filter(ativo=True).order_by('marca', 'ordem', 'id'):
        precos.append({'id': p.pk, 'modelo': p.modelo, 'armazenamento': p.armazenamento,
                       'valores': [{'letra': l, 'nome': n, 'valor': num(v)} for l, n, v in p.valores(cfg)]})
        atualizado_em = max(atualizado_em, p.atualizado_em) if atualizado_em else p.atualizado_em
    return Response({
        'padroes': [dict(p, desconto=descontos.get(p['letra'], 0)) for p in conteudo.PADROES_AVALIACAO],
        'precos': precos,
        'atualizado_em': dados.iso(atualizado_em),
        'imagem': _url(request, web._imagem(cfg, 'imagem_tabela')),
    })


@api_view(['GET'])
@authentication_classes(AUTH)
@permission_classes(PERM)
def passo_a_passo(request):
    cfg = configuracao()
    exige_renova(request.user, cfg)
    return Response({'passos': _passos(), 'imagem': _url(request, web._imagem(cfg, 'imagem_passo_a_passo')),
                     'imagem_checklist': _url(request, web._imagem(cfg, 'imagem_checklist'))})


urlpatterns = [
    path('formulario/', formulario, name='m_renova_formulario'),
    path('previa/', previa, name='m_renova_previa'),
    path('nova/', nova, name='m_renova_nova'),
    path('tabela/', tabela, name='m_renova_tabela'),
    path('passo-a-passo/', passo_a_passo, name='m_renova_passo_a_passo'),
]
