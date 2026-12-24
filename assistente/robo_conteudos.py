"""O robô que mantém o Confi.IA em dia: lê o Conteúdos Vivo e o Trade Marketing, publica no acervo e no feed.

Pedido de 21/12/2026:

* "configurar o acesso do conteudosvivo para fazer a leitura e extrair todas as informações 6:00 da manhã, 12:00 e
  17:00 todos os dias" e um botão "Fazer varredura";
* "faça também uma busca diaria no trademarketing-leste ... pegue somente as informações atualizadas e se atente a
  vigência";
* "traga sempre as novidades em formato de feed abaixo do chat" e "verifique tudo o que está em revisão".

Como funciona:

1. **Agenda** — ``tarefas_agendadas()`` entra no agendador diário (core/agendador_diario.py) com uma chave por horário
   (``conteudos_vivo_0600``...). O Conteúdos Vivo só entra com login e senha guardados; robô pausado não entra.
2. **Trava** — ``rodando_desde`` é pego por UPDATE condicional: duas leituras nunca correm juntas (a que ficou presa
   por queda do servidor vence em ``TRAVA_VENCE``).
3. **Leitura** — conteudos_vivo.py / trade_marketing.py trazem as matérias. Cada uma vira um ``ItemConteudo``; o
   SHA-256 do texto (sem token) diz se mudou.
4. **Publicação** — o item vira documento do acervo (tipo Conteúdos Vivo / Trade Marketing), atualizado no mesmo lugar;
   vencido, substituído ou removido sai da busca. Item de remuneração (IC3, IC6, fator, extrato) fica num caminho
   ``restrito/`` que só o SUPERADMIN que pergunta recebe.
5. **Novidades** — novo, atualizado (com o que mudou), futuro e encerrado, uma por revisão (sem repetir). Na primeira
   leitura só o publicado nos últimos ``DIAS_DE_NOVIDADE`` vira novidade, para o feed não nascer com o portal inteiro.
6. **Fichas em revisão** — depois de cada leitura do Conteúdos Vivo, cada ficha em revisão é procurada no que foi lido
   e o resultado fica em ``VerificacaoFicha``. A ficha não muda: publicar continua sendo da gestão.

Erros: acesso recusado ou pedido de verificação pausam e avisam (nunca insistem); erro técnico tenta no próximo
horário e nunca pede senha; lista vazia não é remoção (item só encerra depois de sumir em duas leituras completas).
"""
import base64
import difflib
import hashlib
import io
import json
import logging
import re
import subprocess
import sys
import threading
import time
from collections import Counter
from datetime import time as hora, timedelta

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.db import close_old_connections, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import conteudos_vivo as cv, espelho as esp, manuais, trade_marketing as tmk
from .colaborador import normalizar
from .conhecimento_acervo import _pedacos
from .conhecimento_busca import GENERICAS, Indice, tokens
from .models import (BannerConteudo, FichaConhecimento, FonteConhecimento, ItemConteudo, LeituraNovidades, Novidade, RoboConteudo,
                     TrechoConhecimento, VarreduraConteudo, VerificacaoFicha)

logger = logging.getLogger(__name__)

VIVO, TRADE = RoboConteudo.CONTEUDOS_VIVO, RoboConteudo.TRADE_MARKETING
LOGIN_VIVO = cv.LOGIN_PADRAO
URL_TRADE = tmk.URL_PADRAO
ROTAS_OBRIGATORIAS = cv.ROTAS_OBRIGATORIAS
HORARIOS_PADRAO = {VIVO: '06:00,12:00,17:00', TRADE: '06:30'}
CANAIS = [(6, 'Revenda'), (10, 'Revenda EA'), (5, 'Loja Própria'), (3, 'PAP Mobile'), (7, 'Televendas'),
          (8, 'Vivo Prime'), (9, 'OVVI'), (1, 'Administrativo')]
TRAVA_VENCE = timedelta(minutes=45)      # sem sinal de vida (a leitura renova a trava a cada matéria): caiu com o servidor
DIAS_DE_NOVIDADE = 7
FALTAS_PARA_ENCERRAR = 2
RELER_DEPOIS = timedelta(hours=20)       # matéria sem sinal de mudança na lista é relida uma vez por dia
MAX_ARQUIVOS_TRADE = 60          # arquivos do Trade baixados por leitura (o resto vem na próxima)
MAX_MIDIAS_LEITURA = 800        # imagens do texto das matérias por leitura do Conteúdos Vivo
MAX_MIDIAS_ITEM = 30
MAX_ANEXOS_ITEM = 10            # anexos guardados por matéria
# "Buscar todo o Conteúdos Vivo" (22/12/2026): lê todas as matérias, baixa de novo as fotos e os anexos e segue os links
# para matérias que não estão na lista do portal, tudo na mesma leitura (sem os limites acima).
MAX_MIDIAS_ITEM_TUDO, MAX_ANEXOS_ITEM_TUDO, MAX_DOS_LINKS = 200, 40, 300
FALHAS_DE_MIDIA = 3             # imagem que falhou 3 vezes no mesmo endereço é deixada de lado
# Banners do portal: (tipo, quantos). Carrossel da página inicial, informativo e Vivo em Pauta.
TIPOS_BANNER = ((BannerConteudo.PRINCIPAL, 10), (BannerConteudo.INFORMATIVO, 3), (BannerConteudo.PAUTA, 3))
LARGURA_BANNER = 1600
# Capas (21/12/2026, "puxar as imagens"): baixadas, reduzidas para JPEG e guardadas no armazenamento do portal pelo
# conteúdo (o mesmo arquivo não sobe duas vezes). O endereço da fonte fica sem token em extra['imagem_origem'];
# a capa só é baixada de novo se ele mudar. Três falhas seguidas no mesmo endereço = desiste até ele mudar
# (a capa antiga continua até a nova vir).
MAX_IMAGENS = 150               # por leitura do Conteúdos Vivo (a primeira leitura completa as outras)
MAX_CAPAS_TRADE = 40
PASTA_IMAGENS = 'assistente/robo/imagens/'
CHAVES_IMAGEM = ('imagem', 'imagem_origem', 'imagem_falhou', 'imagem_falhas')
CHAVES_OLHO = ('olho', 'olho_por', 'olho_em')    # o olhinho da matéria: a escolha do SUPERADMIN (23/12/2026)
OLHO_ABERTO, OLHO_FECHADO = 'aberto', 'fechado'
FORMATOS_IMAGEM = ('png', 'jpg', 'jpeg', 'webp', 'gif')
PREFIXO = {VIVO: 'ConteudosVivo/', TRADE: 'TradeMarketing/'}
TIPO_DA_FONTE = {VIVO: FonteConhecimento.VIVO, TRADE: FonteConhecimento.TRADE}
SECOES_RESTRITAS = {'IC3 Multiplicador de Qualidade', 'IC6 Bonificações e Campanhas'}
SECOES_DESTAQUE = {'Se Liga', 'Alerta Máximo', 'Novidades da Semana', 'Mural'}
EM_THREAD = True                         # o botão "Fazer varredura" não segura a página
ESPERA = time.sleep                      # espera entre tentativas de um pedido que falhou


def _http(fonte):
    """Quem faz os pedidos (None = requests). O teste troca por um portal falso."""
    return None


# ---------------------------------------------------------------------------
# Configuração
# ---------------------------------------------------------------------------
def robo(fonte):
    padrao = {'url': LOGIN_VIVO if fonte == VIVO else URL_TRADE, 'horarios': HORARIOS_PADRAO[fonte]}
    obj, _ = RoboConteudo.objects.get_or_create(fonte=fonte, defaults=padrao)
    return obj


def _fernet():
    chave = getattr(settings, 'ROBO_CONTEUDOS_CHAVE', '') or ''
    bruta = hashlib.sha256(b'robo-conteudos-vivo:' + (chave or settings.SECRET_KEY).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(bruta))


def senha(r):
    if not r.senha_cifrada:
        return ''
    try:
        return _fernet().decrypt(r.senha_cifrada.encode()).decode()
    except (InvalidToken, ValueError):
        logger.warning('Robô de conteúdos: a senha guardada não decifra (SECRET_KEY trocada?).')
        return ''


def horarios(r):
    return _ler_horarios(r.horarios)[0]


def _ler_horarios(texto):
    """(['06:00', ...], [inválidos])"""
    validos, ruins = set(), []
    for parte in re.split(r'[,;\s]+', texto or ''):
        if not parte:
            continue
        m = re.fullmatch(r'(\d{1,2})(?::|h)?(\d{2})?', parte.strip().lower())
        if m and int(m.group(1)) < 24 and int(m.group(2) or 0) < 60:
            validos.add(f'{int(m.group(1)):02d}:{int(m.group(2) or 0):02d}')
        else:
            ruins.append(parte)
    return sorted(validos), ruins


