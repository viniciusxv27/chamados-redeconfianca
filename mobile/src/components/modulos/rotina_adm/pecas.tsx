/** Peças do módulo Rotina ADM: cores, datas sem fuso, barra, atalho, folha de baixo, escolha de loja/pessoa. */
import * as Haptics from 'expo-haptics';
import { router, type Href } from 'expo-router';
import type { ReactNode } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Cartao, Chip, EstadoVazio, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { Seletor } from '@/components/ui/seletor';
import { estado, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import type { Categoria, LinhaChecklist, Opcao, Tom } from '@/services/modulos/rotina_adm';
import { comAlfa } from '@/utils/formatar';

export const COR_ROTINA = '#7C3AED';
export const COR_TEAL = '#0D9488';

export const COR_TOM: Record<Tom, string> = {
  verde: estado.sucesso,
  amarelo: estado.alerta,
  vermelho: estado.perigo,
  azul: estado.info,
  cinza: '#6B7280',
};

export const ICONE_CATEGORIA: Record<Categoria, NomeIcone> = {
  SMARTPHONES: 'phone-portrait-outline',
  ELETRONICOS: 'headset-outline',
  SIMCARD: 'card-outline',
  PELICULAS: 'shield-outline',
};

export const COR_CATEGORIA: Record<Categoria, string> = {
  SMARTPHONES: '#F97316',
  ELETRONICOS: estado.sucesso,
  SIMCARD: estado.info,
  PELICULAS: '#6B7280',
};

/** Abre uma tela do módulo (rotas novas ainda fora dos tipos gerados do expo-router). */
export function ir(pathname: string, params?: Record<string, string | number | null | undefined>) {
  const limpos = Object.fromEntries(Object.entries(params ?? {}).filter(([, v]) => v !== null && v !== undefined && v !== '').map(([k, v]) => [k, String(v)]));
  router.push({ pathname, params: limpos } as unknown as Href);
}

/** Parâmetro de rota numérico (ou null). */
export function numero(valor: string | string[] | undefined) {
  const n = Number(Array.isArray(valor) ? valor[0] : valor);
  return Number.isFinite(n) && n > 0 ? n : null;
}

export function texto(valor: string | string[] | undefined) {
  return (Array.isArray(valor) ? valor[0] : valor) || null;
}

/** 'AAAA-MM-DD' → Date local (new Date('AAAA-MM-DD') seria UTC e escorregaria um dia). */
export function diaLocal(iso: string) {
  const [a, m, d] = iso.slice(0, 10).split('-').map(Number);
  return new Date(a, (m || 1) - 1, d || 1);
}

export function isoDoDia(d: Date) {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** '17/11' a partir de data ('AAAA-MM-DD') ou data e hora ISO. */
export function dataCurta(iso: string | null | undefined) {
  if (!iso) return '';
  const d = iso.length > 10 ? new Date(iso) : diaLocal(iso);
  return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
}

/** '17/11 14:05'. */
export function dataHoraCurta(iso: string | null | undefined) {
  if (!iso) return '';
  const d = new Date(iso);
  return `${d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' })} ${d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' })}`;
}

export function plural(n: number, um: string, varios: string) {
  return `${n} ${n === 1 ? um : varios}`;
}

/** Mostra o erro da API num alerta (mesmas mensagens da web). */
export function avisarErro(erro: unknown, titulo = 'Não deu certo') {
  void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Error);
  Alert.alert(titulo, mensagemDoErro(erro));
}

export function avisarOk(mensagem: string, titulo = 'Pronto') {
  void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
  if (mensagem) Alert.alert(titulo, mensagem);
}

export function BarraProgresso({ valor, cor = COR_ROTINA, altura = 6 }: { valor: number; cor?: string; altura?: number }) {
  const cores = useCores();
  const pct = Math.max(0, Math.min(100, valor));
  return (
    <View style={{ height: altura, borderRadius: altura, backgroundColor: cores.superficie3, overflow: 'hidden' }}>
      <View style={{ width: `${pct}%`, height: '100%', borderRadius: altura, backgroundColor: cor }} />
    </View>
  );
}

/** Quadradinho com ícone colorido. */
export function IconeRedondo({ icone, cor, tamanho = 40 }: { icone: NomeIcone; cor: string; tamanho?: number }) {
  return (
    <View style={{ width: tamanho, height: tamanho, borderRadius: tamanho * 0.3, backgroundColor: comAlfa(cor, 0.13), alignItems: 'center', justifyContent: 'center' }}>
      <Icone nome={icone} tamanho={tamanho * 0.5} cor={cor} />
    </View>
  );
}

/** Atalho em lista (ícone + título + detalhe + contador). */
export function Atalho({ icone, titulo, detalhe, cor = COR_ROTINA, contador, onPress }: { icone: NomeIcone; titulo: string; detalhe?: string; cor?: string; contador?: number; onPress: () => void }) {
  const cores = useCores();
  return (
    <Cartao onPress={onPress} acessibilidade={titulo} style={{ padding: 14, flexDirection: 'row', alignItems: 'center', gap: 12 }}>
      <IconeRedondo icone={icone} cor={cor} />
      <View className="flex-1 gap-0.5">
        <Texto variante="corpoForte" numberOfLines={1}>
          {titulo}
        </Texto>
        {detalhe ? (
          <Texto variante="legenda" tom="suave" numberOfLines={2}>
            {detalhe}
          </Texto>
        ) : null}
      </View>
      {contador ? (
        <View style={{ minWidth: 24, height: 24, borderRadius: 12, paddingHorizontal: 7, backgroundColor: cor, alignItems: 'center', justifyContent: 'center' }}>
          <Texto variante="rotulo" tom="branco">
            {String(contador)}
          </Texto>
        </View>
      ) : null}
      <Icone nome="chevron-forward" tamanho={18} cor={cores.texto3} />
    </Cartao>
  );
}

/** Título de seção (rótulo pequeno em caixa alta) com ação opcional à direita. */
export function TituloSecao({ titulo, direita }: { titulo: string; direita?: ReactNode }) {
  return (
    <View className="flex-row items-center justify-between gap-3">
      <Texto variante="rotulo" tom="fraco">
        {titulo}
      </Texto>
      {direita}
    </View>
  );
}

/** Aviso em faixa (cor do tom). */
export function Faixa({ icone, texto: conteudo, cor = estado.info, onPress }: { icone: NomeIcone; texto: string; cor?: string; onPress?: () => void }) {
  const corpo = (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, padding: 14, borderRadius: raios.md, backgroundColor: comAlfa(cor, 0.1), borderWidth: 1, borderColor: comAlfa(cor, 0.35) }}>
      <Icone nome={icone} tamanho={20} cor={cor} />
      <Texto variante="legenda" className="flex-1" style={{ color: cor }}>
        {conteudo}
      </Texto>
      {onPress ? <Icone nome="chevron-forward" tamanho={18} cor={cor} /> : null}
    </View>
  );
  return onPress ? (
    <Pressionavel onPress={onPress} accessibilityRole="button" accessibilityLabel={conteudo}>
      {corpo}
    </Pressionavel>
  ) : (
    corpo
  );
}

