/**
 * Peças da gestão de checklists: datas (campo e calendário de várias datas), pedido de motivo,
 * confirmação, filtro "Todos" sobre o Seletor e a exportação do CSV para o compartilhar.
 */
import { File, Paths } from 'expo-file-system';
import { router, type Href } from 'expo-router';
import * as Sharing from 'expo-sharing';
import { useState } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, StyleSheet, View } from 'react-native';
import Animated, { FadeIn, FadeOut } from 'react-native-reanimated';

import { Botao, Campo, Chip, Icone, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, fontes, marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { comAlfa } from '@/utils/formatar';

import { COR_CHECKLIST, diaLocal, isoDoDia, somarDias } from './pecas';

export function ir(pathname: string, params?: Record<string, string>) {
  router.push({ pathname, params } as unknown as Href);
}

/** Pergunta antes de algo que não volta (no navegador de teste, o Alert não tem botões: segue direto). */
export function confirmar(titulo: string, texto: string, botao: string, acao: () => void, destrutivo = false) {
  if (Platform.OS === 'web') return acao();
  Alert.alert(titulo, texto, [
    { text: 'Cancelar', style: 'cancel' },
    { text: botao, style: destrutivo ? 'destructive' : 'default', onPress: acao },
  ]);
}

export function avisar(titulo: string, texto: string) {
  if (Platform.OS === 'web') return;
  Alert.alert(titulo, texto);
}

// ── Datas ────────────────────────────────────────────────────────────────

/** 'AAAA-MM-DD' → 'DD/MM/AAAA'. */
export function dataBr(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return a && m && d ? `${d}/${m}/${a}` : '';
}

/** 'DD/MM/AAAA' → 'AAAA-MM-DD' (ou '' se incompleta/inválida). */
export function isoDeBr(br: string) {
  const m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(br.trim());
  if (!m) return '';
  const iso = `${m[3]}-${m[2]}-${m[1]}`;
  return isoDoDia(diaLocal(iso)) === iso ? iso : '';
}

function mascara(v: string) {
  const n = v.replace(/\D/g, '').slice(0, 8);
  if (n.length <= 2) return n;
  if (n.length <= 4) return `${n.slice(0, 2)}/${n.slice(2)}`;
  return `${n.slice(0, 2)}/${n.slice(2, 4)}/${n.slice(4)}`;
}

/** Campo de data com máscara; guarda ISO por fora. */
export function CampoData({ rotulo, iso, aoMudar, erro }: { rotulo: string; iso: string; aoMudar: (iso: string) => void; erro?: string | null }) {
  const [texto, setTexto] = useState(dataBr(iso));
  const [ultimo, setUltimo] = useState(iso);
  if (iso !== ultimo) {
    setUltimo(iso);
    setTexto(dataBr(iso));
  }
  return (
    <Campo
      rotulo={rotulo}
      icone="calendar-outline"
      placeholder="DD/MM/AAAA"
      keyboardType="number-pad"
      maxLength={10}
      value={texto}
      erro={erro}
      onChangeText={(v) => {
        const t = mascara(v);
        setTexto(t);
        const novo = isoDeBr(t);
        setUltimo(novo);
        aoMudar(novo);
      }}
    />
  );
}

const SEMANA = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'];

/** Calendário do mês para marcar várias datas (as "Datas personalizadas" da web). */
export function CalendarioDatas({ datas, aoMudar, minimo }: { datas: string[]; aoMudar: (datas: string[]) => void; minimo?: string }) {
  const cores = useCores();
  const hoje = isoDoDia(new Date());
  const [mes, setMes] = useState(() => `${hoje.slice(0, 7)}-01`);
  const primeiro = diaLocal(mes);
  const vazios = primeiro.getDay();
  const ultimoDia = new Date(primeiro.getFullYear(), primeiro.getMonth() + 1, 0).getDate();
  const marcadas = new Set(datas);
  const celulas: (string | null)[] = [...Array<null>(vazios).fill(null), ...Array.from({ length: ultimoDia }, (_, i) => somarDias(mes, i))];
  const titulo = primeiro.toLocaleDateString('pt-BR', { month: 'long', year: 'numeric' });

  function trocarMes(delta: number) {
    const d = new Date(primeiro.getFullYear(), primeiro.getMonth() + delta, 1);
    setMes(isoDoDia(d));
  }

  function alternar(iso: string) {
    const novo = new Set(marcadas);
    if (novo.has(iso)) novo.delete(iso);
    else novo.add(iso);
    aoMudar([...novo].sort());
  }

  return (
    <View className="gap-2">
      <View className="flex-row items-center">
        <Pressionavel onPress={() => trocarMes(-1)} accessibilityLabel="Mês anterior" style={{ padding: 8 }}>
          <Icone nome="chevron-back" tamanho={20} cor={cores.texto2} />
        </Pressionavel>
        <Texto variante="corpoForte" className="flex-1 text-center" style={{ textTransform: 'capitalize' }}>
          {titulo}
        </Texto>
        <Pressionavel onPress={() => trocarMes(1)} accessibilityLabel="Próximo mês" style={{ padding: 8 }}>
          <Icone nome="chevron-forward" tamanho={20} cor={cores.texto2} />
        </Pressionavel>
      </View>
      <View className="flex-row">
        {SEMANA.map((d, i) => (
          <Texto key={i} variante="legenda" tom="fraco" className="text-center" style={{ width: `${100 / 7}%` }}>
            {d}
          </Texto>
        ))}
      </View>
      <View className="flex-row flex-wrap">
        {celulas.map((iso, i) => {
          if (!iso) return <View key={`v${i}`} style={{ width: `${100 / 7}%`, height: 42 }} />;
          const ativo = marcadas.has(iso);
          const bloqueado = !!minimo && iso < minimo;
          return (
            <View key={iso} style={{ width: `${100 / 7}%`, height: 42, padding: 3 }}>
              <Pressionavel
                vibrar
                disabled={bloqueado}
                onPress={() => alternar(iso)}
                accessibilityLabel={`${dataBr(iso)}${ativo ? ', marcada' : ''}`}
                accessibilityState={{ selected: ativo, disabled: bloqueado }}
                style={{
                  flex: 1,
                  borderRadius: raios.sm,
                  alignItems: 'center',
                  justifyContent: 'center',
                  backgroundColor: ativo ? COR_CHECKLIST : iso === hoje ? comAlfa(COR_CHECKLIST, 0.12) : 'transparent',
                  opacity: bloqueado ? 0.35 : 1,
                }}>
                <Texto variante="legenda" style={{ color: ativo ? '#FFFFFF' : cores.texto, fontFamily: ativo ? fontes.negrito : fontes.media }}>
                  {String(Number(iso.slice(8, 10)))}
                </Texto>
              </Pressionavel>
            </View>
          );
        })}
      </View>
      <Texto variante="legenda" tom="suave">
        {datas.length ? `${datas.length} data${datas.length > 1 ? 's' : ''} marcada${datas.length > 1 ? 's' : ''}` : 'Toque nos dias para marcar.'}
      </Texto>
    </View>
  );
}

// ── Motivo (reprovar) ────────────────────────────────────────────────────

/** Janela com um campo de texto (motivo da reprovação). `aberto` controla; `aoConfirmar` recebe o texto. */
export function PedirTexto({
  aberto,
  titulo,
  texto,
  rotulo = 'Motivo',
  botao,
  obrigatorio = false,
  carregando = false,
  aoFechar,
  aoConfirmar,
}: {
  aberto: boolean;
  titulo: string;
  texto?: string;
  rotulo?: string;
  botao: string;
  obrigatorio?: boolean;
  carregando?: boolean;
  aoFechar: () => void;
  aoConfirmar: (texto: string) => void;
}) {
  const cores = useCores();
  const [valor, setValor] = useState('');
  return (
    <Modal visible={aberto} transparent animationType="none" onRequestClose={aoFechar} statusBarTranslucent>
      {aberto ? (
        <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, justifyContent: 'center', padding: 20 }}>
          <Animated.View entering={FadeIn.duration(180)} exiting={FadeOut.duration(150)} style={[StyleSheet.absoluteFill, { backgroundColor: 'rgba(0,0,0,0.45)' }]}>
            <Pressable style={{ flex: 1 }} onPress={aoFechar} accessibilityLabel="Fechar" />
          </Animated.View>
          <View style={{ backgroundColor: cores.fundo, borderRadius: raios.xl, padding: 20, gap: 14 }}>
            <Texto variante="titulo3">{titulo}</Texto>
            {texto ? (
              <Texto variante="legenda" tom="suave">
                {texto}
              </Texto>
            ) : null}
            <Campo rotulo={rotulo} value={valor} onChangeText={setValor} multiline placeholder={obrigatorio ? 'Obrigatório' : 'Opcional'} />
            <View className="flex-row gap-3">
              <View className="flex-1">
                <Botao titulo="Cancelar" variante="secundario" onPress={aoFechar} />
              </View>
              <View className="flex-1">
                <Botao
                  titulo={botao}
                  variante="perigo"
                  carregando={carregando}
                  desativado={obrigatorio && !valor.trim()}
                  onPress={() => {
                    aoConfirmar(valor.trim());
                    setValor('');
                  }}
                />
              </View>
            </View>
          </View>
        </KeyboardAvoidingView>
      ) : null}
    </Modal>
  );
}

