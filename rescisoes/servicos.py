"""Regras das Rescisões: formulário, travas de cada passo, documentos, avisos e linha do tempo."""
import logging
import os
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from . import permissoes as perm
from . import prazos
from .models import AcessoRescisoes, ConfigRescisoes, Documento, Evento, Rescisao, TipoDocumento

logger = logging.getLogger(__name__)
R = Rescisao
T = TipoDocumento

TAMANHO_MAXIMO = 15 * 1024 * 1024
EXTENSOES = {'.pdf', '.jpg', '.jpeg', '.png', '.webp', '.doc', '.docx', '.xls', '.xlsx', '.xml', '.txt'}
# Motivos com multa do FGTS (40% ou 20% no acordo): a guia rescisória é exigida para encerrar.
MOTIVOS_COM_GUIA_FGTS = {R.SEM_JUSTA_CAUSA, R.ACORDO, R.ANTECIPA_EXP_EMPREGADOR}


class Regra(Exception):
    """Mensagem para mostrar na tela."""


def _nome(u):
    return (u.get_full_name() or u.username) if u else 'sistema'


# ── Dados do colaborador (cadastro do portal) ──────────────────────────────
def dados_do_colaborador(user):
    filial = user.sector
    cnpj = (user.branch_cnpj or '').strip() or (getattr(filial, 'cnpj_vivo', '') or '')
    return {
        'id': user.pk, 'nome': _nome(user), 'cpf': user.cpf or '', 'cargo': user.job_title or '',
        'admissao': user.admission_date.isoformat() if user.admission_date else '',
        'salario': str(user.salary) if user.salary is not None else '',
        'filial': filial.pk if filial else '', 'filial_nome': filial.name if filial else '',
        'cnpj_filial': cnpj, 'empresa': user.empresa_contratacao or '', 'pix': user.pix_key or '',
        'ativo': user.is_active,
    }


def desligamentos_sem_rescisao():
    """Desligamentos agendados no Acess (com usuário do portal) que ainda não viraram rescisão."""
    try:
        from acess.models import PedidoDesligamento as PD
    except Exception:  # noqa: BLE001
        return []
    limite = timezone.now() - timedelta(days=120)
    return list(PD.objects.filter(tipo=PD.DESLIGAMENTO, status=PD.AGENDADO, colaborador__user__isnull=False,
                                  rescisoes__isnull=True, criado_em__gte=limite)
                .select_related('colaborador__user', 'colaborador__loja_vinculo', 'solicitante')
                .order_by('saida_empresa')[:50])


def sugestao_do_pedido(pedido):
    """Valores iniciais do formulário a partir de um pedido de desligamento do Acess."""
    u = pedido.colaborador.user
    dados = dados_do_colaborador(u)
    loja = pedido.colaborador.loja_vinculo or pedido.colaborador.local
    if loja:
        dados['filial'], dados['filial_nome'] = loja.pk, loja.name
    dados.update({'data_desligamento': pedido.saida_empresa.isoformat(), 'observacao': pedido.observacao or '',
                  'pedido_acess': pedido.pk})
    return dados


# ── Formulário ──────────────────────────────────────────────────────────────
def _data(valor):
    try:
        return date.fromisoformat(str(valor or '').strip())
    except ValueError:
        return None


def _decimal(valor):
    texto = str(valor or '').strip().replace('R$', '').replace(' ', '')
    if not texto:
        return None
    if ',' in texto:
        texto = texto.replace('.', '').replace(',', '.')
    try:
        numero = Decimal(texto)
    except InvalidOperation:
        return 'erro'
    return numero.quantize(Decimal('0.01')) if numero >= 0 else 'erro'


