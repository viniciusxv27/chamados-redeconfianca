"""Ferramentas do assistente para o conhecimento da Rede (Confi.IA): regras, POPs, Book e conferência no Vivo Ligado.

- ``conhecimento_rede``: busca a regra para a pessoa. O recorte é do servidor (assistente/conhecimento.py): consultor
  recebe só fichas aprovadas e vigentes, sem fator; a gestão recebe o acervo interno e o histórico das fichas.
- ``conhecimento_documento``: só a gestão. Lista os documentos do acervo e lê qualquer um inteiro, por parte ou página.
- ``conhecimento_registrar_conferencia``: só a gestão. Registra o confronto de uma ficha com a publicação vigente do
  Vivo Ligado (confirmada, alterada, revogada, exceção, divergente, não encontrada). Muda a ficha, então só PREPARA:
  roda com confirmar_acao numa mensagem seguinte.
"""
import json
from datetime import datetime

from . import conhecimento as con
from .comum import Invalido
from .models import FichaConhecimento as F

RESULTADOS = {
    'confirmada': F.CONFIRMADA, 'alterada': F.ALTERADA, 'revogada': F.REVOGADA, 'excecao': F.EXCECAO,
    'exceção': F.EXCECAO, 'divergente': F.DIVERGENTE, 'nao_encontrada': F.NAO_ENCONTRADA,
    'não encontrada': F.NAO_ENCONTRADA, 'nao encontrada': F.NAO_ENCONTRADA,
}


def _json(dados):
    return json.dumps(dados, ensure_ascii=False, default=str)


def _consultar(user, args):
    return _json(con.consultar(user, args.get('pergunta') or '', ficha_id=args.get('ficha_id')))


def _documento(user, args):
    def numero(chave):
        valor = str(args.get(chave) or '').strip()
        return int(valor) if valor.isdigit() else None
    return _json(con.ler_documento(user, args.get('documento') or '', pagina=numero('pagina'), parte=numero('parte'),
                                   busca=str(args.get('busca') or '')))


def _data(valor):
    valor = str(valor or '').strip()
    if not valor:
        return None
    for fmt in ('%Y-%m-%d', '%d/%m/%Y'):
        try:
            return datetime.strptime(valor, fmt).date()
        except ValueError:
            continue
    raise Invalido('Data da publicação inválida (use AAAA-MM-DD ou DD/MM/AAAA).')


def _previa_conferencia(user, args):
    if not con.e_gestao(user):
        raise Invalido('Registrar conferência no Vivo Ligado é só da gestão.')
    ficha = F.objects.filter(pk=args.get('ficha_id')).first()
    if not ficha:
        raise Invalido('Ficha não encontrada: procure com conhecimento_rede e use o id dela.')
    resultado = RESULTADOS.get(str(args.get('resultado') or '').strip().lower())
    if not resultado:
        raise Invalido('Resultado deve ser confirmada, alterada, revogada, excecao, divergente ou nao_encontrada.')
    publicacao = str(args.get('publicacao') or '').strip()
    observacao = str(args.get('observacao') or '').strip()
    data = _data(args.get('data_publicacao'))
    if not publicacao:
        raise Invalido('Diga qual publicação do Vivo Ligado foi conferida (IC, POP, comunicado, Se Liga e data).')
    if resultado in (F.ALTERADA, F.DIVERGENTE, F.EXCECAO) and not observacao:
        raise Invalido('Explique o que mudou, a divergência ou a exceção.')
    rotulo = dict(F.CONFERENCIAS)[resultado]
    resumo = (f'Registrar no histórico da ficha "{ficha.titulo}" (v{ficha.versao}, {ficha.get_status_display()}): '
              f'{rotulo}.\nPublicação: {publicacao}' + (f' de {data:%d/%m/%Y}' if data else '') + '.'
              + (f'\nObservação: {observacao}' if observacao else '')
              + f'\nEfeito: {con.EFEITO_CONFERENCIA[resultado]}.')
    return resumo, {'ficha_id': ficha.pk, 'resultado': resultado, 'publicacao': publicacao,
                    'data_publicacao': data.isoformat() if data else '', 'link': str(args.get('link') or ''),
                    'observacao': observacao}


