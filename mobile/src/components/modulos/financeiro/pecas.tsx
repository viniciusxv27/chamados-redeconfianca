/**
 * Peças do Financeiro no app: folha de ação, data e dinheiro no jeito brasileiro, escolha de anexo
 * (câmera, galeria ou arquivo), cartão de título, selos de situação e o atalho do menu (nativo ou portal).
 */
import * as DocumentPicker from 'expo-document-picker';
import * as Haptics from 'expo-haptics';
import * as ImagePicker from 'expo-image-picker';
import { type Href, router } from 'expo-router';
import { type ReactNode, useState } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Botao, Campo, Cartao, Chip, Icone, type NomeIcone, Selo, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Arquivo, Feito, ItemMenu, TituloResumo } from '@/services/modulos/financeiro';
import { reais } from '@/utils/dinheiro';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export const AZUL_FINANCEIRO = '#0EA5E9';
export const COR_PAGAR = estado.perigo;
export const COR_RECEBER = estado.sucesso;

// ── Datas e valores ──────────────────────────────────────────────────────────
function digitos(v: string, max: number) {
  return v.replace(/\D/g, '').slice(0, max);
}

export function mascaraData(v: string) {
  const d = digitos(v, 8);
  if (d.length <= 2) return d;
  if (d.length <= 4) return `${d.slice(0, 2)}/${d.slice(2)}`;
  return `${d.slice(0, 2)}/${d.slice(2, 4)}/${d.slice(4)}`;
}

/** 'DD/MM/AAAA' → 'AAAA-MM-DD' ('' se a data não existe). */
export function isoDaData(texto: string) {
  const m = texto.match(/^(\d{2})\/(\d{2})\/(\d{4})$/);
  if (!m) return '';
  const [, d, mes, a] = m;
  const data = new Date(Number(a), Number(mes) - 1, Number(d));
  if (data.getDate() !== Number(d) || data.getMonth() !== Number(mes) - 1) return '';
  return `${a}-${mes}-${d}`;
}

/** 'AAAA-MM-DD' → 'DD/MM/AAAA'. */
export function dataBR(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

export function somarDias(iso: string, dias: number) {
  const [a, m, d] = iso.split('-').map(Number);
  const data = new Date(a!, m! - 1, d! + dias);
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, '0')}-${String(data.getDate()).padStart(2, '0')}`;
}

/** 'AAAA-MM' do mês de um 'AAAA-MM-DD', andando `meses`. */
export function mesDe(iso: string, meses = 0) {
  const [a, m] = iso.split('-').map(Number);
  const data = new Date(a!, m! - 1 + meses, 1);
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, '0')}`;
}

export function fimDoMes(mes: string) {
  const [a, m] = mes.split('-').map(Number);
  const data = new Date(a!, m!, 0);
  return `${mes}-${String(data.getDate()).padStart(2, '0')}`;
}

const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
export function rotuloMes(mes: string) {
  const [a, m] = mes.split('-').map(Number);
  return `${MESES[(m ?? 1) - 1]}/${a}`;
}

/** "1.234,56" ou "1234.56" → 1234.56 (NaN se não for número). Mesma leitura do `dinheiro` da web. */
export function numeroDoTexto(texto: string) {
  let bruto = (texto || '').replace(/R\$|\s/g, '');
  if (!bruto) return 0;
  if (bruto.includes(',')) bruto = bruto.replace(/\./g, '').replace(',', '.');
  const n = Number(bruto);
  return Number.isFinite(n) ? Math.round(n * 100) / 100 : NaN;
}

/** 1234.5 → "1234,50" (para pré-preencher campo de valor). */
export function textoDoNumero(n: number | null | undefined) {
  if (n == null) return '';
  return n.toFixed(2).replace('.', ',');
}