def ler_formulario(post):
    """(dados, erros). Obrigatórios: colaborador, filial, motivo, tipo de aviso e data do desligamento."""
    from users.models import Sector
    User = get_user_model()
    erros, dados = [], {}
    colaborador = None
    if str(post.get('colaborador') or '').isdigit():
        colaborador = User.objects.filter(pk=int(post['colaborador'])).select_related('sector').first()
    if colaborador is None:
        erros.append('Escolha o colaborador.')
    dados['colaborador'] = colaborador
    filial = None
    if str(post.get('filial') or '').isdigit():
        filial = Sector.objects.filter(pk=int(post['filial'])).first()
    if filial is None:
        erros.append('Escolha a filial.')
    dados['filial'] = filial
    motivo = post.get('motivo') or ''
    if motivo not in dict(R.MOTIVOS):
        erros.append('Escolha o motivo do desligamento.')
    dados['motivo'] = motivo
    tipo_aviso = post.get('tipo_aviso') or ''
    if tipo_aviso not in dict(R.AVISOS):
        erros.append('Escolha o tipo de aviso.')
    dados['tipo_aviso'] = tipo_aviso
    dados['data_desligamento'] = _data(post.get('data_desligamento'))
    if dados['data_desligamento'] is None:
        erros.append('Informe a data do desligamento.')
    for campo, rotulo in (('data_aviso', 'data do aviso'), ('admissao', 'data de admissão')):
        valor = post.get(campo)
        dados[campo] = _data(valor)
        if valor and dados[campo] is None:
            erros.append(f'A {rotulo} está inválida.')
    if dados['admissao'] and dados['data_desligamento'] and dados['admissao'] > dados['data_desligamento']:
        erros.append('A admissão está depois do desligamento.')
    if dados['data_aviso'] and dados['data_desligamento'] and dados['data_aviso'] > dados['data_desligamento']:
        erros.append('O aviso está depois do desligamento.')
    for campo, rotulo in (('salario', 'salário'), ('valor_liquido', 'valor líquido')):
        dados[campo] = _decimal(post.get(campo))
        if dados[campo] == 'erro':
            erros.append(f'O {rotulo} está inválido.')
            dados[campo] = None
    forma = post.get('forma_pagamento') or R.PIX
    dados['forma_pagamento'] = forma if forma in dict(R.FORMAS) else R.PIX
    for campo, limite in (('cargo', 100), ('cpf', 14), ('cnpj_filial', 20), ('empresa', 150),
                          ('dados_pagamento', 300), ('observacao', 3000)):
        dados[campo] = str(post.get(campo) or '').strip()[:limite]
    dados['pedido_acess'] = None
    if str(post.get('pedido_acess') or '').isdigit():
        from acess.models import PedidoDesligamento
        dados['pedido_acess'] = PedidoDesligamento.objects.filter(pk=int(post['pedido_acess'])).first()
    # O que ficou em branco vem do cadastro.
    if colaborador is not None:
        base = dados_do_colaborador(colaborador)
        dados['nome'] = base['nome']
        for campo in ('cargo', 'cpf', 'cnpj_filial', 'empresa'):
            dados[campo] = dados[campo] or base[campo]
        if dados['admissao'] is None:
            dados['admissao'] = colaborador.admission_date
        if dados['salario'] is None:
            dados['salario'] = colaborador.salary
        if not dados['dados_pagamento'] and dados['forma_pagamento'] == R.PIX and base['pix']:
            dados['dados_pagamento'] = f'PIX: {base["pix"]}'
    return dados, erros


CAMPOS = ['colaborador', 'nome', 'cpf', 'cargo', 'admissao', 'salario', 'filial', 'cnpj_filial', 'empresa',
          'motivo', 'tipo_aviso', 'data_aviso', 'data_desligamento', 'observacao', 'valor_liquido',
          'forma_pagamento', 'dados_pagamento', 'pedido_acess']


def _texto(valor):
    if valor is None or valor == '':
        return '—'
    if isinstance(valor, date):
        return valor.strftime('%d/%m/%Y')
    return str(valor)


# ── Linha do tempo ──────────────────────────────────────────────────────────
def registrar(r, autor, acao, texto='', de='', para=''):
    return Evento.objects.create(rescisao=r, autor=autor, acao=acao, texto=texto[:4000], de_status=de,
                                 para_status=para, rodada=r.rodada)


def _mudar(r, autor, acao, novo, texto=''):
    antigo = r.status
    r.status = novo
    r.save()
    registrar(r, autor, acao, texto, antigo, novo)


# ── Exigências ──────────────────────────────────────────────────────────────
def tipos_anexados(r):
    return {d.tipo for d in r.documentos.all() if not d.removido}


