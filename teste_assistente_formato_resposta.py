"""Assistente (Confi.IA): resposta de regra no formato do exemplo que ele mandou.

Pedido (com a imagem de exemplo): "Deve ser esse tipo de resposta". No exemplo:

    **Se passar o dependente para o Pré e subir para o Controle imediatamente, não recebe.** Configura MN
    (Mesmo Número), com carência de 60 dias...
    Agora, se for uma **migração direta do Família para o Controle**, precisamos avaliar o enquadramento específico.
    Esse dependente é gratuito ou pago?

    (pessoa: "É gratuito")
    **Dependente gratuito → Pré → Controle no mesmo dia: MN, sem remuneração.** ...

Ou seja: a conclusão em negrito na primeira frase, a regra logo em seguida, o outro caminho num parágrafo curto,
uma pergunta só do dado que muda a resposta e, quando a pessoa responde, a conclusão aplicada sem repetir tudo.
Sem linha de fonte no fim, sem título, lista ou tabela.

Confere o texto que vai ao modelo (SYSTEM e o "como_usar" da ferramenta conhecimento_rede) — não chama a API.
"""
import os
import sys

import django

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'redeconfianca.settings')
django.setup()

from assistente import claude_client, conhecimento as con

ok = fail = 0


def t(nome, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print(f'  ok  {nome}')
    else:
        fail += 1
        print(f'FALHA {nome} {extra}')


S = claude_client.SYSTEM
bloco = S[S.index('CONHECIMENTO DA REDE'):S.index('Toda ferramenta que muda dados')]
F = con.FORMATO_DIRETO

print('— formato pedido —')
for nome, txt in (('SYSTEM', bloco), ('ferramenta', F)):
    t(f'{nome}: a conclusão vem em negrito na primeira frase', 'negrito' in txt and 'primeira frase' in txt, txt[:300])
    t(f'{nome}: pergunta só o dado que muda a resposta, no fim', 'UMA pergunta' in txt, txt[:300])
    t(f'{nome}: sem título, lista nem tabela', all(p in txt for p in ('título', 'lista', 'tabela')))
    t(f'{nome}: não pede mais a fonte no fim', 'fonte curta' not in txt and 'no fim, a fonte' not in txt, txt[:400])
    t(f'{nome}: traz o exemplo do pedido', 'Dependente gratuito → Pré → Controle no mesmo dia: MN' in txt)

print('— sim ou não, sem espaço para interpretação (22/12/2026) —')
# Pedido: "Nesse tipo de perguntas, não deixe espaço para interpretação errada, tenha a autonomia de dizer de forma
# direta, sim ou não e fazer outra pergunta que pode ajustar de acordo com a situação." (a resposta da imagem começava
# com "Provavelmente não, mas o caso depende de um dado")
for nome, txt in (('SYSTEM', bloco), ('ferramenta', F)):
    t(f'{nome}: pergunta de sim ou não começa com **Sim** ou **Não**', 'começa com **Sim' in txt and '**Não' in txt, txt[:400])
    t(f'{nome}: proíbe "provavelmente", "talvez" e "depende" na conclusão',
      all(p in txt for p in ('provavelmente', 'talvez', 'depende')), txt[:400])
    t(f'{nome}: sem o dado, decide pelo caso mais comum e diz em que se apoiou', 'caso mais comum' in txt)
    t(f'{nome}: a pergunta do fim diz o que muda com a resposta', 'diga o que muda' in txt)

t('SYSTEM: quando a pessoa responde a pergunta, aplica ao caso sem repetir tudo',
  'responder a pergunta' in bloco and 'sem repetir' in bloco)
t('SYSTEM: a fonte só se a pessoa pedir', 'só se a pessoa pedir' in bloco)
t('o exemplo vale só pela forma (a regra vem dos trechos)', 'só a forma' in bloco and 'só a forma' in F)

print('— três partes sempre: resposta curta, explicação breve e contrapergunta (23/12/2026) —')
# Pedido: "sempre trazer uma resposta curta, uma explicação breve e outra contra pergunta inteligente analisando a
# situação." (a resposta do print tinha dois parágrafos longos e uma lista de pontos para conferir)
for nome, txt in (('SYSTEM', bloco), ('ferramenta', F)):
    t(f'{nome}: as três partes, sempre', all(p in txt for p in ('TRÊS partes', 'RESPOSTA', 'EXPLICAÇÃO', 'CONTRAPERGUNTA', 'SEMPRE')), txt[:500])
    t(f'{nome}: tem limite de tamanho', '60 palavras' in txt)
    t(f'{nome}: sem lista de pontos para conferir', 'pontos para conferir' in txt)
    t(f'{nome}: a contrapergunta é o dado que viraria a conclusão, não o que a pessoa já disse',
      'viraria a conclusão' in txt and 'já contou' in txt)
    t(f'{nome}: antes do Sim, passa por todas as regras; uma que exclua já é Não',
      'TODAS as regras' in txt and 'não libera das outras' in txt and 'sem prazo' in txt)
t('gestão: dizer se a venda paga não é falar de fator', 'dizer se a venda paga' in con.AVISO_GESTAO)

print('— o que já valia continua —')
t('SYSTEM: nunca genérica, abre o documento, Vivo Ligado e fatores',
  all(p in S for p in ('NUNCA GENÉRICA', 'conhecimento_documento', 'Vivo Ligado', 'FATORES DE COMISSIONAMENTO')))
t('SYSTEM: nunca cita o Book nem página', 'NUNCA cite o Book' in S)
t('ferramenta: não cita o Book', 'não cite o Book' in F)
t('consultor: não completa com conhecimento geral', 'não complete com conhecimento geral' in con.AVISO_CONSULTOR)
t('gestão: PROIBIDO resposta genérica e nunca manda consultar a gestão',
  'PROIBIDO' in con.AVISO_GESTAO and 'NUNCA mande "consultar a gestão"' in con.AVISO_GESTAO)
t('o formato vai para os dois perfis', F in con.AVISO_CONSULTOR and F in con.AVISO_GESTAO)
t('a regra geral de Markdown deixa a resposta de regra fora de lista/tabela',
  'resposta de regra' in S[S.index('Formate em Markdown simples'):][:700])

print(f'\n{ok} ok, {fail} falha(s)')
sys.exit(1 if fail else 0)