def _executar_conferencia(user, d):
    if not con.e_gestao(user):
        return 'Registrar conferência no Vivo Ligado é só da gestão.'
    ficha = F.objects.filter(pk=d['ficha_id']).first()
    if not ficha:
        return 'A ficha não existe mais.'
    try:
        con.registrar_conferencia(ficha, d['resultado'], d['publicacao'], user,
                                  data_publicacao=_data(d.get('data_publicacao')), link=d.get('link', ''),
                                  observacao=d.get('observacao', ''))
    except Invalido as exc:
        return str(exc)
    ficha.refresh_from_db()
    from django.urls import reverse
    return (f'Conferência registrada. A ficha "{ficha.titulo}" está agora: {ficha.get_status_display()} · '
            f'{ficha.get_conferencia_display()}. [Abrir a ficha]({reverse("assistente:conhecimento_ficha", args=[ficha.pk])})')


TOOLS = {
    'conhecimento_rede': {
        'fn': _consultar,
        'description': (
            'Conhecimento da Rede Confiança (Confi.IA): regras e orientações comerciais da Vivo (MD/mesmo documento, '
            'MN/mesmo número, upgrade, downgrade, migração, inversão, Vivo V, realta, fixa/fibra, reemissão, AMEND, '
            'MOTF, SVA, Pós Travel, PPL, Renova, contingência, SiTef/ZCAIXA020...), POPs, ICs e novidades do Conteúdos '
            'Vivo, materiais do Trade Marketing, treinamentos, casos e — só para a gestão — as regras internas de '
            'comissionamento (usadas sem citar a fonte nem a página) e a memória operacional. Use ANTES de responder '
            'qualquer dúvida sobre regra, procedimento ou produto Vivo, e responda com o que vier escrito. O que volta '
            'já respeita o perfil da pessoa: consultor só recebe fichas aprovadas; fator, remuneração da revenda e '
            'extrato só vêm para o SUPERADMIN que pergunta disso. Passe a pergunta com as palavras do assunto (produto, '
            'movimento, datas), sem dados do cliente; pergunta com dois assuntos, faça duas buscas. ficha_id traz uma '
            'ficha com o histórico.'),
        'input_schema': {'type': 'object', 'properties': {
            'pergunta': {'type': 'string', 'description': 'O caso, em palavras (produto, movimento, datas), sem CPF/telefone.'},
            'ficha_id': {'type': 'integer', 'description': 'Opcional: id de uma ficha para ver com histórico.'}},
            'required': ['pergunta']},
    },
    'conhecimento_documento': {
        'fn': _documento,
        'description': (
            'SÓ GESTÃO. Lê um documento do acervo inteiro: POPs, ICs do Conteúdos Vivo, manual operacional, memória, '
            'treinamentos e o projeto Confi.IA (o Book de comissionamento não abre: é usado só pelos trechos de '
            'conhecimento_rede, sem citar). Sem parâmetros, lista os documentos. Use quando os trechos de '
            'conhecimento_rede não bastarem ou quando pedirem um resumo do documento.'),
        'input_schema': {'type': 'object', 'properties': {
            'documento': {'type': 'string', 'description': 'Id ou título (ex.: "POP Realta", "Giro Empresários").'},
            'parte': {'type': 'integer', 'description': 'A partir de qual parte ler (a resposta diz onde continua).'},
            'busca': {'type': 'string', 'description': 'Procurar só dentro desse documento.'}},
            'required': []},
    },
    'conhecimento_registrar_conferencia': {
        'fn': _executar_conferencia,
        'previa': _previa_conferencia,
        'acao': True,
        'description': (
            'SÓ GESTÃO. Registra o confronto de uma ficha (id de conhecimento_rede) com a publicação vigente do Vivo '
            'Ligado: confirmada, alterada (sai da consulta até a versão nova), revogada (sai da consulta), excecao '
            '(entra na ficha), divergente (sai da consulta até decidir) ou nao_encontrada. Fica no histórico, nada é '
            'apagado. Use quando a gestão trouxer a publicação; nunca suponha o resultado.'),
        'input_schema': {'type': 'object', 'properties': {
            'ficha_id': {'type': 'integer'},
            'resultado': {'type': 'string', 'enum': ['confirmada', 'alterada', 'revogada', 'excecao', 'divergente',
                                                     'nao_encontrada']},
            'publicacao': {'type': 'string', 'description': 'IC, POP, comunicado ou Se Liga conferido (título/número).'},
            'data_publicacao': {'type': 'string', 'description': 'AAAA-MM-DD, se souber.'},
            'link': {'type': 'string'},
            'observacao': {'type': 'string', 'description': 'O que mudou, a exceção ou a divergência (obrigatório nesses casos).'}},
            'required': ['ficha_id', 'resultado', 'publicacao']},
    },
}