def docs_exigidos(r, cfg, fase):
    if fase == 'envio':
        exigidos = list(cfg.docs_envio or [])
        if r.tipo_aviso in (R.TRABALHADO, R.INDENIZADO) or r.motivo == R.PEDIDO_DEMISSAO:
            exigidos.append(T.AVISO)
    else:
        exigidos = list(cfg.docs_encerramento or [])
        if r.motivo in MOTIVOS_COM_GUIA_FGTS:
            exigidos.append(T.FGTS)
        exigidos.append(T.COMPROVANTE)
    vistos, saida = set(), []
    for tipo in exigidos:
        if tipo in T.ROTULOS and tipo not in vistos:
            vistos.add(tipo)
            saida.append(tipo)
    return saida


def faltam_docs(r, cfg, fase):
    tem = tipos_anexados(r)
    return [t for t in docs_exigidos(r, cfg, fase) if t not in tem]


def pendencias_envio(r, cfg):
    faltas = []
    obrigatorios = [('colaborador_id', 'colaborador'), ('filial_id', 'filial'), ('motivo', 'motivo'),
                    ('tipo_aviso', 'tipo de aviso'), ('data_desligamento', 'data do desligamento'),
                    ('admissao', 'data de admissão'), ('cargo', 'cargo'), ('cnpj_filial', 'CNPJ da filial'),
                    ('valor_liquido', 'valor líquido a pagar'), ('dados_pagamento', 'dados para o pagamento')]
    for campo, rotulo in obrigatorios:
        if getattr(r, campo) in (None, ''):
            faltas.append(f'Preencher {rotulo}')
    if r.tipo_aviso == R.TRABALHADO and not r.data_aviso:
        faltas.append('Preencher data do aviso (aviso trabalhado)')
    for tipo in faltam_docs(r, cfg, 'envio'):
        faltas.append(f'Anexar {T.ROTULOS[tipo]}')
    return faltas


def pendencias_encerramento(r, cfg):
    faltas = []
    if not r.pago_em:
        faltas.append('Registrar o pagamento (Contas a Pagar)')
    for tipo in faltam_docs(r, cfg, 'encerramento'):
        if tipo != T.COMPROVANTE or r.pago_em:
            faltas.append(f'Anexar {T.ROTULOS[tipo]}')
    return faltas


def aprovacoes_da_rodada(r):
    return list(r.eventos.filter(acao=Evento.APROVOU, rodada=r.rodada).select_related('autor'))


def pendencias(r, cfg):
    """O que está travando o próximo passo, e com quem está."""
    if r.status in (R.RASCUNHO, R.DEVOLVIDA):
        return 'DP', pendencias_envio(r, cfg)
    if r.status == R.APROVACAO:
        faltam = max(cfg.aprovacoes_necessarias - len(aprovacoes_da_rodada(r)), 0)
        return 'Gestores', [f'Falta{"m" if faltam > 1 else ""} {faltam} aprovação(ões) de gestor'] if faltam else []
    if r.status == R.PAGAMENTO:
        return 'Contas a Pagar', ['Pagar e anexar o comprovante de pagamento']
    if r.status == R.FINALIZACAO:
        return 'DP', pendencias_encerramento(r, cfg)
    return '', []


# ── Documentos ──────────────────────────────────────────────────────────────
def _validar_arquivo(arquivo):
    if not arquivo:
        raise Regra('Escolha o arquivo.')
    ext = os.path.splitext(arquivo.name or '')[1].lower()
    if ext not in EXTENSOES:
        raise Regra('Tipo de arquivo não aceito (use PDF, imagem, Word, Excel ou XML).')
    if arquivo.size > TAMANHO_MAXIMO:
        raise Regra('Arquivo maior que 15 MB.')


def _salvar_documento(r, autor, tipo, arquivo):
    _validar_arquivo(arquivo)
    doc = Documento(rescisao=r, tipo=tipo, nome_original=(arquivo.name or '')[:255],
                    content_type=(getattr(arquivo, 'content_type', '') or '')[:120], tamanho=arquivo.size or 0,
                    enviado_por=autor)
    doc.arquivo.save(arquivo.name, arquivo, save=False)
    doc.save()
    registrar(r, autor, Evento.ANEXOU, f'{T.ROTULOS[tipo]}: {doc.nome_original}')
    return doc


