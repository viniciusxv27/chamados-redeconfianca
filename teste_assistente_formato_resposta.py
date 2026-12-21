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
    t(f'{nome}: o outro caminho vai num parágrafo curto', 'outro caminho' in txt)
    t(f'{nome}: sem título, lista nem tabela', all(p in txt for p in ('título', 'lista', 'tabela')))
    t(f'{nome}: não pede mais a fonte no fim', 'fonte curta' not in txt and 'no fim, a fonte' not in txt, txt[:400])
    t(f'{nome}: traz o exemplo do pedido', 'Dependente gratuito → Pré → Controle no mesmo dia: MN' in txt)

t('SYSTEM: quando a pessoa responde a pergunta, aplica ao caso sem repetir tudo',
  'responder a pergunta' in bloco and 'sem repetir' in bloco)
t('SYSTEM: a fonte só se a pessoa pedir', 'só se a pessoa pedir' in bloco)
t('o exemplo vale só pela forma (a regra vem dos trechos)', 'só a forma' in bloco and 'só a forma' in F)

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