// ── Campos ───────────────────────────────────────────────────────────────────
export function CampoData({ rotulo, valor, aoMudar, hoje, erro, atalhos = true }: { rotulo: string; valor: string; aoMudar: (v: string) => void; hoje?: string; erro?: string | null; atalhos?: boolean }) {
  const lista = hoje
    ? [
        { rotulo: 'Hoje', iso: hoje },
        { rotulo: 'Amanhã', iso: somarDias(hoje, 1) },
        { rotulo: 'Em 30 dias', iso: somarDias(hoje, 30) },
      ]
    : [];
  return (
    <View className="gap-2">
      <Campo rotulo={rotulo} icone="calendar-outline" placeholder="DD/MM/AAAA" keyboardType="number-pad" maxLength={10} value={valor} onChangeText={(v) => aoMudar(mascaraData(v))} erro={erro} />
      {atalhos && lista.length ? (
        <View className="flex-row flex-wrap gap-2">
          {lista.map((a) => (
            <Chip key={a.rotulo} rotulo={a.rotulo} ativo={isoDaData(valor) === a.iso} onPress={() => aoMudar(dataBR(a.iso))} />
          ))}
        </View>
      ) : null}
    </View>
  );
}

export function CampoValor({ rotulo, valor, aoMudar, erro, ajuda }: { rotulo: string; valor: string; aoMudar: (v: string) => void; erro?: string | null; ajuda?: string }) {
  return (
    <Campo
      rotulo={rotulo}
      icone="cash-outline"
      placeholder="0,00"
      keyboardType="decimal-pad"
      value={valor}
      onChangeText={(v) => aoMudar(v.replace(/[^\d.,-]/g, ''))}
      erro={erro}
      ajuda={ajuda}
    />
  );
}

/** Seletor para opções de texto (forma de pagamento, intervalo…): o Seletor do app trabalha com id numérico. */
export function SeletorOpcao({ rotulo, placeholder, opcoes, valor, aoEscolher, erro }: { rotulo: string; placeholder: string; opcoes: { valor: string; rotulo: string }[]; valor: string; aoEscolher: (v: string) => void; erro?: string | null }) {
  const indice = opcoes.findIndex((o) => o.valor === valor);
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={placeholder}
      itens={opcoes.map((o, i) => ({ id: i + 1, nome: o.rotulo }))}
      valor={indice >= 0 ? indice + 1 : null}
      aoEscolher={(id) => aoEscolher(opcoes[id - 1]?.valor ?? '')}
      erro={erro}
    />
  );
}

export function Alternar({ rotulo, valor, aoMudar, ajuda }: { rotulo: string; valor: boolean; aoMudar: (v: boolean) => void; ajuda?: string }) {
  const cores = useCores();
  return (
    <View className="gap-1">
      <View className="flex-row items-center gap-3">
        <Texto variante="corpoForte" className="flex-1">
          {rotulo}
        </Texto>
        <Switch value={valor} onValueChange={aoMudar} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" accessibilityLabel={rotulo} />
      </View>
      {ajuda ? (
        <Texto variante="legenda" tom="fraco">
          {ajuda}
        </Texto>
      ) : null}
    </View>
  );
}