def anexar(r, autor, tipo, arquivo):
    if not perm.e_dp(autor):
        raise Regra('Só o DP anexa documentos.')
    if not r.aberta:
        raise Regra('Rescisão encerrada ou cancelada: reabra para anexar.')
    if tipo not in T.DO_DP:
        raise Regra('Escolha o tipo do documento.')
    with transaction.atomic():
        return _salvar_documento(r, autor, tipo, arquivo)


def remover_documento(r, autor, doc):
    if not perm.e_dp(autor):
        raise Regra('Só o DP tira documentos.')
    if r.status not in R.COM_DP or doc.tipo == T.COMPROVANTE:
        raise Regra('Este documento não pode ser tirado agora.')
    doc.removido = True
    doc.save(update_fields=['removido'])
    registrar(r, autor, Evento.REMOVEU, f'{T.ROTULOS.get(doc.tipo, doc.tipo)}: {doc.nome_original}')


# ── Passos ──────────────────────────────────────────────────────────────────
def criar(autor, dados, documentos=()):
    if not perm.e_dp(autor):
        raise Regra('Só o DP lança rescisões.')
    with transaction.atomic():
        r = Rescisao(criado_por=autor, **{c: dados.get(c) for c in CAMPOS if c in dados})
        r.nome = dados.get('nome') or ''
        r.save()
        registrar(r, autor, Evento.CRIOU, f'{r.get_motivo_display()} — desligamento em {_texto(r.data_desligamento)}',
                  '', r.status)
        for tipo, arquivo in documentos:
            if tipo in T.DO_DP and arquivo:
                _salvar_documento(r, autor, tipo, arquivo)
    return r


def editar(r, autor, dados):
    if not perm.e_dp(autor):
        raise Regra('Só o DP edita a rescisão.')
    if r.status not in (R.RASCUNHO, R.DEVOLVIDA):
        raise Regra('Só dá para editar antes de enviar para aprovação (ou quando voltar devolvida).')
    mudancas = []
    rotulos = {f.name: f.verbose_name for f in Rescisao._meta.fields}
    for campo in CAMPOS:
        if campo not in dados or campo == 'pedido_acess':
            continue
        antes, depois = getattr(r, campo), dados[campo]
        if (antes or None) != (depois or None):
            escolhas = dict(Rescisao._meta.get_field(campo).choices or [])
            ta, td = _texto(escolhas.get(antes, antes)), _texto(escolhas.get(depois, depois))
            if campo == 'salario' and not perm.ve_salario(autor):
                ta = td = '***'
            mudancas.append(f'{rotulos.get(campo, campo)}: {ta} → {td}')
            setattr(r, campo, depois)
    if mudancas:
        with transaction.atomic():
            r.save()
            registrar(r, autor, Evento.EDITOU, '\n'.join(mudancas))
    return mudancas


def enviar(r, autor):
    if not perm.e_dp(autor):
        raise Regra('Só o DP envia para aprovação.')
    if r.status not in (R.RASCUNHO, R.DEVOLVIDA):
        raise Regra('Esta rescisão não está com o DP.')
    faltas = pendencias_envio(r, ConfigRescisoes.atual())
    if faltas:
        raise Regra('Falta: ' + '; '.join(faltas) + '.')
    with transaction.atomic():
        if r.enviada_em:
            r.rodada += 1
        r.enviada_em = timezone.now()
        _mudar(r, autor, Evento.ENVIOU, R.APROVACAO, 'Reenviada depois da correção.' if r.rodada > 1 else '')
    _avisar(destinatarios(Rescisao.APROVACAO, r), f'Rescisão para aprovar: {r.nome}', r, autor)
    return r


def aprovar(r, autor, texto=''):
    if r.status != R.APROVACAO:
        raise Regra('Esta rescisão não está na conferência dos gestores.')
    if not perm.pode_aprovar(autor, r):
        raise Regra('Esta rescisão não é da sua alçada.')
    if any(e.autor_id == autor.pk for e in aprovacoes_da_rodada(r)):
        raise Regra('Você já aprovou esta rescisão.')
    cfg = ConfigRescisoes.atual()
    feitas = len(aprovacoes_da_rodada(r)) + 1
    # O SUPERADMIN aprova sozinho (sem travas); os gestores somam até o número configurado.
    liberou = feitas >= max(cfg.aprovacoes_necessarias, 1) or perm.e_superadmin(autor)
    with transaction.atomic():
        registrar(r, autor, Evento.APROVOU, texto.strip(), r.status, R.PAGAMENTO if liberou else r.status)
        if liberou:
            r.aprovada_em = timezone.now()
            r.status = R.PAGAMENTO
            r.save()
    if liberou:
        _avisar(destinatarios(R.PAGAMENTO, r), f'Rescisão aprovada para pagar: {r.nome}', r, autor)
    return liberou