// ── Filtros ──────────────────────────────────────────────────────────────

/** Seletor com "Todos" no topo (id 0 = sem filtro). */
export function FiltroLista({
  rotulo,
  itens,
  valor,
  aoEscolher,
  todos = 'Todos',
}: {
  rotulo: string;
  itens: { id: number; nome: string }[] | undefined;
  valor: number | null;
  aoEscolher: (id: number | null) => void;
  todos?: string;
}) {
  return (
    <Seletor
      rotulo={rotulo}
      placeholder={todos}
      itens={[{ id: 0, nome: todos }, ...(itens ?? [])]}
      valor={valor ?? 0}
      aoEscolher={(id) => aoEscolher(id || null)}
      carregando={!itens}
    />
  );
}

/** Pílulas de escolha única a partir de opções {valor, rotulo}. */
export function Pilulas<T extends string>({ opcoes, valor, aoEscolher }: { opcoes: { valor: T; rotulo: string }[]; valor: T; aoEscolher: (v: T) => void }) {
  return (
    <View className="flex-row flex-wrap gap-2">
      {opcoes.map((o) => (
        <Chip key={o.valor || 'todos'} rotulo={o.rotulo} ativo={o.valor === valor} onPress={() => aoEscolher(o.valor)} />
      ))}
    </View>
  );
}

