"""Versões da Automação SAP: conferir o instalador (.exe) que o SUPERADMIN sobe e entregar ao app da loja.

Desde 01/12/2026 a versão nova é o instalador do AutomacaoSAP: a loja baixa, instala e abre
como qualquer programa. As versões antigas (.zip da pasta AutomacaoSAP inteira) ficam
guardadas: é o que recebe quem ainda só sabe extrair zip (o app antigo e a Ponte), até
instalar o .exe. config e logs são da loja e nunca vêm do pacote.
"""
import hashlib
import re
import struct

from django.conf import settings

# Entradas que o atualizador do app NÃO copia por cima (são da loja).
PASTAS_DA_LOJA = ('config', 'logs')
# Instalador do app (PyInstaller + _internal comprimidos): o zip de hoje tem ~23 MB.
TAMANHO_MAXIMO = 150 * 1024 * 1024
TIPO_EXE = 'application/vnd.microsoft.portable-executable'
TIPO_ZIP = 'application/zip'
FORMATOS_ANTIGOS = ('zip',)            # quem pergunta sem dizer o que sabe abrir (app antigo, Ponte)
FORMATOS = ('exe', 'zip')


class PacoteInvalido(ValueError):
    pass


def versao_do_nome(nome):
    """'AutomacaoSAP_Setup_v1.2.1.exe' → '1.2.1'."""
    achado = re.search(r'v?(\d+(?:\.\d+){1,3})', nome or '', re.I)
    return achado.group(1) if achado else ''


def formatos_pedidos(texto):
    """?formatos=exe,zip → ('exe', 'zip'). Sem o parâmetro: só zip (o app antigo e a Ponte não mandam)."""
    pedidos = tuple(f for f in (p.strip().lower() for p in str(texto or '').split(',')) if f in FORMATOS)
    return pedidos or FORMATOS_ANTIGOS


def conferir_instalador(arquivo, nome=''):
    """Confere o instalador e devolve (sha256, tamanho). Levanta PacoteInvalido com o motivo em português.

    Só passa programa do Windows de verdade: cabeçalho "MZ", assinatura "PE" e que não seja DLL.
    """
    if nome and not nome.lower().endswith('.exe'):
        if nome.lower().endswith('.zip'):
            raise PacoteInvalido('o .zip não é mais aceito: envie o instalador (.exe) da Automação SAP.')
        raise PacoteInvalido('envie o instalador (.exe) da Automação SAP.')
    arquivo.seek(0, 2)
    tamanho = arquivo.tell()
    arquivo.seek(0)
    if not tamanho:
        raise PacoteInvalido('O arquivo está vazio.')
    if tamanho > TAMANHO_MAXIMO:
        raise PacoteInvalido(f'O instalador passa de {TAMANHO_MAXIMO // (1024 * 1024)} MB.')
    cabeca = arquivo.read(64 * 1024)
    arquivo.seek(0)
    if cabeca[:2] != b'MZ' or len(cabeca) < 0x40:
        raise PacoteInvalido('Isso não é um programa do Windows (.exe).')
    pe = struct.unpack_from('<I', cabeca, 0x3C)[0]
    if pe + 24 > len(cabeca) or cabeca[pe:pe + 4] != b'PE\0\0':
        raise PacoteInvalido('Isso não é um programa do Windows (.exe): o arquivo está incompleto ou corrompido.')
    caracteristicas = struct.unpack_from('<H', cabeca, pe + 22)[0]
    if caracteristicas & 0x2000:
        raise PacoteInvalido('Isso é uma biblioteca (DLL), não o instalador.')
    resumo = hashlib.sha256()
    for bloco in iter(lambda: arquivo.read(1024 * 1024), b''):
        resumo.update(bloco)
    arquivo.seek(0)
    return resumo.hexdigest(), tamanho


def em_disco():
    return settings.STORAGES['default']['BACKEND'].endswith('FileSystemStorage')


def tipo_do_arquivo(versao):
    return TIPO_EXE if versao.formato == 'exe' else TIPO_ZIP


def link_temporario(versao):
    """Link de 1 h no MinIO, já com o nome e o tipo do arquivo (o bucket assina em SigV4)."""
    import boto3
    from botocore.config import Config
    from django.core.files.storage import default_storage

    cliente = boto3.client('s3', endpoint_url=settings.AWS_S3_ENDPOINT_URL, region_name=settings.AWS_S3_REGION_NAME,
                           aws_access_key_id=settings.AWS_ACCESS_KEY_ID, aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY,
                           config=Config(signature_version='s3v4'))
    return cliente.generate_presigned_url('get_object', ExpiresIn=3600, Params={
        'Bucket': settings.AWS_STORAGE_BUCKET_NAME, 'Key': default_storage._normalize_name(versao.arquivo.name),
        'ResponseContentDisposition': f'attachment; filename="{versao.nome_para_baixar}"',
        'ResponseContentType': tipo_do_arquivo(versao)})


def chave_confere(request, chave_certa):
    import hmac
    enviada = request.headers.get('X-Chave-Automacao') or request.GET.get('chave') or ''
    return bool(chave_certa) and hmac.compare_digest(enviada.strip(), chave_certa)


# ── Instalador da Ponte ───────────────────────────────────────────────────────
# A imagem do portal já sai com o instalador (o Dockerfile roda ponte_sap/construir_instalador.py).
# O SUPERADMIN ainda pode enviar um pela tela: vale o de versão maior (empate: o da imagem).
def ponte_embutida():
    """(versão, caminho) do instalador gerado no build da imagem, ou None."""
    import re
    from pathlib import Path
    base = Path(settings.BASE_DIR) / 'ponte_sap'
    exe = base / 'dist' / 'PonteAutomacaoSAP.exe'
    if not exe.is_file():
        return None
    try:
        achado = re.search(r"^VERSAO = '([\d.]+)'", (base / 'ponte.py').read_text(encoding='utf-8'), re.M)
    except OSError:
        achado = None
    return (achado.group(1) if achado else '0.0.0'), exe


def ponte_oferecida():
    """O instalador que a página oferece: {'versao', 'origem': 'imagem'|'enviada', 'item'|'caminho'} ou None."""
    from .models import InstaladorPonteSAP, versao_em_tupla
    enviada = InstaladorPonteSAP.atual()
    embutida = ponte_embutida()
    if embutida and (enviada is None or versao_em_tupla(embutida[0]) >= versao_em_tupla(enviada.versao)):
        return {'versao': embutida[0], 'origem': 'imagem', 'caminho': embutida[1]}
    if enviada is not None:
        return {'versao': enviada.versao, 'origem': 'enviada', 'item': enviada}
    return None