def devolver(r, autor, motivo):
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise Regra('Diga o motivo da devolução (o que precisa ser corrigido).')
    if r.status == R.APROVACAO:
        if not perm.pode_aprovar(autor, r):
            raise Regra('Esta rescisão não é da sua alçada.')
    elif r.status == R.PAGAMENTO:
        if not perm.e_contas_pagar(autor):
            raise Regra('Só o Contas a Pagar devolve nesta etapa.')
    else:
        raise Regra('Nesta etapa não há o que devolver.')
    with transaction.atomic():
        r.ultima_devolucao = motivo[:3000]
        _mudar(r, autor, Evento.DEVOLVEU, R.DEVOLVIDA, motivo)
    _avisar(destinatarios(R.DEVOLVIDA, r), f'Rescisão devolvida para correção: {r.nome}', r, autor, motivo)
    return r


def pagar(r, autor, pago_em, valor_pago, comprovante):
    if not perm.e_contas_pagar(autor):
        raise Regra('Só o Contas a Pagar registra o pagamento.')
    if r.status != R.PAGAMENTO:
        raise Regra('Esta rescisão não está no Contas a Pagar.')
    pago_em = _data(pago_em) if not isinstance(pago_em, date) else pago_em
    if pago_em is None:
        raise Regra('Informe a data do pagamento.')
    if pago_em > timezone.localdate():
        raise Regra('A data do pagamento não pode ser no futuro.')
    if not comprovante:
        raise Regra('Anexe o comprovante de pagamento.')
    valor = _decimal(valor_pago)
    if valor == 'erro':
        raise Regra('O valor pago está inválido.')
    cfg = ConfigRescisoes.atual()
    with transaction.atomic():
        r.pago_em = pago_em
        r.valor_pago = valor if valor is not None else r.valor_liquido
        _salvar_documento(r, autor, T.COMPROVANTE, comprovante)
        calc = prazos.calcular(r, cfg)
        texto = f'Pago em {_texto(pago_em)} — R$ {r.valor_pago or "—"}.'
        if calc['multa_477']:
            texto += ' Fora do prazo legal (multa do art. 477 §8º).'
        _mudar(r, autor, Evento.PAGOU, R.FINALIZACAO, texto)
        if not pendencias_encerramento(r, cfg):
            _encerrar(r, autor, 'Documentos finais já estavam anexados.')
    _avisar(destinatarios(R.FINALIZACAO, r), f'Rescisão paga: {r.nome}', r, autor)
    return r


def _encerrar(r, autor, texto=''):
    r.encerrada_em = timezone.now()
    _mudar(r, autor, Evento.ENCERROU, R.ENCERRADA, texto)


def encerrar(r, autor):
    if not perm.e_dp(autor):
        raise Regra('Só o DP encerra a rescisão.')
    if r.status != R.FINALIZACAO:
        raise Regra('A rescisão só se encerra depois do pagamento.')
    faltas = pendencias_encerramento(r, ConfigRescisoes.atual())
    if faltas:
        raise Regra('Falta: ' + '; '.join(faltas) + '.')
    with transaction.atomic():
        _encerrar(r, autor)
    return r


def cancelar(r, autor, motivo):
    if not perm.e_dp(autor):
        raise Regra('Só o DP cancela a rescisão.')
    if not r.aberta or r.status == R.FINALIZACAO:
        raise Regra('Rescisão paga ou encerrada não se cancela.')
    motivo = (motivo or '').strip()
    if len(motivo) < 5:
        raise Regra('Diga o motivo do cancelamento.')
    with transaction.atomic():
        _mudar(r, autor, Evento.CANCELOU, R.CANCELADA, motivo)
    return r