/** Caixa de seleção (marcar várias). */
export function Marcador({ marcado, aoMudar, rotulo }: { marcado: boolean; aoMudar: () => void; rotulo: string }) {
  const cores = useCores();
  return (
    <Pressionavel
      vibrar
      onPress={aoMudar}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: marcado }}
      accessibilityLabel={rotulo}
      style={{
        width: 26,
        height: 26,
        borderRadius: 8,
        borderWidth: 1.5,
        borderColor: marcado ? marca[500] : cores.borda,
        backgroundColor: marcado ? marca[500] : cores.superficie,
        alignItems: 'center',
        justifyContent: 'center',
      }}>
      {marcado ? <Icone nome="checkmark" tamanho={17} cor="#FFFFFF" /> : null}
    </Pressionavel>
  );
}

/** Mensagem do servidor depois de uma ação, em faixa colorida. */
export function Resultado({ texto, erro }: { texto: string; erro?: boolean }) {
  const cor = erro ? estado.perigo : estado.sucesso;
  return (
    <Animated.View entering={FadeIn} className="flex-row items-start gap-2 rounded-md px-3 py-2.5" style={{ backgroundColor: comAlfa(cor, 0.12) }}>
      <Icone nome={erro ? 'alert-circle' : 'checkmark-circle'} tamanho={18} cor={cor} />
      <Texto variante="legenda" className="flex-1" style={{ color: cor, fontFamily: fontes.seminegrito }}>
        {texto}
      </Texto>
    </Animated.View>
  );
}

// ── Exportar ─────────────────────────────────────────────────────────────

/** Grava o CSV no cache do app e abre o compartilhar do aparelho (salvar, mandar por WhatsApp…). */
export async function compartilharCsv(conteudo: string, nome: string) {
  const arquivo = new File(Paths.cache, nome.replace(/[^\w.\- ]+/g, '_'));
  if (arquivo.exists) arquivo.delete();
  arquivo.create();
  arquivo.write(conteudo);
  if (!(await Sharing.isAvailableAsync())) throw new Error('Este aparelho não tem como compartilhar arquivos.');
  await Sharing.shareAsync(arquivo.uri, { mimeType: 'text/csv', dialogTitle: 'Exportação de checklists', UTI: 'public.comma-separated-values-text' });
}
