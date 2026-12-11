"""E-mail "bichado" no /email (11/12/2026): acentos e HTML que chegavam quebrados.

Pedido: "tem uns email que tao vindo bixado". Cobre os casos comuns de remetente que foge da regra:
cabeçalho com acento sem codificar (UTF-8 ou Latin-1 cru), palavra codificada com charset desconhecido,
corpo que diz ser Latin-1/ASCII mas vem em UTF-8 (o "Ã©"), corpo em Windows-1252 sem charset, HTML que
começa com <?xml ... encoding?> (aparecia como código) e o caminho completo de cabeçalho → lista.
Só funções puras: não abre caixa de e-mail nenhuma.
"""
import os
import sys

import django

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
django.setup()

from email.parser import BytesHeaderParser  # noqa: E402

from webmail import conteudo  # noqa: E402

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok    {nome}')
    else:
        fail += 1
        print(f'  FALHA {nome} {extra!r}')


def cab(bruto):
    return BytesHeaderParser().parsebytes(bruto + b'\r\n\r\n')


print('== CABEÇALHO ==')
t('palavra codificada comum continua', conteudo.cabecalho('=?UTF-8?B?UmV1bmnDo28gZGUgbWV0YXM=?=') == 'Reunião de metas')
t('acento em UTF-8 cru no assunto', conteudo.cabecalho(cab('Subject: Promoção de Natal'.encode()).get('Subject'))
  == 'Promoção de Natal', conteudo.cabecalho(cab('Subject: Promoção de Natal'.encode()).get('Subject')))
t('acento em Latin-1 cru no assunto', conteudo.cabecalho(cab('Subject: Atenção'.encode('latin-1')).get('Subject'))
  == 'Atenção', conteudo.cabecalho(cab('Subject: Atenção'.encode('latin-1')).get('Subject')))
r = conteudo.enderecos(cab('From: João Silva <joao@exemplo.com>'.encode()).get('From'))
t('remetente com acento cru', r == [{'nome': 'João Silva', 'email': 'joao@exemplo.com'}], r)
r = conteudo.cabecalho('=?unknown-8bit?Q?Relat=C3=B3rio?= mensal')
t('charset desconhecido na palavra codificada', r == 'Relatório mensal', r)
r = conteudo.cabecalho('=?utf-8?q?Ol=C3=A1?= =?iso-8859-1?q?voc=EA?=')
t('duas codificações no mesmo assunto', r == 'Olávocê', r)

print('== CORPO ==')
t('UTF-8 com charset certo', conteudo.texto_da_parte('Olá, você'.encode(), 'utf-8') == 'Olá, você')
t('diz Latin-1 mas é UTF-8 (o "Ã©")', conteudo.texto_da_parte('Olá, você'.encode(), 'iso-8859-1') == 'Olá, você',
  conteudo.texto_da_parte('Olá, você'.encode(), 'iso-8859-1'))
t('diz us-ascii mas é UTF-8', conteudo.texto_da_parte('Ação'.encode(), 'us-ascii') == 'Ação')
t('Latin-1 de verdade continua Latin-1', conteudo.texto_da_parte('Ação'.encode('latin-1'), 'iso-8859-1') == 'Ação')
t('Windows-1252 sem charset (aspas curvas)', conteudo.texto_da_parte('“Olá” – ok'.encode('cp1252'), '') == '“Olá” – ok',
  conteudo.texto_da_parte('“Olá” – ok'.encode('cp1252'), ''))
t('charset entre aspas e maiúsculo', conteudo.texto_da_parte('Olá'.encode('latin-1'), '"ISO-8859-1"') == 'Olá')

print('== HTML ==')
fonte = '<?xml version="1.0" encoding="iso-8859-1"?>\n<html><body><p>Olá, <b>time</b></p></body></html>'
miolo, _ = conteudo.limpar_html(fonte)
t('HTML com <?xml encoding?> vira HTML, não código', '<b>time</b>' in miolo and '&lt;' not in miolo, miolo[:120])
t('e o texto dele sai', conteudo.html_para_texto(fonte).startswith('Olá, time'), conteudo.html_para_texto(fonte))
miolo, _ = conteudo.limpar_html('<html><head><meta charset="iso-8859-1"></head><body>Promoção</body></html>')
t('meta charset não estraga o texto já decodificado', 'Promoção' in miolo, miolo)

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