def guardar(r, dados, user):
    """Grava a configuração da tela. Devolve a lista de erros (com erro, nada muda)."""
    erros = []
    url = (dados.get('url') or '').strip() or (LOGIN_VIVO if r.fonte == VIVO else URL_TRADE)
    if not url.startswith('https://'):
        erros.append('O endereço precisa começar com https://.')
    lista, ruins = _ler_horarios(dados.get('horarios', ''))
    if ruins:
        erros.append('Horário inválido: ' + ', '.join(ruins) + ' (use 06:00, 12:00, 17:00).')
    elif not lista:
        erros.append('Horário: informe ao menos um.')
    canal = r.canal
    if r.fonte == VIVO:
        try:
            canal = int(dados.get('canal') or 6)
        except ValueError:
            canal = -1
        if canal not in dict(CANAIS):
            erros.append('Canal inválido.')
        if not re.fullmatch(r'[A-Za-z]{2}', (dados.get('uf') or '').strip()):
            erros.append('UF: use a sigla (ES, RJ...).')
    if erros:
        return erros
    nova_senha = dados.get('senha') or ''
    mudou_acesso = nova_senha or (r.fonte == VIVO and (dados.get('login') or '').strip() != r.login) or url != r.url
    r.url, r.horarios, r.ativo, r.atualizado_por = url, ','.join(lista), bool(dados.get('ativo')), user
    if r.fonte == VIVO:
        r.canal, r.uf, r.login = canal, dados['uf'].strip().upper(), (dados.get('login') or '').strip()[:200]
        if nova_senha:
            r.senha_cifrada = _fernet().encrypt(nova_senha.encode()).decode()
    if mudou_acesso and r.situacao == RoboConteudo.PAUSADO:
        r.situacao, r.situacao_detalhe = RoboConteudo.NOVO, 'Acesso alterado: teste ou aguarde a próxima leitura.'
    r.save()
    return []


def revogar(r, user):
    """Apaga a senha guardada: o Conteúdos Vivo para de ser lido até alguém digitar de novo."""
    RoboConteudo.objects.filter(pk=r.pk).update(
        senha_cifrada='', situacao=RoboConteudo.NOVO, atualizado_por=user, atualizado_em=timezone.now(),
        situacao_detalhe='Acesso revogado: a senha guardada foi apagada.')


def mudar_agenda(r, ligado, user):
    RoboConteudo.objects.filter(pk=r.pk).update(ativo=ligado, atualizado_por=user, atualizado_em=timezone.now())


# ---------------------------------------------------------------------------
# Agenda
# ---------------------------------------------------------------------------
_ROBOS_CRIADOS = {'ok': False}


def tarefas_agendadas():
    """[(chave, hora, 'modulo.funcao', descrição)] para o agendador diário."""
    if not _ROBOS_CRIADOS['ok']:
        robo(VIVO)
        robo(TRADE)
        _ROBOS_CRIADOS['ok'] = True
    saida = []
    for r in RoboConteudo.objects.filter(ativo=True).exclude(situacao=RoboConteudo.PAUSADO):
        if r.fonte == VIVO and not r.tem_senha:
            continue
        prefixo, funcao = (('conteudos_vivo', 'assistente.robo_conteudos.rodar_vivo') if r.fonte == VIVO
                           else ('trade_marketing', 'assistente.robo_conteudos.rodar_trade'))
        for h in horarios(r):
            hh, mm = (int(x) for x in h.split(':'))
            saida.append((f'{prefixo}_{hh:02d}{mm:02d}', hora(hh, mm), funcao, f'{r.get_fonte_display()}: leitura das {h}'))
    return saida


def proxima_leitura(r, agora=None):
    if not r.ativo or r.situacao == RoboConteudo.PAUSADO or (r.fonte == VIVO and not r.tem_senha):
        return None
    agora = timezone.localtime(agora or timezone.now())
    for dias in (0, 1):
        dia = agora.date() + timedelta(days=dias)
        for h in horarios(r):
            hh, mm = (int(x) for x in h.split(':'))
            alvo = timezone.make_aware(timezone.datetime(dia.year, dia.month, dia.day, hh, mm))
            if alvo > agora:
                return alvo
    return None


def o_que_leu(v):
    """'405 matérias, sendo 42 POPs, com 541 anexos': o que uma leitura conferiu."""
    def n(quantos, um, varios):
        return f'{quantos} {um if quantos == 1 else varios}'
    return n(v.lidos, 'matéria', 'matérias') + (f', sendo {n(v.pops, "POP", "POPs")}' if v.pops else '') + (
        f', com {n(v.anexos, "anexo", "anexos")}' if v.anexos else '')


def _resumo(v):
    if v is None:
        return 'Outra leitura já estava em andamento.'
    return (f'{v.get_situacao_display()}: {o_que_leu(v)}, {v.novos} novas, {v.alterados} alteradas, '
            f'{v.encerrados} encerradas, {v.novidades} novidades. {v.detalhe}')[:1900]


def rodar_vivo():
    return _resumo(varrer(VIVO, origem=VarreduraConteudo.AGENDA))


def rodar_trade():
    return _resumo(varrer(TRADE, origem=VarreduraConteudo.AGENDA))


# ---------------------------------------------------------------------------
# Trava e execução
# ---------------------------------------------------------------------------
def _pegar_trava(r):
    agora = timezone.now()
    return bool(RoboConteudo.objects.filter(pk=r.pk)
                .filter(Q(rodando_desde__isnull=True) | Q(rodando_desde__lt=agora - TRAVA_VENCE))
                .update(rodando_desde=agora))


def varrer(fonte, origem=VarreduraConteudo.AGENDA, user=None, hoje=None):
    """Lê agora, nesta thread. None se outra leitura já está correndo."""
    r = robo(fonte)
    if fonte == VIVO and not r.tem_senha:
        return None
    if not _pegar_trava(r):
        return None
    v = VarreduraConteudo.objects.create(robo=r, origem=origem, pedida_por=user)
    _executar(r.pk, v.pk, hoje)
    v.refresh_from_db()
    return v


def pedir_varredura(fonte, user, em_thread=None, tudo=False):
    """O botão "Fazer varredura": (varredura, aviso). Sem trava livre ou sem senha: (None, motivo).
    ``tudo``: o "Buscar todo o Conteúdos Vivo" (só essa fonte)."""
    r = robo(fonte)
    if fonte == VIVO and not r.tem_senha:
        return None, 'Configure o login e a senha do Conteúdos Vivo antes de fazer a varredura.'
    if not _pegar_trava(r):
        return None, f'O robô já está lendo o {r.get_fonte_display()}: espere essa leitura terminar.'
    tudo = tudo and fonte == VIVO
    v = VarreduraConteudo.objects.create(robo=r, pedida_por=user, progresso='Começando…',
                                         origem=VarreduraConteudo.COMPLETA if tudo else VarreduraConteudo.MANUAL)
    if EM_THREAD if em_thread is None else em_thread:
        _disparar(r, v)
        return v, (('Busca de todo o Conteúdos Vivo começou (todas as matérias, fotos e anexos). Leva vários minutos. '
                    if tudo else f'Varredura do {r.get_fonte_display()} começou. ') + 'A situação abaixo se atualiza sozinha; '
                   'pode sair da página.')
    _executar(r.pk, v.pk)
    v.refresh_from_db()
    return v, f'Varredura do {r.get_fonte_display()}: {_resumo(v)}'


def _disparar(r, v):
    """Num processo à parte (o gunicorn recicla os dele a cada 2.000 pedidos e levava a leitura junto); numa thread se
    o processo não abrir."""
    try:
        subprocess.Popen([sys.executable, str(settings.BASE_DIR / 'manage.py'), 'ler_conteudos', str(v.pk)],
                         cwd=str(settings.BASE_DIR), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         start_new_session=True)
    except OSError as exc:
        logger.warning('Robô de conteúdos: o processo da varredura %s não abriu (%s); vai numa thread', v.pk, exc)
        threading.Thread(target=_em_segundo_plano, args=(r.pk, v.pk), name=f'robo-{r.fonte.lower()}',
                         daemon=True).start()


def _em_segundo_plano(robo_pk, varredura_pk):
    try:
        _executar(robo_pk, varredura_pk)
    except Exception:  # noqa: BLE001 — a thread nunca derruba nada
        logger.exception('Robô de conteúdos: varredura %s quebrou', varredura_pk)
    finally:
        close_old_connections()


def _sinal_de_vida(v):
    """Renova a trava: leitura longa não perde a vez, e a que caiu com o servidor libera em TRAVA_VENCE."""
    RoboConteudo.objects.filter(pk=v.robo_id).update(rodando_desde=timezone.now())


def _progresso(v, texto):
    _sinal_de_vida(v)
    v.progresso = texto[:200]
    VarreduraConteudo.objects.filter(pk=v.pk).update(progresso=v.progresso, lidos=v.lidos, novos=v.novos,
                                                      alterados=v.alterados, novidades=v.novidades,
                                                      por_secao=v.por_secao)