def reabrir(r, autor, motivo):
    if not perm.e_superadmin(autor):
        raise Regra('Só o SUPERADMIN reabre.')
    if r.status not in (R.ENCERRADA, R.CANCELADA):
        raise Regra('A rescisão já está aberta.')
    novo = R.FINALIZACAO if r.status == R.ENCERRADA else R.RASCUNHO
    with transaction.atomic():
        r.encerrada_em = None
        _mudar(r, autor, Evento.REABRIU, novo, (motivo or '').strip())
    return r


def comentar(r, autor, texto):
    texto = (texto or '').strip()
    if not texto:
        raise Regra('Escreva a observação.')
    registrar(r, autor, Evento.COMENTOU, texto)
    alvo = {u for e in r.eventos.exclude(autor=None).select_related('autor') for u in [e.autor]}
    _avisar([u for u in alvo if u.pk != autor.pk], f'Nova observação na rescisão de {r.nome}', r, autor, texto)


# ── Avisos (sino do portal + push, em segundo plano) ────────────────────────
def destinatarios(etapa, r):
    """Quem age na etapa: DP (rascunho/devolvida/finalização), gestores da alçada, Contas a Pagar."""
    qs = AcessoRescisoes.objects.filter(user__is_active=True).select_related('user').prefetch_related('lojas')
    if etapa == R.APROVACAO:
        saida = []
        for a in qs.filter(papel=AcessoRescisoes.GESTOR):
            lojas = {s.pk for s in a.lojas.all()}
            if not lojas or r.filial_id in lojas:
                saida.append(a.user)
        return saida
    if etapa == R.PAGAMENTO:
        return [a.user for a in qs.filter(papel=AcessoRescisoes.CONTAS_PAGAR)]
    usuarios = [a.user for a in qs.filter(papel=AcessoRescisoes.DP)]
    if r.criado_por_id and r.criado_por.is_active and r.criado_por not in usuarios:
        usuarios.append(r.criado_por)
    return usuarios


def _avisar(usuarios, titulo, r, autor, texto=''):
    usuarios = [u for u in usuarios if u and u.pk != getattr(autor, 'pk', None)]
    if not usuarios:
        return
    from core.utils import em_segundo_plano
    ids = [u.pk for u in usuarios]
    url = reverse('rescisoes:detalhe', args=[r.pk])
    mensagem = f'{r.nome} — {r.filial.name if r.filial_id else ""}. ' + (texto[:300] if texto else '')
    em_segundo_plano(enviar_avisos, ids, titulo, mensagem.strip(), url, getattr(autor, 'pk', None),
                     nome='rescisoes-aviso')


def enviar_avisos(ids, titulo, mensagem, url, autor_id):
    """Sino do portal e push. Aviso nunca derruba a rescisão; em teste, o push não sai."""
    User = get_user_model()
    usuarios = list(User.objects.filter(pk__in=ids, is_active=True))
    if not usuarios:
        return 0
    try:
        from notifications.models import (NotificationCategory, NotificationPreference, PushNotification,
                                          UserNotification)
        desligados = set(NotificationPreference.objects.filter(user__in=usuarios, in_app_enabled=False)
                         .values_list('user_id', flat=True))
        alvo = [u for u in usuarios if u.pk not in desligados]
        if alvo:
            categoria = NotificationCategory.objects.filter(name='Rescisões').order_by('id').first() \
                or NotificationCategory.objects.create(name='Rescisões', icon='fas fa-file-signature', color='rose')
            aviso = PushNotification.objects.create(
                title=titulo[:200], message=mensagem, category=categoria, notification_type='TASK',
                priority='HIGH', icon='fas fa-file-signature', action_url=url, action_text='Abrir rescisão',
                created_by_id=autor_id, is_sent=True, sent_at=timezone.now(), extra_data={'origem': 'rescisoes'})
            UserNotification.objects.bulk_create([UserNotification(notification=aviso, user=u) for u in alvo],
                                                 ignore_conflicts=True)
    except Exception:  # noqa: BLE001
        logger.warning('Rescisões: aviso no sino não registrado', exc_info=True)
    from core.utils import processo_de_teste
    if processo_de_teste():
        return len(usuarios)
    try:
        from notifications.push_utils import send_push_notification_to_users
        send_push_notification_to_users(usuarios, titulo[:120], mensagem[:240], action_url=url)
    except Exception:  # noqa: BLE001
        logger.warning('Rescisões: push não enviado', exc_info=True)
    return len(usuarios)
