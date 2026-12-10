/**
 * Peças do módulo E-mail: item da lista, tela de conectar, corpo da mensagem (WebView sem
 * JavaScript), escolher pasta e os ajudantes de data/endereço.
 */
import { type Href, router } from 'expo-router';
import { useRef, useState } from 'react';
import { KeyboardAvoidingView, Linking, Modal, Platform, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Avatar, Botao, CabecalhoGrande, Campo, Cartao, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { Web } from '@/components/ui/web';
import { estado as corEstado, marca } from '@/constants/theme';
import { useConectar } from '@/hooks/modulos/email';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Endereco, EstadoEmail, Pasta, Papel, ResumoMensagem } from '@/services/modulos/email';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export const COR_EMAIL = '#FB923C';

const MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
const DIAS = ['domingo', 'segunda', 'terça', 'quarta', 'quinta', 'sexta', 'sábado'];

function doisDigitos(n: number) {
  return String(n).padStart(2, '0');
}

/** Como a lista da web: hoje → hora; este ano → "9 out"; antes → 09/10/25. */
export function dataCurta(iso: string | null) {
  if (!iso) return '';
  const d = new Date(iso);
  const hoje = new Date();
  if (d.toDateString() === hoje.toDateString()) return `${doisDigitos(d.getHours())}:${doisDigitos(d.getMinutes())}`;
  if (d.getFullYear() === hoje.getFullYear()) return `${d.getDate()} ${MESES[d.getMonth()]}`;
  return `${doisDigitos(d.getDate())}/${doisDigitos(d.getMonth() + 1)}/${String(d.getFullYear()).slice(2)}`;
}