def _executar(robo_pk, varredura_pk, hoje=None):
    r = RoboConteudo.objects.get(pk=robo_pk)
    v = VarreduraConteudo.objects.get(pk=varredura_pk)
    hoje = hoje or timezone.localdate()
    RoboConteudo.objects.filter(pk=r.pk).update(ultima_tentativa_em=timezone.now())
    # leitura que ficou "Lendo" porque o servidor caiu ou foi atualizado no meio
    r.varreduras.filter(situacao=VarreduraConteudo.RODANDO).exclude(pk=v.pk).update(
        situacao=VarreduraConteudo.ERRO, fim=timezone.now(), progresso='',
        detalhe='Interrompida no meio (o servidor reiniciou). O que já tinha sido lido ficou guardado.')
    campos = {}
    try:
        remarcar_restritos(r)
        if r.fonte == VIVO:
            completa = _ler_vivo(r, v, _http(r.fonte), hoje, forcar=v.origem != VarreduraConteudo.AGENDA,
                                 tudo=v.origem == VarreduraConteudo.COMPLETA)
        else:
            completa = _ler_trade(r, v, _http(r.fonte), hoje)
        _vencer(r, v, hoje)
        v.situacao = VarreduraConteudo.OK if completa and not v.erros else VarreduraConteudo.PARCIAL
        campos.update(situacao=RoboConteudo.OK, situacao_detalhe='', ultimo_erro='')
        if completa:
            campos.update(ultima_coleta_completa_em=timezone.now(), contagem=_contagem(r))
        if v.novos or v.alterados or v.encerrados:
            campos['ultima_publicacao_em'] = timezone.now()
        if r.fonte == VIVO:
            achou, nada = verificar_fichas(r, v)
            if achou or nada:
                v.detalhe = (v.detalhe + f' Fichas em revisão conferidas: {achou} achada(s) no Conteúdos Vivo, '
                                         f'{nada} sem publicação.').strip()
    except (cv.AcessoRecusado, cv.PedeVerificacao) as exc:
        motivo = ('O portal pediu verificação (código): ' if isinstance(exc, cv.PedeVerificacao)
                  else 'O portal recusou o acesso: ') + str(exc)[:300] + _canal_usado(r)
        v.situacao, v.detalhe = VarreduraConteudo.PAUSADA, motivo
        campos.update(situacao=RoboConteudo.PAUSADO, situacao_detalhe=motivo + ' O robô parou e não tenta de novo '
                                                                            'sozinho: confira o acesso e salve.')
        _avisar_pausa(r, motivo)
    except cv.FalhaTecnica as exc:
        v.situacao, v.detalhe = VarreduraConteudo.ERRO, str(exc)[:1000]
        campos.update(situacao=RoboConteudo.ERRO, ultimo_erro=str(exc)[:1000],
                      situacao_detalhe='Erro técnico ao falar com o portal. Tenta de novo no próximo horário.')
    except Exception as exc:  # noqa: BLE001 — erro nosso vira erro técnico, a página segue
        logger.exception('Robô de conteúdos: leitura %s quebrou', v.pk)
        v.situacao, v.detalhe = VarreduraConteudo.ERRO, f'{type(exc).__name__}: {exc}'[:1000]
        campos.update(situacao=RoboConteudo.ERRO, ultimo_erro=v.detalhe,
                      situacao_detalhe='Erro técnico na leitura. Tenta de novo no próximo horário.')
    finally:
        v.fim = timezone.now()
        v.progresso = ''
        v.save()
        RoboConteudo.objects.filter(pk=r.pk).update(rodando_desde=None, **campos)


def _canal_usado(r):
    """O login vale por canal: a recusa diz em qual foi (trocar o canal é a causa mais comum)."""
    if r.fonte != VIVO:
        return ''
    return f' (canal {dict(CANAIS).get(r.canal, r.canal)}, {r.uf}: o login só entra no canal em que foi cadastrado)'


def _avisar_pausa(r, motivo):
    try:
        from core.models import Notification
        if r.atualizado_por_id:
            Notification.objects.create(user_id=r.atualizado_por_id, notification_type='SYSTEM',
                                        title=f'Robô do {r.get_fonte_display()} pausado', message=motivo[:900],
                                        related_url=reverse('assistente:conhecimento_config'))
    except Exception as exc:  # noqa: BLE001
        logger.warning('Robô de conteúdos: aviso de pausa não saiu: %s', exc)


def testar_acesso(r):
    """(ok, detalhe). Só entra (ou só lê a lista, no Trade Marketing); não lê o conteúdo."""
    http = _http(r.fonte)
    campos = {}
    try:
        if r.fonte == VIVO:
            cv.Leitor(r.url, r.canal, r.uf, r.login, senha(r), http=http, tentativas=1).entrar()
            detalhe = 'Acesso aceito pelo Conteúdos Vivo.'
        else:
            dados = tmk.ler(r.url, http=http)
            detalhe = f'Trade Marketing respondeu: {len(dados["materiais"])} materiais publicados.'
        certo = True
        campos.update(situacao=RoboConteudo.OK, situacao_detalhe='')
    except (cv.AcessoRecusado, cv.PedeVerificacao) as exc:
        certo = False
        detalhe = ('O portal pediu verificação (código): ' if isinstance(exc, cv.PedeVerificacao)
                   else 'O portal recusou o acesso: ') + str(exc)[:300] + _canal_usado(r)
        campos.update(situacao=RoboConteudo.PAUSADO, situacao_detalhe=detalhe)
    except cv.FalhaTecnica as exc:
        certo = False
        detalhe = f'Erro técnico (não é o acesso): {str(exc)[:300]}'
        campos.update(situacao=RoboConteudo.ERRO, situacao_detalhe=detalhe)
    RoboConteudo.objects.filter(pk=r.pk).update(ultimo_teste_em=timezone.now(), ultimo_teste_ok=certo,
                                                ultimo_teste_detalhe=detalhe[:300], **campos)
    return certo, detalhe


# ---------------------------------------------------------------------------
# Conteúdos Vivo
# ---------------------------------------------------------------------------
def _assinatura_da_lista(x):
    campos = {k: x.get(k) for k in ('titulo', 'resumo', 'vigente', 'vigencia', 'data_publicacao')}
    return hashlib.sha256(json.dumps(campos, sort_keys=True, default=str).encode()).hexdigest()[:24]


def _ler_vivo(r, v, http, hoje, forcar=False, tudo=False):
    """True se a leitura foi completa (lista inteira e todas as matérias pendentes lidas).

    ``tudo``: "Buscar todo o Conteúdos Vivo" — sem limite por leitura, fotos e anexos baixados de novo e as matérias que
    só aparecem em links de outras."""
    leitor = cv.Leitor(r.url, r.canal, r.uf, r.login, senha(r), http=http, espera=lambda s: ESPERA(s))
    leitor.entrar()
    _progresso(v, 'Entrou no portal; lendo as categorias')
    categorias = leitor.categorias()
    _progresso(v, 'Lendo os banners do portal')
    _ler_banners(leitor, r, v, de_novo=tudo)
    nomes = dict(categorias)
    etapas = 3 if tudo else 2
    listados, falhas, ultimo_erro = {}, 0, None
    consultas = [(None, '')] + categorias
    for n, (slug, nome) in enumerate(consultas, 1):
        _progresso(v, f'Etapa 1 de {etapas} · lista {n} de {len(consultas)}: {nome or "todas"}')
        try:
            lista = leitor.listar(slug)
        except cv.FalhaTecnica as exc:
            falhas, ultimo_erro = falhas + 1, exc
            continue
        for x in lista:
            cat = x.get('categoria') or {}
            cslug = (cat.get('slug') or slug or 'geral').strip()
            cnome = (cat.get('descricao') or cat.get('categoria') or nomes.get(cslug) or nome or cslug).strip()
            listados.setdefault(x['slug'], {'lista': x, 'cat': cslug, 'nome': cnome})
    if falhas == len(consultas):
        raise cv.FalhaTecnica(f'Nenhuma lista do portal veio: {ultimo_erro}')
    existentes = {i.chave: i for i in r.itens.all()}
    presentes_antes = sum(1 for i in existentes.values() if i.faltas < FALTAS_PARA_ENCERRAR)
    lista_completa = falhas == 0 and bool(listados) and len(listados) >= presentes_antes * 0.5
    if falhas:
        v.detalhe += f' {falhas} lista(s) não vieram; a leitura continua na próxima.'
    elif listados and not lista_completa:
        v.detalhe += ' A lista veio com menos da metade do que havia: nada foi dado como removido.'
    elif not listados:
        v.detalhe += ' O portal devolveu a lista vazia: nada foi dado como removido.'
    obrigatorias = set()
    for rota in ROTAS_OBRIGATORIAS:
        cslug, _p, slug = rota.partition('/post/')
        obrigatorias.add(slug)
        listados.setdefault(slug, {'lista': {'slug': slug}, 'cat': cslug, 'nome': nomes.get(cslug, cslug),
                                   'so_rota': True})
    for item in existentes.values():         # achada antes num link (não está na lista): continua sendo lida pela rota
        if (item.extra or {}).get('por_link') and item.faltas < FALTAS_PARA_ENCERRAR:
            cslug, _p, slug = item.chave.partition('/post/')
            listados.setdefault(slug, {'lista': {'slug': slug}, 'cat': cslug, 'nome': item.categoria or cslug,
                                       'so_rota': True, 'por_link': True})

    baseline = not existentes
    corte = timezone.now() - (timedelta(0) if forcar else RELER_DEPOIS)
    fila, vistos = [], []
    for slug, d in listados.items():
        chave = f'{d["cat"]}/post/{slug}'[:255]
        item = existentes.get(chave)
        d['chave'], d['assinatura_lista'] = chave, _assinatura_da_lista(d['lista'])
        prioridade = _prioridade_de_leitura(item, d['assinatura_lista'], corte)
        if prioridade is None:
            vistos.append(chave)
        else:
            fila.append(prioridade + (slug,))
    fila.sort()
    a_ler, sobra = (fila, []) if tudo else (fila[:cv.MAX_DETALHES], fila[cv.MAX_DETALHES:])
    sumidas, orcamento = set(), Orcamento(tudo=tudo)

    def ler(slug, d):
        """Lê e grava uma matéria. False se ela não veio."""
        try:
            m = leitor.materia(slug)
        except cv.FalhaTecnica as exc:
            v.erros += 1
            v.detalhe = (v.detalhe + f' {slug}: {str(exc)[:120]}')[-1500:]
            return False
        if m and d.get('por_link') and m.get('slug') != slug:
            m = None              # a API devolveu outra matéria no lugar da que o link pede
        if not m:                 # nada veio: não é remoção, a não ser da rota que nem está na lista
            if d.get('so_rota'):
                sumidas.add(d['chave'])
            return False
        anterior = existentes.get(d['chave'])
        dados = _dados_vivo(leitor, r, m, d, slug, anterior=dict(anterior.extra or {}) if anterior else {},
                            orcamento=orcamento)
        # achada num link agora: só é novidade se foi publicada há pouco (como na primeira leitura)
        estado = registrar(r, v, dados, baseline or bool(d.get('por_link') and anterior is None), hoje)
        v.lidos += 1
        v.novos += estado == 'novo'
        v.alterados += estado == 'alterado'
        v.por_secao[dados['secao']] = v.por_secao.get(dados['secao'], 0) + 1
        _ler_manuais(leitor, r, v, d['chave'])
        return True

    for n, (_p, _t, slug) in enumerate(a_ler, 1):
        d = listados[slug]
        _progresso(v, f'Etapa 2 de {etapas} · matéria {n} de {len(a_ler)}: {d["lista"].get("titulo") or slug}')
        ler(slug, d)
    if tudo:
        _ler_dos_links(r, v, listados, nomes, ler)
    if vistos:
        ItemConteudo.objects.filter(robo=r, chave__in=vistos).update(visto_em=timezone.now(), faltas=0)
    _puxar_imagens_vivo(leitor, r, v, listados, de_novo=tudo)
    if sobra:
        v.detalhe += f' {len(sobra)} matéria(s) ficaram para a próxima leitura.'
    if orcamento.faltou:
        v.detalhe += ' Algumas imagens das matérias ficaram para a próxima leitura.'
    if lista_completa:
        presentes = {d['chave'] for d in listados.values()} - sumidas
        _marcar_ausentes(r, v, presentes, baseline)
    return lista_completa and not sobra