// ── Folha (de baixo para cima) ───────────────────────────────────────────────
export function Folha({ aberta, titulo, aoFechar, children }: { aberta: boolean; titulo: string; aoFechar: () => void; children: ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="slide" onRequestClose={aoFechar} statusBarTranslucent>
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} onPress={aoFechar} accessibilityLabel="Fechar" />
        <View
          style={{
            backgroundColor: cores.fundo,
            borderTopLeftRadius: raios['2xl'],
            borderTopRightRadius: raios['2xl'],
            paddingTop: 10,
            paddingBottom: Math.max(insets.bottom, 16) + 4,
            maxHeight: '88%',
          }}>
          <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginBottom: 10 }} />
          <ScrollView contentContainerStyle={{ paddingHorizontal: 20, gap: 14, paddingBottom: 8 }} keyboardShouldPersistTaps="handled">
            <Texto variante="titulo3">{titulo}</Texto>
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Folha com um texto obrigatório (motivo do cancelamento/estorno, justificativa, correção). */
export function FolhaTexto({
  aberta,
  titulo,
  rotulo,
  explicacao,
  minimo = 5,
  botao,
  perigo,
  carregando,
  aoFechar,
  aoConfirmar,
}: {
  aberta: boolean;
  titulo: string;
  rotulo: string;
  explicacao?: string;
  minimo?: number;
  botao: string;
  perigo?: boolean;
  carregando?: boolean;
  aoFechar: () => void;
  aoConfirmar: (texto: string) => void;
}) {
  return (
    <Folha aberta={aberta} titulo={titulo} aoFechar={aoFechar}>
      {explicacao ? (
        <Texto variante="legenda" tom="suave">
          {explicacao}
        </Texto>
      ) : null}
      {/* Montado só com a folha aberta: cada abertura começa com o campo vazio. */}
      {aberta ? <CorpoTexto rotulo={rotulo} minimo={minimo} botao={botao} perigo={perigo} carregando={carregando} aoConfirmar={aoConfirmar} /> : null}
    </Folha>
  );
}

function CorpoTexto({ rotulo, minimo, botao, perigo, carregando, aoConfirmar }: { rotulo: string; minimo: number; botao: string; perigo?: boolean; carregando?: boolean; aoConfirmar: (texto: string) => void }) {
  const [texto, setTexto] = useState('');
  const curto = texto.trim().length < minimo;
  return (
    <>
      <Campo rotulo={rotulo} value={texto} onChangeText={setTexto} multiline ajuda={minimo > 1 ? `Pelo menos ${minimo} caracteres.` : undefined} />
      <Botao titulo={botao} variante={perigo ? 'perigo' : 'primario'} carregando={carregando} desativado={curto} onPress={() => aoConfirmar(texto.trim())} />
    </>
  );
}

// ── Anexo (câmera, galeria ou arquivo) ───────────────────────────────────────
const MAXIMO = 15 * 1024 * 1024; // a web recusa acima de 15 MB (financeiro/views.py:23)

export function EscolherArquivo({ rotulo, arquivo, aoMudar }: { rotulo: string; arquivo: Arquivo | null; aoMudar: (a: Arquivo | null) => void }) {
  const cores = useCores();

  async function foto(camera: boolean) {
    const permissao = camera ? await ImagePicker.requestCameraPermissionsAsync() : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!permissao.granted) {
      Alert.alert('Sem permissão', camera ? 'Libere a câmera nas configurações para fotografar.' : 'Libere as fotos nas configurações para anexar.');
      return;
    }
    const opcoes: ImagePicker.ImagePickerOptions = { mediaTypes: ['images'], quality: 0.7 };
    const r = camera ? await ImagePicker.launchCameraAsync(opcoes) : await ImagePicker.launchImageLibraryAsync(opcoes);
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    if ((a.fileSize ?? 0) > MAXIMO) return void Alert.alert('Arquivo grande demais', 'O anexo pode ter até 15 MB.');
    const nome = a.fileName && /\.(jpe?g|png|webp)$/i.test(a.fileName) ? a.fileName : `foto-${Date.now()}.jpg`;
    aoMudar({ uri: a.uri, nome, tipo: a.mimeType ?? 'image/jpeg' });
  }

  async function documento() {
    // A web aceita PDF, imagem ou XML (financeiro/views.py:24).
    const r = await DocumentPicker.getDocumentAsync({ type: ['application/pdf', 'image/*', 'text/xml', 'application/xml'], copyToCacheDirectory: true });
    if (r.canceled || !r.assets[0]) return;
    const a = r.assets[0];
    if ((a.size ?? 0) > MAXIMO) return void Alert.alert('Arquivo grande demais', 'O anexo pode ter até 15 MB.');
    aoMudar({ uri: a.uri, nome: a.name, tipo: a.mimeType ?? 'application/octet-stream' });
  }

  return (
    <View className="gap-2">
      <Texto variante="legenda" tom="suave">
        {rotulo}
      </Texto>
      {arquivo ? (
        <View className="flex-row items-center gap-3" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: cores.superficie, borderWidth: 1, borderColor: cores.borda }}>
          <Icone nome={arquivo.tipo.startsWith('image/') ? 'image-outline' : 'document-attach-outline'} tamanho={20} cor={AZUL_FINANCEIRO} />
          <Texto variante="legenda" className="flex-1" numberOfLines={1}>
            {arquivo.nome}
          </Texto>
          <Pressable onPress={() => aoMudar(null)} accessibilityLabel="Tirar o anexo" hitSlop={10}>
            <Icone nome="close-circle" tamanho={20} cor={cores.texto3} />
          </Pressable>
        </View>
      ) : (
        <View className="flex-row flex-wrap gap-2">
          <Botao titulo="Câmera" icone="camera-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(true)} />
          <Botao titulo="Galeria" icone="images-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void foto(false)} />
          <Botao titulo="Arquivo" icone="document-outline" variante="secundario" tamanho="sm" larguraTotal={false} onPress={() => void documento()} />
        </View>
      )}
    </View>
  );
}