/** Folha que sobe de baixo (formulários curtos). */
export function Folha({ aberta, titulo, aoFechar, children }: { aberta: boolean; titulo: string; aoFechar: () => void; children: ReactNode }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  return (
    <Modal visible={aberta} transparent animationType="slide" onRequestClose={aoFechar} statusBarTranslucent>
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <Pressable style={{ flex: 1, backgroundColor: 'rgba(0,0,0,0.45)' }} onPress={aoFechar} accessibilityLabel="Fechar" />
        <View style={{ maxHeight: '88%', backgroundColor: cores.fundo, borderTopLeftRadius: raios['2xl'], borderTopRightRadius: raios['2xl'], paddingBottom: insets.bottom + 12 }}>
          <View style={{ alignSelf: 'center', width: 40, height: 5, borderRadius: 3, backgroundColor: cores.borda, marginTop: 10 }} />
          <Texto variante="titulo3" style={{ paddingHorizontal: 20, paddingTop: 14, paddingBottom: 6 }}>
            {titulo}
          </Texto>
          <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={{ paddingHorizontal: 20, paddingTop: 8, paddingBottom: 12, gap: 14 }}>
            {children}
          </ScrollView>
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Escolha de uma opção entre poucas (chips). */
export function Escolhas({ opcoes, valor, aoMudar }: { opcoes: Opcao[]; valor: string; aoMudar: (v: string) => void }) {
  return (
    <View className="flex-row flex-wrap gap-2">
      {opcoes.map((o) => (
        <Chip key={o.valor} rotulo={o.nome} ativo={valor === o.valor} onPress={() => aoMudar(o.valor)} />
      ))}
    </View>
  );
}

/** Seletor de loja (Gestor/SUPERADMIN escolhem a loja, como o ?loja= da web). */
export function SeletorLoja({ lojas, valor, aoEscolher }: { lojas: { id: number; nome: string }[]; valor: number | null; aoEscolher: (id: number) => void }) {
  if (!lojas.length) return null;
  return <Seletor rotulo="Loja" placeholder="Escolha a loja" itens={lojas.map((l) => ({ id: l.id, nome: l.nome }))} valor={valor} aoEscolher={aoEscolher} />;
}

/** Detalhe de um item do check-list: "feito às 09:12 por Ana", "até 10:00", "atrasado". */
export function detalheDoItem(l: LinhaChecklist) {
  if (l.feito) return `Feito às ${l.feito_em ?? ''}${l.feito_por ? ` · ${l.feito_por}` : ''}`;
  if (l.horario) return `até ${l.horario}${l.atrasado ? ' · atrasado' : ''}`;
  return l.atrasado ? 'atrasado' : '';
}

/** Linha do check-list com o círculo de marcar. */
export function LinhaCheck({
  titulo,
  feito,
  detalhe,
  atrasado,
  podeMarcar,
  carregando,
  aoMarcar,
}: {
  titulo: string;
  feito: boolean;
  detalhe: string;
  atrasado: boolean;
  podeMarcar: boolean;
  carregando?: boolean;
  aoMarcar: () => void;
}) {
  const cores = useCores();
  const cor = feito ? estado.sucesso : atrasado ? estado.perigo : cores.texto3;
  return (
    <Pressionavel
      onPress={podeMarcar && !carregando ? aoMarcar : undefined}
      disabled={!podeMarcar || carregando}
      vibrar
      accessibilityRole="checkbox"
      accessibilityState={{ checked: feito, disabled: !podeMarcar }}
      accessibilityLabel={titulo}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 12 }}>
      <Icone nome={feito ? 'checkmark-circle' : 'ellipse-outline'} tamanho={26} cor={cor} />
      <View className="flex-1 gap-0.5">
        <Texto variante="corpo" style={feito ? { textDecorationLine: 'line-through', color: cores.texto2 } : undefined}>
          {titulo}
        </Texto>
        {detalhe ? (
          <Texto variante="legenda" style={{ color: atrasado && !feito ? estado.perigo : cores.texto3 }}>
            {detalhe}
          </Texto>
        ) : null}
      </View>
    </Pressionavel>
  );
}

/** Números lado a lado dentro de um cartão (placar curto). */
export function Mini({ itens }: { itens: { rotulo: string; valor: string | number; cor?: string }[] }) {
  const cores = useCores();
  return (
    <View className="flex-row" style={{ gap: 8 }}>
      {itens.map((i) => (
        <View key={i.rotulo} style={{ flex: 1, padding: 10, borderRadius: raios.md, backgroundColor: i.cor ? comAlfa(i.cor, 0.1) : cores.superficie2, gap: 2 }}>
          <Texto variante="titulo3" style={{ color: i.cor ?? cores.texto, fontVariant: ['tabular-nums'] }}>
            {String(i.valor)}
          </Texto>
          <Texto variante="legenda" tom="suave" numberOfLines={2} style={{ fontSize: 11, lineHeight: 14 }}>
            {i.rotulo}
          </Texto>
        </View>
      ))}
    </View>
  );
}

/** A parte da loja (Proteção LVUT, CheckLojas…) quando o Guardião não tem loja no setor principal. */
export function EstadoVazioLoja() {
  return <EstadoVazio icone="storefront-outline" titulo="Sem loja" texto="A Proteção LVUT é da loja do Guardião (setor principal)." />;
}