/** "segunda, 9 de out. de 2026, 14:03" (o dataLonga da web). */
export function dataLonga(iso: string | null) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${DIAS[d.getDay()]}, ${d.getDate()} de ${MESES[d.getMonth()]}. de ${d.getFullYear()}, ${doisDigitos(d.getHours())}:${doisDigitos(d.getMinutes())}`;
}

export function nomeDe(e: Endereco | null | undefined) {
  return e ? e.nome || e.email || '(sem remetente)' : '(sem remetente)';
}

export function enderecosEmTexto(lista: Endereco[]) {
  return lista.map((e) => (e.nome ? `${e.nome} <${e.email}>` : e.email)).join(', ');
}

export const ICONE_PAPEL: Record<Papel, NomeIcone> = {
  entrada: 'mail-outline',
  enviados: 'paper-plane-outline',
  rascunhos: 'document-text-outline',
  lixeira: 'trash-outline',
  spam: 'warning-outline',
  arquivo: 'archive-outline',
  '': 'folder-outline',
};

/** Abre o escrever (novo, responder, encaminhar, rascunho). */
export function irParaEscrever(params: Record<string, string | number | undefined>) {
  const limpo = Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
  router.push({ pathname: '/modulo/email/escrever' as Href as never, params: limpo });
}

// ── Pastas em árvore (webmail 09/12/2026) ─────────────────────────────────

/** O número ao lado da pasta pela configuração dela (não lidas, total ou nenhum). */
export function numeroDaPasta(p: Pasta) {
  const qual = p.config?.contador ?? 'nao_lidas';
  if (qual === 'nenhum') return 0;
  if (qual === 'total') return p.total;
  return p.papel === 'enviados' || p.papel === 'lixeira' ? 0 : p.nao_lidas;
}

/** Cor da pasta (configurada) ou a cor da marca. */
export function corDaPasta(p: Pasta | undefined) {
  return p?.config?.cor || marca[500];
}

/** "Fornecedores › Boletos" — o caminho com o separador do servidor trocado. */
export function caminhoBonito(p: Pasta) {
  if (p.papel) return p.nome;
  return p.caminho.split(/[/.]/).filter(Boolean).join(' › ') || p.nome;
}

/** Ancestrais de uma pasta (da raiz até a mãe). */
export function maesDe(pastas: Pasta[], id: string) {
  const porId = new Map(pastas.map((p) => [p.id, p]));
  const saida: Pasta[] = [];
  let atual = porId.get(id);
  const visto = new Set<string>();
  while (atual?.pai && !visto.has(atual.pai)) {
    visto.add(atual.pai);
    const mae = porId.get(atual.pai);
    if (!mae) break;
    saida.unshift(mae);
    atual = mae;
  }
  return saida;
}

/**
 * As pastas do menu: subpastas recolhidas até abrir a mãe (`abertas`), escondidas fora (a não ser
 * `mostrarEscondidas`). A ordem é a do servidor (árvore, irmãs pela ordem configurada).
 */
export function pastasDoMenu(pastas: Pasta[], abertas: Set<string>, mostrarEscondidas = false) {
  const porId = new Map(pastas.map((p) => [p.id, p]));
  return pastas.filter((p) => {
    if (!mostrarEscondidas && p.config?.escondida) return false;
    let mae = p.pai ? porId.get(p.pai) : undefined;
    const visto = new Set<string>();
    while (mae && !visto.has(mae.id)) {
      visto.add(mae.id);
      if (!abertas.has(mae.id)) return false;
      if (!mostrarEscondidas && mae.config?.escondida) return false;
      mae = mae.pai ? porId.get(mae.pai) : undefined;
    }
    return true;
  });
}

/** Folha de opções (o menu ⋯ da pasta / da regra): Android só aceita 3 botões no Alert. */
export function FolhaOpcoes({
  visivel,
  titulo,
  opcoes,
  aoFechar,
}: {
  visivel: boolean;
  titulo: string;
  opcoes: { rotulo: string; icone: NomeIcone; perigo?: boolean; desativado?: boolean; aoTocar: () => void }[];
  aoFechar: () => void;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={visivel} transparent animationType="slide" onRequestClose={aoFechar}>
      <Pressionavel onPress={aoFechar} escala={1} style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} accessibilityLabel="Fechar">
        <View />
      </Pressionavel>
      <View style={{ maxHeight: '75%', backgroundColor: cores.superficie, borderTopLeftRadius: 24, borderTopRightRadius: 24, paddingTop: 18, paddingBottom: Math.max(insets.bottom, 16) }}>
        <Texto variante="titulo3" numberOfLines={1} style={{ paddingHorizontal: 20, paddingBottom: 10 }}>
          {titulo}
        </Texto>
        <ScrollView>
          {opcoes.map((o) => (
            <Pressionavel
              key={o.rotulo}
              disabled={o.desativado}
              onPress={() => {
                aoFechar();
                o.aoTocar();
              }}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 14, paddingVertical: 14, paddingHorizontal: 20, opacity: o.desativado ? 0.4 : 1 }}>
              <Icone nome={o.icone} tamanho={20} cor={o.perigo ? corEstado.perigo : marca[500]} />
              <Texto variante="corpo" style={{ color: o.perigo ? corEstado.perigo : cores.texto }}>
                {o.rotulo}
              </Texto>
            </Pressionavel>
          ))}
        </ScrollView>
      </View>
    </Modal>
  );
}

/** Pede um texto (nome da pasta, novo nome): o Alert.prompt só existe no iOS. */
export function PedirTexto({
  visivel,
  titulo,
  rotulo,
  inicial,
  botao,
  carregando,
  aoConfirmar,
  aoFechar,
}: {
  visivel: boolean;
  titulo: string;
  rotulo: string;
  inicial?: string;
  botao: string;
  carregando?: boolean;
  aoConfirmar: (texto: string) => void;
  aoFechar: () => void;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [texto, setTexto] = useState(inicial ?? '');
  const [aberto, setAberto] = useState(false);
  if (visivel !== aberto) {
    setAberto(visivel);
    if (visivel) setTexto(inicial ?? '');
  }
  return (
    <Modal visible={visivel} transparent animationType="fade" onRequestClose={aoFechar}>
      <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, justifyContent: 'flex-end' }}>
        <Pressionavel onPress={aoFechar} escala={1} style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} accessibilityLabel="Fechar">
          <View />
        </Pressionavel>
        <View style={{ backgroundColor: cores.superficie, borderTopLeftRadius: 24, borderTopRightRadius: 24, padding: 20, gap: 14, paddingBottom: Math.max(insets.bottom, 20) }}>
          <Texto variante="titulo3">{titulo}</Texto>
          <Campo rotulo={rotulo} value={texto} onChangeText={setTexto} maxLength={80} autoFocus onSubmitEditing={() => texto.trim() && aoConfirmar(texto.trim())} returnKeyType="done" />
          <View style={{ flexDirection: 'row', gap: 10 }}>
            <View style={{ flex: 1 }}>
              <Botao titulo="Cancelar" variante="secundario" onPress={aoFechar} />
            </View>
            <View style={{ flex: 1 }}>
              <Botao titulo={botao} carregando={carregando} desativado={!texto.trim()} onPress={() => aoConfirmar(texto.trim())} />
            </View>
          </View>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

// ── Item da lista ───────────────────────────────────────────────────────────

export function ItemMensagem({
  m,
  papel,
  selecionada,
  selecionando,
  onPress,
  onLongPress,
}: {
  m: ResumoMensagem;
  papel: Papel;
  selecionada: boolean;
  selecionando: boolean;
  onPress: () => void;
  onLongPress: () => void;
}) {
  const cores = useCores();
  // Em Enviados e Rascunhos o que importa é para quem foi.
  const quem = papel === 'enviados' || papel === 'rascunhos' ? `Para: ${m.para.map((p) => p.nome || p.email).join(', ') || '—'}` : nomeDe(m.de);
  const forte = !m.lida;
  return (
    <Pressionavel
      onPress={onPress}
      onLongPress={onLongPress}
      delayLongPress={300}
      accessibilityLabel={`${m.lida ? '' : 'Não lida. '}${quem}. ${m.assunto}`}
      style={{
        flexDirection: 'row',
        gap: 12,
        paddingVertical: 12,
        paddingHorizontal: 14,
        borderRadius: 16,
        backgroundColor: selecionada ? comAlfa(marca[500], 0.12) : cores.superficie,
        borderWidth: 1,
        borderColor: selecionada ? marca[500] : cores.borda,
      }}>
      {selecionando ? (
        <View style={{ width: 40, height: 40, alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={selecionada ? 'checkmark-circle' : 'ellipse-outline'} tamanho={26} cor={selecionada ? marca[500] : cores.texto3} />
        </View>
      ) : (
        <View>
          <Avatar nome={nomeDe(papel === 'enviados' ? m.para[0] : m.de)} tamanho={40} />
          {forte ? <View style={{ position: 'absolute', top: -1, right: -1, width: 12, height: 12, borderRadius: 6, backgroundColor: marca[500], borderWidth: 2, borderColor: cores.superficie }} /> : null}
        </View>
      )}
      <View style={{ flex: 1, gap: 2 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <Texto variante={forte ? 'corpoForte' : 'corpo'} numberOfLines={1} className="flex-1">
            {quem}
          </Texto>
          {m.sinalizada ? <Icone nome="star" tamanho={14} cor="#F59E0B" /> : null}
          {m.anexo ? <Icone nome="attach" tamanho={15} cor={cores.texto3} /> : null}
          {m.respondida ? <Icone nome="arrow-undo" tamanho={13} cor={cores.texto3} /> : null}
          <Texto variante="legenda" tom={forte ? 'marca' : 'fraco'}>
            {dataCurta(m.data)}
          </Texto>
        </View>
        <Texto variante="legenda" numberOfLines={1} style={{ color: forte ? cores.texto : cores.texto2, fontWeight: forte ? '600' : '400' }}>
          {m.rascunho ? '[Rascunho] ' : ''}
          {m.assunto}
        </Texto>
        {m.previa ? (
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {m.previa}
          </Texto>
        ) : null}
        {m.pasta_nome ? (
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start', marginTop: 2, paddingHorizontal: 8, paddingVertical: 2, borderRadius: 8, backgroundColor: comAlfa(marca[500], 0.1) }}>
            <Icone nome={ICONE_PAPEL[m.papel ?? ''] ?? 'folder-outline'} tamanho={12} cor={marca[500]} />
            <Texto variante="legenda" tom="marca" style={{ fontSize: 11 }} numberOfLines={1}>
              {m.pasta_nome}
            </Texto>
          </View>
        ) : null}
      </View>
    </Pressionavel>
  );
}

// ── Conectar ────────────────────────────────────────────────────────────────

/** A tela de conectar da web (templates/webmail/conectar.html): e-mail institucional + senha. */
export function TelaConectar({ estado }: { estado: EstadoEmail }) {
  const cores = useCores();
  const conectar = useConectar();
  const [emailDigitado, setEmail] = useState(estado.conta?.email ?? '');
  const [senha, setSenha] = useState('');
  const recusada = estado.conta?.senha_recusada;
  const entrar = () => conectar.mutate({ emailDigitado: emailDigitado.trim(), senha }, { onSuccess: () => setSenha('') });

  return (
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
      <ScrollView contentContainerStyle={{ paddingBottom: 48 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
        <CabecalhoGrande titulo="E-mail" subtitulo="Seu e-mail institucional" />
        <View style={{ paddingHorizontal: 20, gap: 18 }}>
          <Cartao style={{ padding: 18, gap: 10 }}>
            <View style={{ width: 48, height: 48, borderRadius: 16, backgroundColor: comAlfa(COR_EMAIL, 0.15), alignItems: 'center', justifyContent: 'center' }}>
              <Icone nome="mail-open-outline" tamanho={24} cor={COR_EMAIL} />
            </View>
            <Texto variante="titulo3">{recusada ? 'Entre de novo no seu e-mail' : 'Conectar meu e-mail'}</Texto>
            <Texto variante="legenda" tom="suave">
              {recusada
                ? 'O servidor de e-mail recusou a senha guardada (ela foi trocada?). Digite a senha atual para continuar.'
                : `Use o e-mail da empresa${estado.dominio ? ` (@${estado.dominio})` : ''} e a mesma senha do webmail. É a mesma conexão do portal: conectou aqui, vale lá também.`}
            </Texto>
          </Cartao>
          <Campo
            rotulo="E-mail institucional"
            icone="at"
            placeholder={estado.dominio ? `nome@${estado.dominio}` : 'nome@empresa.com.br'}
            value={emailDigitado}
            onChangeText={setEmail}
            autoCapitalize="none"
            autoCorrect={false}
            keyboardType="email-address"
            textContentType="username"
          />
          <Campo rotulo="Senha do e-mail" icone="lock-closed-outline" senha value={senha} onChangeText={setSenha} textContentType="password" onSubmitEditing={entrar} returnKeyType="go" />
          {conectar.isError ? (
            <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center', padding: 12, borderRadius: 12, backgroundColor: comAlfa(corEstado.perigo, 0.1) }}>
              <Icone nome="alert-circle" tamanho={18} cor={corEstado.perigo} />
              <Texto variante="legenda" tom="perigo" className="flex-1">
                {mensagemDoErro(conectar.error)}
              </Texto>
            </View>
          ) : null}
          <Botao titulo="Conectar" icone="log-in-outline" tamanho="lg" carregando={conectar.isPending} desativado={!emailDigitado.trim() || !senha} onPress={entrar} />
          <View style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start' }}>
            <Icone nome="shield-checkmark-outline" tamanho={16} cor={cores.texto3} />
            <Texto variante="legenda" tom="fraco" className="flex-1">
              A senha fica guardada cifrada no portal e nunca aparece na tela. Confira a senha antes de tentar de novo: várias senhas erradas fazem o servidor bloquear o e-mail do portal por alguns minutos.
            </Texto>
          </View>
        </View>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

// ── Corpo da mensagem ───────────────────────────────────────────────────────

/** Link tocado dentro do e-mail: mailto vira "escrever", telefone vai para o sistema, site abre dentro do app. */
export function abrirLinkDoEmail(url: string) {
  if (/^mailto:/i.test(url)) {
    const [endereco, consulta = ''] = url.replace(/^mailto:/i, '').split('?');
    const assunto = new URLSearchParams(consulta).get('subject') ?? '';
    irParaEscrever({ para: decodeURIComponent(endereco), assunto });
    return;
  }
  if (/^(tel|sms|whatsapp):/i.test(url)) {
    void Linking.openURL(url).catch(() => undefined);
    return;
  }
  if (/^https?:\/\//i.test(url)) void abrirNoPortal(url, 'Link do e-mail');
}

/**
 * O documento da web (já limpo, com CSP sem script) numa WebView SEM JavaScript: nada do
 * e-mail roda. Toque em link não navega aqui dentro: vai para abrirLinkDoEmail.
 */
export function DocumentoEmail({ html }: { html: string }) {
  const ultimo = useRef({ url: '', quando: 0 });
  const tocar = (url: string) => {
    const agora = Date.now();
    if (ultimo.current.url === url && agora - ultimo.current.quando < 1500) return; // iOS avisa duas vezes
    ultimo.current = { url, quando: agora };
    abrirLinkDoEmail(url);
  };
  return (
    <Web
      source={{ html }}
      originWhitelist={['*']}
      javaScriptEnabled={false}
      domStorageEnabled={false}
      setSupportMultipleWindows={false}
      allowFileAccess={false}
      allowsLinkPreview={false}
      // Lista, não texto: na arquitetura nova do Android dataDetectorTypes="none" (texto) derrubava o
      // app (SIGSEGV em RawValue::castValue<vector<string>> ao ler a prop) — era o "fecha ao abrir e-mail".
      dataDetectorTypes={['none']}
      style={{ flex: 1, backgroundColor: '#FFFFFF' }}
      onShouldStartLoadWithRequest={(req) => {
        if (/^(about:|data:)/i.test(req.url)) return true;
        tocar(req.url);
        return false;
      }}
      onOpenWindow={(e) => tocar(e.nativeEvent.targetUrl)}
    />
  );
}

// ── Escolher pasta ──────────────────────────────────────────────────────────

export function EscolherPasta({
  visivel,
  titulo,
  pastas,
  atual,
  aoEscolher,
  aoFechar,
}: {
  visivel: boolean;
  titulo: string;
  pastas: Pasta[];
  atual?: string;
  aoEscolher: (p: Pasta) => void;
  aoFechar: () => void;
}) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={visivel} transparent animationType="slide" onRequestClose={aoFechar}>
      <Pressionavel onPress={aoFechar} escala={1} style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.4)' }} accessibilityLabel="Fechar">
        <View />
      </Pressionavel>
      <View style={{ maxHeight: '70%', backgroundColor: cores.superficie, borderTopLeftRadius: 24, borderTopRightRadius: 24, paddingTop: 18, paddingBottom: Math.max(insets.bottom, 16) }}>
        <Texto variante="titulo3" style={{ paddingHorizontal: 20, paddingBottom: 10 }}>
          {titulo}
        </Texto>
        <ScrollView>
          {pastas.map((p) => (
            <Pressionavel
              key={p.id}
              onPress={() => aoEscolher(p)}
              disabled={p.id === atual}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 14, paddingHorizontal: 20, paddingLeft: 20 + p.nivel * 16, opacity: p.id === atual ? 0.4 : 1 }}>
              <Icone nome={ICONE_PAPEL[p.papel] ?? 'folder-outline'} tamanho={20} cor={marca[500]} />
              <Texto variante="corpo" className="flex-1" numberOfLines={1}>
                {p.nome}
              </Texto>
              {p.nao_lidas ? (
                <Texto variante="legenda" tom="marca">
                  {p.nao_lidas}
                </Texto>
              ) : null}
            </Pressionavel>
          ))}
        </ScrollView>
      </View>
    </Modal>
  );
}

/** Linha "De / Para / Cc" do cabeçalho da mensagem. */
export function LinhaEnderecos({ rotulo, lista }: { rotulo: string; lista: Endereco[] }) {
  if (!lista?.length) return null;
  return (
    <View style={{ flexDirection: 'row', gap: 6 }}>
      <Texto variante="legenda" tom="fraco" style={{ width: 34 }}>
        {rotulo}
      </Texto>
      <Texto variante="legenda" tom="suave" className="flex-1" selectable>
        {lista.map((e) => (e.nome ? `${e.nome} <${e.email}>` : e.email)).join(', ')}
      </Texto>
    </View>
  );
}