// ── Situação e cartões ───────────────────────────────────────────────────────
export const COR_SITUACAO: Record<string, string> = {
  ABERTO: estado.info,
  PARCIAL: estado.alerta,
  QUITADO: estado.sucesso,
  CANCELADO: '#9CA3AF',
  VENCIDO: estado.perigo,
  RASCUNHO: '#9CA3AF',
  PROCESSANDO: estado.alerta,
  AUTORIZADA: estado.sucesso,
  REJEITADA: estado.perigo,
  DENEGADA: estado.perigo,
  CANCELADA: '#6B7280',
};

export function SeloSituacao({ status, nome }: { status: string; nome: string }) {
  return <Selo texto={nome} cor={COR_SITUACAO[status] ?? '#6B7280'} />;
}

export function CartaoTitulo({ t, marcado, aoMarcar, onPress }: { t: TituloResumo; marcado?: boolean; aoMarcar?: () => void; onPress?: () => void }) {
  const cores = useCores();
  const cor = t.tipo === 'PAGAR' ? COR_PAGAR : COR_RECEBER;
  return (
    <Cartao onPress={onPress ?? (() => router.push(`/modulo/financeiro/titulo/${t.id}` as Href))} acessibilidade={t.descricao} style={{ padding: 14, gap: 8 }}>
      <View className="flex-row items-start gap-3">
        {aoMarcar ? (
          <Pressable onPress={aoMarcar} hitSlop={10} accessibilityLabel={marcado ? 'Desmarcar' : 'Marcar para baixar'}>
            <Icone nome={marcado ? 'checkbox' : 'square-outline'} tamanho={22} cor={marcado ? marca[500] : cores.texto3} />
          </Pressable>
        ) : (
          <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: comAlfa(cor, 0.12), alignItems: 'center', justifyContent: 'center' }}>
            <Icone nome={t.tipo === 'PAGAR' ? 'arrow-up' : 'arrow-down'} tamanho={16} cor={cor} />
          </View>
        )}
        <View className="flex-1 gap-0.5">
          <Texto variante="corpoForte" numberOfLines={2}>
            {t.descricao}
            {t.rotulo_parcela ? ` · ${t.rotulo_parcela}` : ''}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={1}>
            {[t.numero ? `Nº ${t.numero}` : null, t.pessoa_nome, t.loja?.nome].filter(Boolean).join(' · ') || '—'}
          </Texto>
          {t.rateios.length ? (
            <Texto variante="legenda" tom="fraco" numberOfLines={2}>
              Rateio: {t.rateios.map((r) => `${r.loja.nome} ${reais(r.valor)}`).join('; ')}
            </Texto>
          ) : null}
        </View>
        <View className="items-end gap-1">
          <Texto variante="corpoForte">{reais(t.status === 'QUITADO' || t.status === 'CANCELADO' ? t.valor : t.saldo)}</Texto>
          <Texto variante="legenda" tom="fraco">
            {dataBR(t.vencimento)}
          </Texto>
        </View>
      </View>
      <View className="flex-row items-center gap-2">
        <SeloSituacao status={t.status} nome={t.status_nome} />
        {t.forma_nome ? <Selo texto={t.forma_nome} cor="#6B7280" ponto={false} /> : null}
        {t.tem_anexo ? <Icone nome="attach" tamanho={16} cor={cores.texto3} /> : null}
      </View>
    </Cartao>
  );
}