def _ler_manuais(leitor, r, v, chave):
    """Os anexos de uma POP ou página de manuais, cada um no seu documento (assistente/manuais.py)."""
    item = r.itens.select_related('robo').get(chave=chave)
    if not manuais.e_de_manuais(item):
        return
    feito = manuais.ler(item, baixar=lambda url, destino: leitor.baixar(url, destino, manuais.MAX_MANUAL),
                        avisar=lambda texto: _progresso(v, texto))
    v.por_secao[v.ANEXOS] = v.por_secao.get(v.ANEXOS, 0) + manuais.do_item(item).count()
    if feito['lidos']:
        v.detalhe += f' {item.titulo[:80]}: {feito["lidos"]} anexo(s) lido(s) por inteiro.'
    if feito['faltaram']:
        v.detalhe += f' {item.titulo[:80]}, anexo que não deu para ler: {", ".join(feito["faltaram"])[:400]}.'
    _publicar(item)


def rota_do_link(link):
    """(categoria, slug) da matéria do portal a que o link leva; ('', '') se não leva a uma. O portal usa
    ``#/pop/post/x``, ``#/categoria/pop/post/x`` e, nos banners, ``#/se-liga/x``."""
    m = re.search(r'#/(?:categoria/)?([\w-]+)/(?:post/)?([\w-]+)/?(?:[?&].*)?$', link or '')
    return m.groups() if m and m.group(1) != 'categoria' else ('', '')


def _ler_dos_links(r, v, listados, nomes, ler):
    """As matérias que o portal não lista, mas que outra matéria ou um banner aponta (e as que essas apontam)."""
    tentados, achadas = {}, 0
    for _volta in range(3):
        rotas = {}
        for html in r.itens.filter(faltas__lt=FALTAS_PARA_ENCERRAR).values_list('html', flat=True):
            for rota in re.findall(r'data-materia="([\w-]+/post/[\w-]+)"', html or ''):
                cat, _p, slug = rota.partition('/post/')
                rotas.setdefault(slug, cat)
            for slug in re.findall(r'#/se-liga/([\w-]+)"', html or ''):
                rotas.setdefault(slug, 'se-liga')
        for link in BannerConteudo.objects.filter(robo=r, ativo=True).values_list('link', flat=True):
            cat, slug = rota_do_link(link)
            if slug:
                rotas.setdefault(slug, cat)
        novas = [(slug, cat) for slug, cat in sorted(rotas.items()) if slug not in listados and slug not in tentados]
        novas = novas[:MAX_DOS_LINKS - len(tentados)]
        if not novas:
            break
        for n, (slug, cat) in enumerate(novas, 1):
            tentados[slug] = f'{cat}/{slug}'
            _progresso(v, f'Etapa 3 de 3 · matéria citada em link {n} de {len(novas)}: {slug}')
            d = {'lista': {'slug': slug}, 'cat': cat, 'nome': nomes.get(cat, cat), 'so_rota': True, 'por_link': True,
                 'chave': f'{cat}/post/{slug}'[:255], 'assinatura_lista': _assinatura_da_lista({'slug': slug})}
            if ler(slug, d):
                listados[slug] = d
                achadas += 1
    if achadas:
        v.detalhe += f' {achadas} matéria(s) fora da lista do portal, achada(s) pelos links.'
    faltou = sorted(rota for slug, rota in tentados.items() if slug not in listados and not nome_novo(slug, listados))
    if faltou:
        v.detalhe += (f' {len(faltou)} matéria(s) citada(s) em links que o portal não entrega neste canal: '
                      f'{", ".join(faltou)}.')


_APELIDO = re.compile(r'^(it|pop)-(vivo-)?')


def nome_novo(slug, slugs):
    """O nome de hoje da POP que o link chama pelo antigo (it-b2b é pop-b2b; pop-lite, pop-vivo-lite), ou ''."""
    if not _APELIDO.match(slug):
        return ''
    assunto = _APELIDO.sub('', slug)
    return next((s for s in slugs if s.startswith('pop-') and _APELIDO.sub('', s) == assunto), '')


_URL_NO_TEXTO = re.compile(r'https?://[^\s<>"\')]+')


def _sem_segredo(texto):
    return _URL_NO_TEXTO.sub(lambda m: cv.sem_token(m.group(0)), texto or '')


class Orcamento:
    """O que ainda pode ser baixado nesta leitura (imagens do texto das matérias)."""

    def __init__(self, imagens=None, tudo=False):
        self.imagens = MAX_MIDIAS_LEITURA if imagens is None else imagens
        self.tudo = tudo             # baixa de novo o que já tinha, sem limite
        self.baixadas = {}           # origem -> sha, para a mesma foto não ser baixada em cada matéria que a usa
        self.faltou = False


def _prioridade_de_leitura(item, assinatura_lista, corte):
    """(prioridade, quando) para ler a matéria inteira nesta leitura, ou None (não precisa)."""
    if item is None:
        return (0, 0)
    extra = item.extra or {}
    if item.faltas >= FALTAS_PARA_ENCERRAR or extra.get('lista') != assinatura_lista:
        return (1, 0)
    if item.lido_em is None or item.lido_em <= corte:
        return (2, item.lido_em.timestamp() if item.lido_em else 0)
    if not item.so_metadados and extra.get('espelho') != esp.VERSAO:
        return (2, 0)                 # falta o espelho (texto, imagens, anexos): relê antes dos outros
    return None


def _data_iso(valor):
    data = cv.data_de(valor)
    return data.isoformat() if data else ''


def _verdade(valor):
    return str(valor).strip().lower() in ('1', 'true', 's', 'sim', 'y')


def _metadados_vivo(m):
    """O que a página da matéria mostra além do texto (vem só na consulta completa)."""
    hora = re.match(r'\s*(\d{1,2}):(\d{2})', str(m.get('hora_publicacao') or ''))
    tags = []
    for x in m.get('tags') or []:
        nome = (x.get('descricao') or x.get('tag') or '').strip() if isinstance(x, dict) else ''
        if nome and nome not in tags:
            tags.append(nome[:60])
    autor = m.get('user') or m.get('publicadoPor') or {}
    return {'autor': ((autor.get('nome') or autor.get('us_nome') or '') if isinstance(autor, dict) else '').strip()[:120],
            'tags': tags[:20], 'hora': f'{int(hora.group(1)):02d}:{hora.group(2)}' if hora else '',
            'expira_em': _data_iso(m.get('dataExpiracao') or m.get('data_expiracao')),
            'informe_comercial': _verdade(m.get('informe') or m.get('informe_comercial')),
            'leitura_obrigatoria': _verdade(m.get('leitura_obrigatoria')),
            'prazo_leitura': _data_iso(m.get('prazo_leitura'))}


