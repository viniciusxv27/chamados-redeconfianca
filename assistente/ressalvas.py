"""Tira das respostas a ressalva "não foi conferida no Vivo Ligado" (28/12/2026).

Pedido: "remover essa frase que aparece em tudo 'que não foi conferida no vivo ligado'". As instruções deixaram de pedir a
frase e a proíbem; aqui é a garantia, porque o modelo a relê nas respostas antigas da conversa. Só sai a frase da
ressalva: citar uma publicação do Vivo Ligado ou o resultado de uma conferência continua. Quem pergunta da conferência
recebe a resposta inteira.
"""
import re

_VIVO = re.compile(r'vivo\s+ligado', re.I)
_INICIO = r'(?<![^\W_])'   # começo de palavra, mesmo colado no "_" do itálico
_NAO_CONFERIDA = re.compile(_INICIO + r'n[ãa]o\s+(?:\w+\s+){0,3}?(?:conferid|confirmad|checad|validad|confirmaç)', re.I)
# "vale conferir a publicação vigente no Vivo Ligado"; "confira o POP no Vivo Ligado" é orientação e fica
_VALE = re.compile(_INICIO + r'(?:conferir|confirmar|checar|validar|verificar|confira|confirme|cheque|valide|verifique)\b'
                   r'.*(?:vigente|\blá\b)', re.I)
# Emendada em outra informação: sai só o trecho. "O POP é de 2023, e as fichas ainda não foram conferidas no Vivo Ligado."
_TRECHO = (r'(?:ainda\s+)?n[ãa]o\s+(?:(?:foi|foram|está|estão)\s+)?(?:conferid|confirmad)[oa]s?\s+'
           r'n[oa]\s+(?:publicaç\w+\s+vigente\s+do\s+)?vivo\s+ligado')
_NO_MEIO = re.compile(r',\s+que\s+' + _TRECHO + ',', re.I)
_EMENDA = re.compile(r'(?:,\s+(?:e|mas)\s+(?:as?|os?|ess[ae]s?|est[ae]s?)\s+(?:\w+\s+){1,4}?|,\s+(?:(?:e|mas|que)\s+)?|\s+(?:e|mas)\s+)'
                     + _TRECHO + r'(?:[,;]\s*(?:então|por isso)\s+vale[^.!?\n]*)?(?=[.!?*_]|$)', re.I)
PERGUNTA_DA_CONFERENCIA = re.compile(r'vivo\s+ligado|conferid|conferênc|conferenc', re.I)
_FRASES = re.compile(r'(?<=[.!?])(\s+)')
_SO_MARCA = re.compile(r'^[\s>*_\-•]*(?:\*\*)?(?:(?:obs|observação|ressalva|atenção|nota)\s*[.:]*)?[\s*_]*$', re.I)
_MATERIAL = '\n\n---\nMATERIAL DO PORTAL'   # o que a janela junta depois da pergunta (colaborador.material_para_claude)


def _e_ressalva(frase):
    return bool(_VIVO.search(frase) and (_NAO_CONFERIDA.search(frase) or _VALE.search(frase)))


def _limpar_linha(linha):
    linha = _EMENDA.sub('', _NO_MEIO.sub('', linha))
    partes = _FRASES.split(linha)   # frase, espaço, frase, espaço...
    frases = partes[::2]
    ficam = [not _e_ressalva(f) for f in frases]
    if all(ficam):
        return linha
    # "Vale checar a publicação vigente." logo depois da ressalva é a mesma ressalva
    ficam = [fica and not (i and not ficam[i - 1] and _VALE.search(f))
             for i, (f, fica) in enumerate(zip(frases, ficam))]
    nova = ' '.join(f for f, fica in zip(frases, ficam) if fica)
    if _SO_MARCA.match(nova):
        return None
    for marca in ('*', '_'):   # o itálico que perdeu a outra ponta
        if linha.strip().startswith(marca) and not linha.strip().startswith((marca * 2, marca + ' ')) and nova.count(marca) % 2:
            nova = nova.replace(marca, '', 1) if nova.strip().startswith(marca) else nova.rstrip(marca)
    return nova.rstrip()


def sem_ressalva(texto, pergunta=''):
    """``texto`` sem a ressalva. ``pergunta``: o que a pessoa escreveu (se ela pergunta da conferência, nada sai)."""
    if not texto or not _VIVO.search(texto) or PERGUNTA_DA_CONFERENCIA.search((pergunta or '').split(_MATERIAL)[0]):
        return texto
    linhas, saida, codigo, mudou = texto.split('\n'), [], False, False
    for linha in linhas:
        if linha.lstrip().startswith('```'):
            codigo = not codigo
        nova = linha if codigo or not _VIVO.search(linha) else _limpar_linha(linha)
        mudou = mudou or nova != linha
        if nova is not None:
            saida.append(nova)
    if not mudou:
        return texto
    limpo = re.sub(r'\n{3,}', '\n\n', '\n'.join(saida)).strip()
    return limpo or texto


def _texto(conteudo):
    if isinstance(conteudo, str):
        return conteudo
    return ' '.join(b.get('text', '') for b in conteudo or [] if isinstance(b, dict) and b.get('type') == 'text')


def historico_sem_ressalva(mensagens):
    """O histórico que volta ao modelo ([{role, content}]), sem a ressalva nas respostas antigas."""
    saida, pergunta = [], ''
    for m in mensagens or []:
        if m.get('role') == 'user':
            pergunta = _texto(m.get('content'))
        elif isinstance(m.get('content'), str):
            m = {**m, 'content': sem_ressalva(m['content'], pergunta)}
        saida.append(m)
    return saida


def conversa_sem_ressalva(falas):
    """As falas guardadas (``AssistenteMensagem``) para mostrar na tela; muda só o objeto na memória, nunca o banco."""
    pergunta = ''
    for m in falas:
        if m.papel == 'user':
            pergunta = m.conteudo
        else:
            m.conteudo = sem_ressalva(m.conteudo, pergunta)
    return falas