// ── Menu (nativo ou portal dentro do app) ────────────────────────────────────
export function abrirItem(item: Pick<ItemMenu, 'rota' | 'caminho_web' | 'rotulo'>) {
  if (item.rota) router.push(item.rota as Href);
  else void abrirNoPortal(item.caminho_web, item.rotulo);
}

export function LinhaMenu({ item }: { item: ItemMenu }) {
  const cores = useCores();
  return (
    <Pressable onPress={() => abrirItem(item)} accessibilityRole="button" accessibilityLabel={item.rotulo} style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12 }}>
      <View style={{ width: 34, height: 34, borderRadius: 10, backgroundColor: comAlfa(AZUL_FINANCEIRO, 0.12), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome={item.icone as NomeIcone} tamanho={18} cor={AZUL_FINANCEIRO} />
      </View>
      <Texto variante="corpo" className="flex-1">
        {item.rotulo}
      </Texto>
      {item.rota ? null : <Selo texto="portal" cor={cores.texto3} ponto={false} />}
      <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
    </Pressable>
  );
}

// ── Ações ────────────────────────────────────────────────────────────────────
export function confirmar(titulo: string, mensagem: string, botao = 'Confirmar', perigo = false) {
  return new Promise<boolean>((ok) => {
    Alert.alert(titulo, mensagem, [
      { text: 'Voltar', style: 'cancel', onPress: () => ok(false) },
      { text: botao, style: perigo ? 'destructive' : 'default', onPress: () => ok(true) },
    ]);
  });
}

/** Resultado de uma ação: vibra, mostra a frase da web (e os avisos) e chama `depois` no sucesso. */
export function avisarResultado(promessa: Promise<Feito>, depois?: (f: Feito) => void) {
  return promessa.then(
    (f) => {
      if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
      const extra = [...(f.avisos ?? []), ...(f.erros ?? [])].filter(Boolean);
      Alert.alert('Pronto', [f.mensagem, ...extra].join('\n\n'));
      depois?.(f);
      return f;
    },
    (erro: unknown) => {
      if (Platform.OS !== 'web') void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
      Alert.alert('Não deu certo', mensagemDoErro(erro));
      return null;
    },
  );
}

export function Secao({ titulo, children, direita }: { titulo: string; children: ReactNode; direita?: ReactNode }) {
  return (
    <View className="gap-3">
      <View className="flex-row items-center justify-between">
        <Texto variante="rotulo" tom="fraco">
          {titulo}
        </Texto>
        {direita}
      </View>
      {children}
    </View>
  );
}

export function Aviso({ texto, cor = estado.alerta, icone = 'information-circle-outline' }: { texto: string; cor?: string; icone?: NomeIcone }) {
  return (
    <View className="flex-row items-start gap-2" style={{ padding: 12, borderRadius: raios.lg, backgroundColor: comAlfa(cor, 0.1) }}>
      <Icone nome={icone} tamanho={18} cor={cor} />
      <Texto variante="legenda" className="flex-1" style={{ color: cor }}>
        {texto}
      </Texto>
    </View>
  );
}