def _dados_vivo(leitor, r, m, d, slug, anterior=None, orcamento=None):
    anterior, orcamento = anterior or {}, orcamento or Orcamento()
    titulo = (m.get('titulo') or d['lista'].get('titulo') or slug).strip()
    texto, links = cv.texto_do_html(m.get('conteudo') or '')
    texto = _sem_segredo(texto)
    resumo = _sem_segredo(cv.texto_do_html(m.get('resumo') or '')[0])
    so_metadados = cv.pede_sem_download(texto)
    anexos, textos, arquivos = [], [], []
    guardados = {a.get('origem'): a for a in anterior.get('arquivos') or [] if isinstance(a, dict)}
    for _tag, alvo in links:
        if not cv.e_anexo(alvo):
            continue
        limpo = cv.sem_token(alvo)
        if limpo in anexos:
            continue
        anexos.append(limpo)
        if so_metadados:
            continue
        ler_texto, ja = len(textos) < 5, guardados.get(limpo)
        # o que a busca completa guardou além do limite continua guardado nas leituras seguintes
        cabe = bool(ja) or len(arquivos) < (MAX_ANEXOS_ITEM_TUDO if orcamento.tudo else MAX_ANEXOS_ITEM)
        dados = leitor.anexo(alvo) if (ler_texto or (cabe and (not ja or orcamento.tudo))) else None
        if ler_texto:
            lido = cv.texto_do_pdf(dados)
            if lido:
                textos.append((limpo.rsplit('/', 1)[-1].split('?')[0], _sem_segredo(lido)))
        if cabe:
            guardado = esp.guardar_arquivo(dados, esp.nome_do_endereco(limpo)) if dados else ja
            if guardado:
                arquivos.append(dict(guardado, origem=limpo))
    secao = cv.secao_de(d['nome'], d['cat'], titulo)
    vigencia = str(m.get('vigencia') or '').strip()
    inicio, fim = cv.vigencia_de(vigencia)
    publicado = cv.data_de(m.get('data_publicacao'))
    link = cv.rota_da_materia(r.url, d['cat'], slug)
    cabeca = [titulo, f'Conteúdos Vivo · {secao}' + (f' · {d["nome"]}' if d['nome'] and d['nome'] != secao else '')]
    if vigencia:
        cabeca.append(f'Vigência: {vigencia}')
    if publicado:
        cabeca.append(f'Publicado em {publicado:%d/%m/%Y}')
    cabeca.append(f'No portal: {link}')
    if so_metadados:
        corpo = (resumo + '\n' if resumo and resumo != titulo else '') + \
            '(A publicação pede para não baixar o material: aqui ficam só o título, o resumo e o link.)'
    else:
        corpo = '\n\n'.join([texto] + [f'### Anexo {nome}\n{t}' for nome, t in textos]).strip()
    extra = {'anexos': anexos, 'lista': d['assinatura_lista'], **_metadados_vivo(m)}
    if d.get('por_link'):
        extra['por_link'] = True
    html = ''
    if not so_metadados:
        html, espelho = _espelho_vivo(leitor, r, m, anterior, orcamento, arquivos)
        extra.update(espelho)
    return {'chave': d['chave'], 'titulo': titulo[:300], 'secao': secao, 'categoria': d['nome'][:200], 'link': link,
            'resumo': (resumo or texto)[:600], 'conteudo': '\n'.join(cabeca) + '\n\n' + corpo, 'html': html,
            'extra': extra,
            'vigente': cv.vigente_de(m.get('vigente')), 'vigencia_texto': vigencia[:160], 'vigencia_inicio': inicio,
            'vigencia_fim': fim, 'publicado_em': publicado, 'substituido': False, 'so_metadados': so_metadados}


def _espelho_vivo(leitor, r, m, anterior, orcamento, arquivos):
    """(html, extra) da matéria: o HTML limpo, as imagens do texto guardadas e os anexos ligados à cópia."""
    antigas, falhas_antigas = dict(anterior.get('midias') or {}), dict(anterior.get('midias_falhas') or {})
    midias, falhas, situacao = {}, {}, {'faltou': False}
    por_origem = {a['origem']: a['sha'] for a in arquivos}

    def imagem(url):
        origem = cv.sem_token(url)
        if origem in midias:
            return midias[origem]
        if origem in orcamento.baixadas:
            midias[origem] = orcamento.baixadas[origem]
            return midias[origem]
        if origem in antigas and not orcamento.tudo:
            midias[origem] = antigas[origem]
            return midias[origem]
        if int(falhas_antigas.get(origem) or 0) >= FALHAS_DE_MIDIA and not orcamento.tudo:
            falhas[origem] = falhas_antigas[origem]
            return None
        if len(midias) >= (MAX_MIDIAS_ITEM_TUDO if orcamento.tudo else MAX_MIDIAS_ITEM):
            return None
        if orcamento.imagens <= 0 and not orcamento.tudo:
            situacao['faltou'] = orcamento.faltou = True
            return None
        orcamento.imagens -= 1
        try:
            caminho = guardar_imagem(leitor.imagem(url), largura=1400)
        except Exception as exc:  # noqa: BLE001 — imagem que não veio não derruba a matéria
            logger.info('Robô de conteúdos: imagem do texto falhou: %s', exc)
            caminho = None
        if caminho:
            midias[origem] = orcamento.baixadas[origem] = caminho.rsplit('/', 1)[-1].split('.')[0]
            return midias[origem]
        if origem in antigas:          # não veio de novo: fica a que já estava guardada
            midias[origem] = antigas[origem]
            return midias[origem]
        falhas[origem] = 1 if orcamento.tudo else int(falhas_antigas.get(origem) or 0) + 1
        if falhas[origem] < FALHAS_DE_MIDIA:
            situacao['faltou'] = True
        return None

    html = esp.limpar_html(m.get('conteudo') or '', cv.base_do_portal(r.url), imagem=imagem,
                           anexo=lambda url: por_origem.get(cv.sem_token(url)), filtro=_sem_segredo)
    return html, {'midias': midias, 'midias_falhas': falhas, 'arquivos': arquivos,
                  'espelho': 0 if situacao['faltou'] or (m.get('conteudo') and not html) else esp.VERSAO}


def _marcar_ausentes(r, v, presentes, baseline):
    for item in r.itens.exclude(chave__in=presentes).filter(faltas__lt=FALTAS_PARA_ENCERRAR):
        item.faltas += 1
        item.save(update_fields=['faltas'])
        if item.faltas >= FALTAS_PARA_ENCERRAR:
            _publicar(item)
            if item.vigente is not False and not item.substituido and not baseline:
                _novidade(item, Novidade.ENCERRADO, v, 'Saiu do Conteúdos Vivo (não aparece mais na lista do portal).')
                v.encerrados += 1


# ---------------------------------------------------------------------------
# Trade Marketing
# ---------------------------------------------------------------------------
def _ler_trade(r, v, http, hoje):
    """Todos os materiais (todos os canais) e o mural; o arquivo de cada um que vale é guardado aos poucos."""
    _progresso(v, 'Lendo os materiais do Trade Marketing')
    dados = tmk.ler(r.url, http=http)
    materiais = list(dados['materiais'])
    if not materiais and r.itens.exists():
        v.detalhe += ' O Trade Marketing devolveu a lista vazia: nada foi dado como removido.'
        return False
    atuais = tmk.materiais_atuais(materiais)
    existentes = {i.chave: i for i in r.itens.all()}
    baseline = not existentes
    baixados, faltaram = 0, 0
    for m in materiais:
        chave = f'material/{tmk._id(m)}'
        item = existentes.get(chave)
        endereco = m.get('fileurl') or m.get('fileUrl') or ''
        origem = cv.sem_token(endereco)
        assinatura_lista = _assinatura_da_lista({'titulo': m.get('title'), 'resumo': m.get('category'),
                                                 'vigente': m.get('channel'), 'vigencia': m.get('territorio'),
                                                 'data_publicacao': [m.get('date'), origem]})
        antes = dict(item.extra or {}) if item is not None else {}
        mesma_lista = item is not None and antes.get('lista') == assinatura_lista
        texto_antigo = (item.conteudo.split(tmk.MARCA_PDF + '\n', 1)[1]
                        if item is not None and tmk.MARCA_PDF in item.conteudo else '')
        arquivo = antes.get('arquivo') if (antes.get('arquivo') or {}).get('origem') == origem else None
        tentativas = antes.get('arquivo_tentativas') if (antes.get('arquivo_tentativas') or {}).get('origem') == origem \
            else {'origem': origem, 'n': 0}
        espelho = {k: antes[k] for k in ('zip', 'galeria') if arquivo and k in antes}
        texto, conteudo_arquivo = (texto_antigo if mesma_lista else ''), None
        atual = atuais.get(tmk._id(m), True)
        precisa = endereco and not arquivo and tentativas['n'] < 3 and tmk.pode_estar_valendo(m, hoje, atual)
        if precisa and baixados < MAX_ARQUIVOS_TRADE:
            baixados += 1
            _sinal_de_vida(v)
            conteudo_arquivo = tmk.baixar_arquivo(http, endereco)
            nome = tmk.nome_do_arquivo(m)
            arquivo = esp.guardar_arquivo(conteudo_arquivo, nome) if conteudo_arquivo else None
            if arquivo:
                arquivo['origem'] = origem
                texto = _sem_segredo(esp.texto_do_arquivo(nome, conteudo_arquivo))
                espelho = _espelho_do_zip(conteudo_arquivo) if arquivo['tipo'] == 'zip' else {}
            else:
                tentativas = {'origem': origem, 'n': tentativas['n'] + 1}
        elif precisa:
            faltaram += 1
        d = tmk.dados_do_material(m, atual, texto, hoje)
        d['extra'].update({'lista': assinatura_lista, 'arquivo': arquivo, 'arquivo_tentativas': tentativas,
                           'zip': espelho.get('zip'), 'galeria': espelho.get('galeria')})
        # a 1ª vez que o arquivo é lido o texto cresce, mas o material é o mesmo: não vira "Atualizado"
        d['sem_aviso'] = bool(item is not None and mesma_lista and conteudo_arquivo and not antes.get('arquivo'))
        estado = registrar(r, v, d, baseline, hoje)
        v.lidos += 1
        v.novos += estado == 'novo'
        v.alterados += estado == 'alterado'
        if conteudo_arquivo and arquivo and arquivo['tipo'] in ('imagem', 'pdf'):
            _capa_do_material(r, chave, origem, arquivo['tipo'], conteudo_arquivo)
    if faltaram:
        v.detalhe += f' {faltaram} arquivo(s) do Trade ficaram para a próxima leitura.'
    if dados.get('mural'):
        estado = registrar(r, v, tmk.dados_do_mural(dados['mural']), baseline, hoje)
        v.novos += estado == 'novo'
        v.alterados += estado == 'alterado'
    vistos = {f'material/{tmk._id(m)}' for m in materiais} | ({'mural'} if dados.get('mural') else set())
    _marcar_ausentes(r, v, vistos, baseline)
    return True


