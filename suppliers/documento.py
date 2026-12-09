"""CPF ou CNPJ do fornecedor (09/12/2026).

O campo ``Supplier.cnpj`` aceita os dois e guarda só os dígitos; as telas mostram formatado.
"""
import re


def so_digitos(texto):
    return re.sub(r'\D', '', str(texto or ''))


def tipo_documento(texto):
    """'CPF', 'CNPJ' ou '' pelo número de dígitos."""
    n = len(so_digitos(texto))
    return 'CPF' if n == 11 else 'CNPJ' if n == 14 else ''


def formatar_documento(texto):
    """000.000.000-00 (CPF) ou 00.000.000/0000-00 (CNPJ); outro tamanho volta como veio."""
    d = so_digitos(texto)
    if len(d) == 11:
        return f'{d[:3]}.{d[3:6]}.{d[6:9]}-{d[9:]}'
    if len(d) == 14:
        return f'{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}'
    return str(texto or '')


def _digito(base, pesos):
    resto = sum(int(n) * p for n, p in zip(base, pesos)) % 11
    return '0' if resto < 2 else str(11 - resto)


def cpf_valido(texto):
    d = so_digitos(texto)
    if len(d) != 11 or len(set(d)) == 1:
        return False
    return (_digito(d[:9], range(10, 1, -1)) == d[9]
            and _digito(d[:10], range(11, 1, -1)) == d[10])


def cnpj_valido(texto):
    d = so_digitos(texto)
    if len(d) != 14 or len(set(d)) == 1:
        return False
    pesos = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    return _digito(d[:12], pesos) == d[12] and _digito(d[:13], [6] + pesos) == d[13]


def problema_do_documento(texto):
    """Mensagem do que está errado no CPF/CNPJ, ou '' se está certo."""
    d = so_digitos(texto)
    if not d:
        return 'Informe o CPF ou o CNPJ.'
    if len(d) not in (11, 14):
        return (f'O CPF tem 11 dígitos e o CNPJ tem 14; o número digitado tem {len(d)}. '
                'Confira e digite de novo.')
    if len(d) == 11 and not cpf_valido(d):
        return f'CPF inválido ({formatar_documento(d)}): os dígitos verificadores não conferem. Confira o número.'
    if len(d) == 14 and not cnpj_valido(d):
        return f'CNPJ inválido ({formatar_documento(d)}): os dígitos verificadores não conferem. Confira o número.'
    return ''