def _espelho_do_zip(dados):
    """A lista do que tem no ZIP e as imagens de dentro (guardadas como as do texto)."""
    galeria = []
    for img in esp.imagens_do_zip(dados):
        caminho = guardar_imagem(img, largura=1400)
        sha = caminho.rsplit('/', 1)[-1].split('.')[0] if caminho else ''
        if sha and sha not in galeria:
            galeria.append(sha)
    return {'zip': esp.nomes_do_zip(dados), 'galeria': galeria}


def _capa_do_material(r, chave, origem, tipo, dados):
    """A capa sai do arquivo que acabou de ser baixado (sem baixar de novo)."""
    item = ItemConteudo.objects.filter(robo=r, chave=chave).only('id', 'extra').first()
    if item is None or not _precisa_de_capa(item.extra or {}, origem):
        return
    try:
        _gravar_capa(item, item.extra or {}, origem,
                     guardar_imagem(primeira_pagina_do_pdf(dados) if tipo == 'pdf' else dados))
    except Exception as exc:  # noqa: BLE001
        logger.warning('Robô de conteúdos: capa do material %s falhou: %s', chave, exc)


# ---------------------------------------------------------------------------
# Capas (imagens)
# ---------------------------------------------------------------------------
def guardar_imagem(dados, largura=1000):
    """Reduz para JPEG e guarda no armazenamento; devolve o caminho (ou None se não for imagem de verdade)."""
    if not dados:
        return None
    from PIL import Image, ImageOps
    try:
        img = dados if hasattr(dados, 'convert') else Image.open(io.BytesIO(dados))
        img.load()
        img = ImageOps.exif_transpose(img)
        if img.mode in ('RGBA', 'LA', 'P'):
            img = img.convert('RGBA')
            fundo = Image.new('RGB', img.size, (255, 255, 255))
            fundo.paste(img, mask=img.split()[-1])
            img = fundo
        img = img.convert('RGB')
        if img.width < 40 or img.height < 30:          # pixel de rastreio ou ícone: não é capa
            return None
        img.thumbnail((largura, largura * 2))
        saida = io.BytesIO()
        img.save(saida, 'JPEG', quality=82, optimize=True, progressive=True)
    except Exception as exc:  # noqa: BLE001 — arquivo que não é imagem (ou quebrado)
        logger.info('Robô de conteúdos: a capa não abriu como imagem: %s', exc)
        return None
    from django.core.files.base import ContentFile
    from django.core.files.storage import default_storage
    conteudo = saida.getvalue()
    caminho = f'{PASTA_IMAGENS}{hashlib.sha256(conteudo).hexdigest()[:40]}.jpg'
    try:
        if not default_storage.exists(caminho):
            default_storage.save(caminho, ContentFile(conteudo))
    except Exception as exc:  # noqa: BLE001 — armazenamento fora: a leitura segue sem a capa
        logger.warning('Robô de conteúdos: não consegui guardar a capa: %s', exc)
        return None
    return caminho


def primeira_pagina_do_pdf(dados):
    """A primeira página do PDF como imagem (para a capa do material), ou None."""
    if not dados or not dados[:5] == b'%PDF-':
        return None
    try:
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(dados)
        try:
            pagina = pdf[0]
            try:
                escala = min(2.0, 1000 / max(1.0, pagina.get_width()))
                return pagina.render(scale=escala).to_pil()
            finally:
                pagina.close()
        finally:
            pdf.close()
    except Exception as exc:  # noqa: BLE001
        logger.info('Robô de conteúdos: a primeira página do PDF não abriu: %s', exc)
        return None


def _precisa_de_capa(extra, origem):
    if extra.get('imagem') and extra.get('imagem_origem') == origem:
        return False
    return not (extra.get('imagem_falhou') == origem and int(extra.get('imagem_falhas') or 0) >= 3)


def _gravar_capa(item, extra, origem, caminho):
    """Sucesso troca a capa; falha só conta (a capa antiga fica até a nova vir)."""
    extra = dict(extra)
    if caminho:
        extra.update(imagem=caminho, imagem_origem=origem)
        extra.pop('imagem_falhou', None)
        extra.pop('imagem_falhas', None)
    else:
        falhas = int(extra.get('imagem_falhas') or 0) + 1 if extra.get('imagem_falhou') == origem else 1
        extra.update(imagem_falhou=origem, imagem_falhas=falhas)
    # A matéria foi lida antes de baixar a imagem: o olhinho mexido nesse meio tempo não pode se perder.
    atual = ItemConteudo.objects.filter(pk=item.pk).values_list('extra', flat=True).first() or {}
    extra = {k: x for k, x in extra.items() if k not in CHAVES_OLHO} | {k: atual[k] for k in CHAVES_OLHO if k in atual}
    ItemConteudo.objects.filter(pk=item.pk).update(extra=extra)
    return bool(caminho)


def _puxar_imagens_vivo(leitor, r, v, listados, de_novo=False):
    """A capa de cada matéria listada (a da lista do portal). Nunca derruba a leitura. ``de_novo``: todas, sem limite."""
    itens = {i.chave: i for i in r.itens.only('id', 'chave', 'extra')}
    tentadas = novas = 0
    for d in listados.values():
        url = cv.endereco_da_imagem(d.get('lista') or {}, r.url)
        item = itens.get(d.get('chave'))
        if not url or item is None:
            continue
        origem, extra = cv.sem_token(url), dict(item.extra or {})
        if not de_novo and not _precisa_de_capa(extra, origem):
            continue
        if tentadas >= MAX_IMAGENS and not de_novo:
            v.detalhe += ' Algumas imagens ficaram para a próxima leitura.'
            break
        tentadas += 1
        if tentadas % 20 == 1:
            _progresso(v, f'Capas das matérias: {tentadas} de {len(listados)}')
        try:
            caminho, tinha = guardar_imagem(leitor.imagem(url)), extra.get('imagem')
            if not caminho and tinha and extra.get('imagem_origem') == origem:
                continue                     # não veio de novo: fica a que já estava guardada
            novas += _gravar_capa(item, extra, origem, caminho) and caminho != tinha
        except Exception as exc:  # noqa: BLE001
            logger.warning('Robô de conteúdos: capa de %s falhou: %s', item.chave, exc)
    if novas:
        v.detalhe += f' {novas} imagem(ns) de capa nova(s).'
    return novas


def _texto_do_banner(valor):
    texto = re.sub(r'<[^>]*>', ' ', valor) if isinstance(valor, str) else ''
    return re.sub(r'\s+', ' ', texto).strip()[:300]


def _link_do_banner(valor, url_portal):
    """Para onde o banner leva, como o portal faz: rota "#/..." é do portal, endereço sem "https://" ganha."""
    valor = valor.strip() if isinstance(valor, str) else ''
    if not valor or valor == '/':
        return ''
    if valor.startswith('#'):
        valor = cv.base_do_portal(url_portal) + valor
    elif valor.startswith('/'):
        valor = cv.base_do_portal(url_portal).split('/_sys/')[0] + valor
    elif not re.match(r'^[a-z][a-z0-9+.-]*:', valor, re.IGNORECASE):
        valor = 'https://' + valor
    return cv.sem_token(esp.endereco_absoluto(valor))[:500]


def _mesma_aba(valor):
    try:
        return float(str(valor).strip()) != 0
    except (TypeError, ValueError):
        return False


def _gravar_banners(leitor, r, tipo, lista, agora, de_novo=False):
    """Grava os banners de um tipo que vieram agora; o que não veio sai do ar. Devolve (quantos, imagens baixadas)."""
    atuais = {b.chave: b for b in BannerConteudo.objects.filter(robo=r, tipo=tipo)}
    vistos, baixadas = [], 0
    for ordem, x in enumerate(lista[:50]):
        bruto = x.get('imagem') if isinstance(x.get('imagem'), str) else ''
        url = cv.endereco_da_imagem(bruto, r.url)
        origem = cv.sem_token(url)[:500]
        chave = str(x.get('id') or '').strip()[:120] or (hashlib.sha256(origem.encode()).hexdigest()[:40] if origem
                                                         else '')
        if not chave or chave in vistos:
            continue
        vistos.append(chave)
        b = atuais.get(chave) or BannerConteudo(robo=r, tipo=tipo, chave=chave, primeira_vez_em=agora)
        if origem != b.origem:
            b.falhas = 0
        b.origem = origem
        b.titulo, b.link = _texto_do_banner(x.get('midia')), _link_do_banner(x.get('link'), r.url)
        b.mesma_aba, b.ordem, b.ativo, b.visto_em = _mesma_aba(x.get('tab')), ordem, True, agora
        if not origem:
            b.imagem = b.imagem_de = ''
        elif de_novo or ((not b.imagem or b.imagem_de != origem) and b.falhas < FALHAS_DE_MIDIA):
            caminho = guardar_imagem(leitor.imagem(url), largura=LARGURA_BANNER)
            if caminho:                              # a imagem antiga só sai quando a nova chega
                baixadas += caminho != b.imagem
                b.imagem, b.imagem_de, b.falhas = caminho, origem, 0
            elif not (b.imagem and b.imagem_de == origem):
                b.falhas += 1
        b.save()
    BannerConteudo.objects.filter(robo=r, tipo=tipo, ativo=True).exclude(chave__in=vistos).update(ativo=False)
    return len(vistos), baixadas


def _ler_banners(leitor, r, v, de_novo=False):
    """Os banners do portal (carrossel, informativo, Vivo em Pauta). Nunca derruba a leitura: o que falha fica como
    estava (nem sai do ar)."""
    agora, vieram, novas, falharam = timezone.now(), 0, 0, []
    for tipo, quantos in TIPOS_BANNER:
        try:
            n, baixadas = _gravar_banners(leitor, r, tipo, leitor.banners(tipo, quantos), agora,
                                          de_novo=de_novo)
        except Exception as exc:  # noqa: BLE001 — banner é enfeite: a leitura das matérias segue
            logger.warning('Robô de conteúdos: banners %s não vieram: %s', tipo, str(exc)[:300])
            falharam.append(dict(BannerConteudo.TIPOS).get(tipo, tipo).lower())
            continue
        vieram, novas = vieram + n, novas + baixadas
    if vieram:
        v.detalhe += f' {vieram} banner(s) do portal' + (f', {novas} imagem(ns) nova(s).' if novas else '.')
    if falharam:
        v.detalhe += f' Os banners ({", ".join(falharam)}) não vieram; ficam os da leitura anterior.'
    return vieram


def _puxar_capas_trade(r, v, http, materiais, atuais):
    """A capa de cada material atual: o próprio arquivo quando é imagem, a 1ª página quando é PDF."""
    itens = {i.chave: i for i in r.itens.only('id', 'chave', 'extra')}
    tentadas = novas = 0
    for m in materiais:
        if not atuais.get(tmk._id(m), True):
            continue
        endereco = m.get('fileurl') or m.get('fileUrl') or ''
        item = itens.get(f'material/{tmk._id(m)}')
        if not endereco or item is None:
            continue
        origem, extra = cv.sem_token(endereco), dict(item.extra or {})
        formato = (m.get('format') or endereco.split('?')[0].rsplit('.', 1)[-1]).strip().lower()
        if formato not in FORMATOS_IMAGEM + ('pdf',) or not _precisa_de_capa(extra, origem):
            continue
        if tentadas >= MAX_CAPAS_TRADE:
            break
        tentadas += 1
        try:
            dados = tmk.baixar_arquivo(http, endereco)
            capa = primeira_pagina_do_pdf(dados) if formato == 'pdf' else dados
            novas += _gravar_capa(item, extra, origem, guardar_imagem(capa))
        except Exception as exc:  # noqa: BLE001
            logger.warning('Robô de conteúdos: capa do material %s falhou: %s', item.chave, exc)
    if novas:
        v.detalhe += f' {novas} capa(s) de material nova(s).'
    return novas


# ---------------------------------------------------------------------------
# Registro, acervo e novidades
# ---------------------------------------------------------------------------
CAMPOS = ('titulo', 'secao', 'categoria', 'link', 'resumo', 'conteudo', 'extra', 'vigente', 'vigencia_texto',
          'vigencia_inicio', 'vigencia_fim', 'publicado_em', 'substituido', 'so_metadados')


def _assinatura(d):
    base = {k: d.get(k) for k in ('titulo', 'conteudo', 'vigencia_texto', 'vigente', 'substituido', 'so_metadados')}
    base['anexos'] = sorted((d.get('extra') or {}).get('anexos') or [])
    return hashlib.sha256(json.dumps(base, sort_keys=True, default=str).encode()).hexdigest()


def _vigencia(d, hoje):
    if d.get('vigente') is False or (d.get('vigencia_fim') and d['vigencia_fim'] < hoje):
        return 'encerrado'
    if d.get('vigencia_inicio') and d['vigencia_inicio'] > hoje:
        return 'futuro'
    return 'valendo'


def _e_restrito(d):
    """Só do SUPERADMIN: o que fala de remuneração e o que é para proprietários (título, seção ou endereço: o portal marca
    "... - Proprietários"). "Proprietário" só no texto ou no resumo não conta (ali é o dono do imóvel, do aparelho, da
    empresa), nem nas tags (a matéria que serve a todos os públicos lista todos)."""
    from .conhecimento import fala_de_ic_do_dono, fala_de_proprietarios, termos_restritos
    onde = (d.get('titulo'), d.get('secao'), d.get('categoria'), d.get('chave'))
    if fala_de_proprietarios(*onde) or fala_de_ic_do_dono(*onde):
        return True
    alvo = f'{d.get("titulo", "")} {d.get("resumo", "")} {d.get("categoria", "")}'
    return (d.get('secao') in SECOES_RESTRITAS or bool(termos_restritos(alvo))
            or bool(re.search(r'\bextratos?\b', normalizar(alvo))))


def _restringir_novidades(item):
    """O que já estava no feed acompanha o conteúdo que passou a ser só do SUPERADMIN."""
    if item.restrito:
        Novidade.objects.filter(item=item, restrita=False).update(restrita=True)


def mudar_olho(pk, aberto, user):
    """O olhinho da matéria: aberto, todos veem; fechado, só o SUPERADMIN. Vale contra a regra automática em toda leitura
    seguinte. O documento do acervo, os manuais e o feed vão junto. Devolve a matéria (None se não existe)."""
    from .conhecimento import e_superadmin
    if not e_superadmin(user):
        raise PermissionError('Só o SUPERADMIN mexe no olhinho.')
    with transaction.atomic():
        item = ItemConteudo.objects.select_for_update(of=('self',)).select_related('robo').filter(pk=pk).first()
        if item is None:
            return None
        item.extra = {**(item.extra or {}), 'olho': OLHO_ABERTO if aberto else OLHO_FECHADO,
                      'olho_por': (user.get_full_name() or user.get_username())[:120],
                      'olho_em': timezone.localtime().isoformat(timespec='minutes')}
        item.restrito = not aberto
        item.save(update_fields=['extra', 'restrito'])
        _publicar(item)
        Novidade.objects.filter(item=item).update(restrita=item.restrito)
    return item


def remarcar_restritos(r):
    """Aplica a regra de hoje ao que já estava guardado (só fecha, nunca abre). Devolve os que mudaram."""
    mudaram = []
    for item in r.itens.filter(restrito=False).defer('html', 'conteudo').select_related('robo'):
        if (item.extra or {}).get('olho') == OLHO_ABERTO:         # o SUPERADMIN abriu para todos
            continue
        if _e_restrito({k: getattr(item, k) for k in ('titulo', 'resumo', 'secao', 'categoria', 'chave')}):
            ItemConteudo.objects.filter(pk=item.pk).update(restrito=True)
            item.restrito = True
            _publicar(item)
            _restringir_novidades(item)
            mudaram.append(item)
    return mudaram


def registrar(r, v, dados, baseline, hoje):
    """Grava o que veio da fonte. 'novo' | 'alterado' | 'igual'."""
    agora = timezone.now()
    d = dict(dados)
    estado = _vigencia(d, hoje)
    if estado == 'encerrado':
        d['vigente'] = False
    campos = {k: d.get(k) for k in CAMPOS}
    campos['html'] = d.get('html') or ''
    campos['restrito'] = _e_restrito(d)
    assinatura = _assinatura(d)
    item = ItemConteudo.objects.filter(robo=r, chave=d['chave']).first()
    if item is None:
        item = ItemConteudo.objects.create(robo=r, chave=d['chave'], assinatura=assinatura, primeira_vez_em=agora,
                                           visto_em=agora, lido_em=agora, mudou_em=agora, **campos)
        _publicar(item)
        recente = not baseline or (item.publicado_em and item.publicado_em >= hoje - timedelta(days=DIAS_DE_NOVIDADE))
        if recente and not item.substituido and estado != 'encerrado':
            _novidade(item, Novidade.FUTURO if estado == 'futuro' else Novidade.NOVO, v)
        return 'novo'
    antes = {'encerrado': item.vigente is False or item.faltas >= FALTAS_PARA_ENCERRAR, 'texto': item.conteudo,
             'restrito': item.restrito, 'substituido': item.substituido, 'extra': dict(item.extra or {})}
    mudou = item.assinatura != assinatura
    for k, valor in campos.items():
        setattr(item, k, valor)
    item.extra = {**{k: x for k, x in (antes['extra'] or {}).items() if k in CHAVES_IMAGEM + CHAVES_OLHO}, **(item.extra or {})}
    if item.extra.get('olho'):                    # a escolha do SUPERADMIN vale mais que a regra automática
        item.restrito = item.extra['olho'] == OLHO_FECHADO
    item.visto_em = item.lido_em = agora
    item.faltas = 0
    if mudou:
        item.assinatura, item.revisao, item.mudou_em = assinatura, item.revisao + 1, agora
    item.save()
    if (mudou or antes['encerrado'] != (estado == 'encerrado') or antes['restrito'] != item.restrito
            or antes['substituido'] != item.substituido or not item.fonte_conhecimento_id):
        _publicar(item)
    _restringir_novidades(item)
    if item.substituido or baseline:
        return 'alterado' if mudou else 'igual'
    if estado == 'encerrado' and not antes['encerrado']:
        fim = f' em {item.vigencia_fim:%d/%m/%Y}' if item.vigencia_fim else ''
        _novidade(item, Novidade.ENCERRADO, v, f'A vigência terminou{fim}.')
        v.encerrados += 1
    elif mudou and estado != 'encerrado' and not d.get('sem_aviso'):
        _novidade(item, Novidade.ATUALIZADO, v, diferenca(antes['texto'], item.conteudo))
    return 'alterado' if mudou else 'igual'


def _vencer(r, v, hoje):
    """Quem venceu pela data desde a última leitura (sem a fonte avisar) sai da busca e vira Encerrado."""
    for item in r.itens.filter(vigencia_fim__lt=hoje).exclude(vigente=False):
        item.vigente = False
        item.save(update_fields=['vigente'])
        _publicar(item)
        if not item.substituido:
            _novidade(item, Novidade.ENCERRADO, v, f'A vigência terminou em {item.vigencia_fim:%d/%m/%Y}.')
            v.encerrados += 1


def diferenca(antes, depois, maximo=6):
    """O que entrou e o que saiu, linha a linha (sem o cabeçalho)."""
    a = [x.strip() for x in (antes or '').splitlines() if x.strip()]
    b = [x.strip() for x in (depois or '').splitlines() if x.strip()]
    entrou, saiu = [], []
    for linha in difflib.ndiff(a, b):
        if linha.startswith('+ ') and not linha[2:].startswith('No portal:'):
            entrou.append(linha[2:])
        elif linha.startswith('- ') and not linha[2:].startswith('No portal:'):
            saiu.append(linha[2:])
    partes = []
    if entrou:
        partes.append('Entrou:\n' + '\n'.join(f'• {x[:240]}' for x in entrou[:maximo])
                      + (f'\n• e mais {len(entrou) - maximo} linha(s)' if len(entrou) > maximo else ''))
    if saiu:
        partes.append('Saiu:\n' + '\n'.join(f'• {x[:240]}' for x in saiu[:maximo])
                      + (f'\n• e mais {len(saiu) - maximo} linha(s)' if len(saiu) > maximo else ''))
    return '\n\n'.join(partes) or 'Mudou a formatação ou um anexo; o texto principal é o mesmo.'


def _novidade(item, tipo, v, o_que_mudou=''):
    _obj, criada = Novidade.objects.get_or_create(
        item=item, revisao=item.revisao, tipo=tipo,
        defaults={'titulo': item.titulo[:300], 'secao': item.secao[:120], 'resumo': (item.resumo or '')[:600],
                  'o_que_mudou': o_que_mudou, 'destaque': item.secao in SECOES_DESTAQUE, 'restrita': item.restrito})
    if criada:
        v.novidades += 1


def caminho_no_acervo(item):
    return (PREFIXO[item.robo.fonte] + ('restrito/' if item.restrito else '') + item.chave)[:255]


def _publicar(item):
    """O item no acervo, no mesmo documento (sem guardar versão velha: a revisão fica no item)."""
    caminho = caminho_no_acervo(item)
    ativa = not item.substituido and item.vigente is not False and item.faltas < FALTAS_PARA_ENCERRAR
    manuais.acompanhar(item, ativa)
    texto, marca = manuais.texto_do_pai(item)
    assinatura = f'{(item.assinatura or "")[:31]}·{marca}' if marca else (item.assinatura or '')[:40]
    edicao = (item.vigencia_texto and f'Vigência: {item.vigencia_texto}'
              or (f'Publicado em {item.publicado_em:%d/%m/%Y}' if item.publicado_em else ''))[:80]
    observacao = f'Lido pelo robô · {item.link}'[:1000]
    with transaction.atomic():
        fonte = FonteConhecimento.objects.select_for_update().filter(caminho=caminho).first()
        if fonte is None and item.fonte_conhecimento_id:      # mudou de restrição: o documento vai junto, não fica cópia
            fonte = FonteConhecimento.objects.select_for_update().filter(pk=item.fonte_conhecimento_id).first()
            if fonte is not None:
                fonte.caminho = caminho
        novo_texto = fonte is None or fonte.assinatura != assinatura
        if fonte is None:
            fonte = FonteConhecimento.objects.create(caminho=caminho, titulo=item.titulo[:200],
                                                     tipo=TIPO_DA_FONTE[item.robo.fonte], edicao=edicao,
                                                     assinatura=assinatura, observacao=observacao, ativa=ativa)
        else:
            fonte.titulo, fonte.edicao, fonte.assinatura, fonte.observacao, fonte.ativa = (
                item.titulo[:200], edicao, assinatura, observacao, ativa)
            fonte.save()
            if novo_texto:
                fonte.trechos.all().delete()
        if novo_texto:
            pedacos = _pedacos(texto) if texto else [item.titulo]
            TrechoConhecimento.objects.bulk_create([
                TrechoConhecimento(fonte=fonte, ordem=i, referencia=f'parte {i} de {len(pedacos)}'[:120],
                                   titulo=f'{item.titulo} · parte {i}'[:255], texto=p)
                for i, p in enumerate(pedacos, 1)])
        if item.fonte_conhecimento_id and item.fonte_conhecimento_id != fonte.pk:
            FonteConhecimento.objects.filter(pk=item.fonte_conhecimento_id).update(ativa=False)
        if item.fonte_conhecimento_id != fonte.pk:
            ItemConteudo.objects.filter(pk=item.pk).update(fonte_conhecimento=fonte)
            item.fonte_conhecimento = fonte


def _contagem(r):
    return dict(Counter(r.itens.filter(faltas__lt=FALTAS_PARA_ENCERRAR, substituido=False)
                        .values_list('secao', flat=True)).most_common())


# ---------------------------------------------------------------------------
# Fichas em revisão
# ---------------------------------------------------------------------------
def _termos(texto):
    return {x for x in tokens(texto) if len(x) > 3 and x not in GENERICAS}


def _melhor_paragrafo(texto, termos):
    melhor, pontos = '', -1
    for p in re.split(r'\n\s*\n|\n', texto or ''):
        n = len(termos & set(tokens(p)))
        if n > pontos and p.strip() and not p.startswith('No portal:'):
            melhor, pontos = p.strip(), n
    return melhor[:600]


def verificar_fichas(r, v):
    """(achadas, sem publicação). Só registra: a ficha continua como está."""
    itens = list(r.itens.filter(faltas__lt=FALTAS_PARA_ENCERRAR).exclude(vigente=False))
    fichas = list(FichaConhecimento.objects.filter(status=FichaConhecimento.RASCUNHO))
    if not itens or not fichas:
        return 0, 0
    indice = Indice([(i, i.titulo, i.conteudo, 1.0) for i in itens])
    achou = nada = 0
    for f in fichas:
        termos = _termos(f.titulo) or _termos(f.orientacao)
        melhor, cobertura = None, 0.0
        for _pontos, item in indice.buscar(f'{f.titulo} {f.termos}', 5):
            alvo = set(tokens(f'{item.titulo} {item.conteudo}'))
            c = len(termos & alvo) / len(termos) if termos else 0
            if c > cobertura:
                melhor, cobertura = item, c
        if melhor and cobertura >= 0.6:
            achou += 1
            dados = {'situacao': VerificacaoFicha.ENCONTRADA, 'item': melhor,
                     'trecho': _melhor_paragrafo(melhor.conteudo, termos)}
        else:
            nada += 1
            dados = {'situacao': VerificacaoFicha.NAO_ENCONTRADA, 'item': None, 'trecho': ''}
        VerificacaoFicha.objects.update_or_create(ficha=f, defaults=dados | {'varredura': v,
                                                                            'verificada_em': timezone.now()})
    return achou, nada


# ---------------------------------------------------------------------------
# Novidades para a tela
# ---------------------------------------------------------------------------
def novidades_visiveis(user):
    from .conhecimento import e_superadmin
    qs = Novidade.objects.select_related('item', 'item__robo')
    return qs if e_superadmin(user) else qs.filter(restrita=False)


def nao_lidas(user):
    if not (user and user.is_authenticated):
        return 0
    visto = LeituraNovidades.objects.filter(user=user).values_list('visto_em', flat=True).first()
    corte = visto or timezone.now() - timedelta(days=DIAS_DE_NOVIDADE)
    return novidades_visiveis(user).filter(publicada_em__gt=corte).count()


def marcar_lidas(user):
    LeituraNovidades.objects.update_or_create(user=user, defaults={'visto_em': timezone.now()})


def situacao():
    """O que a tela de configurações mostra ao vivo, por fonte."""
    saida = {}
    for fonte in (VIVO, TRADE):
        r = robo(fonte)
        ultima = r.varreduras.first()
        rodando = bool(r.rodando_desde and r.rodando_desde > timezone.now() - TRAVA_VENCE)
        saida[fonte] = {
            'rodando': rodando, 'situacao': r.situacao, 'situacao_rotulo': r.get_situacao_display(),
            'detalhe': r.situacao_detalhe,
            'ultima': ultima and {'situacao': ultima.situacao, 'rotulo': ultima.get_situacao_display(),
                                  'origem': ultima.get_origem_display(), 'progresso': ultima.progresso,
                                  'inicio': timezone.localtime(ultima.inicio).strftime('%d/%m %H:%M'),
                                  'fim': ultima.fim and timezone.localtime(ultima.fim).strftime('%d/%m %H:%M'),
                                  'leu': o_que_leu(ultima), 'lidos': ultima.lidos, 'novos': ultima.novos, 'alterados': ultima.alterados,
                                  'encerrados': ultima.encerrados, 'novidades': ultima.novidades,
                                  'detalhe': ultima.detalhe[:400]},
        }
    return saida
