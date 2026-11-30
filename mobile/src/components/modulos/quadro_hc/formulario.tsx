/** Peças de formulário do Quadro de HC: data com máscara, interruptor, item marcável, folha e baixar a planilha. */
import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';
import type { ReactNode } from 'react';
import { Alert, KeyboardAvoidingView, Modal, Platform, Pressable, Switch, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Campo, Chip, Icone, Pressionavel, Texto } from '@/components/ui';
import { marca, raios } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { type FiltroQuadro, quadroHC } from '@/services/modulos/quadro_hc';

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

export function dataDoIso(iso: string | null | undefined) {
  if (!iso) return '';
  const [a, m, d] = iso.slice(0, 10).split('-');
  return `${d}/${m}/${a}`;
}

function somarDias(iso: string, dias: number) {
  const [a, m, d] = iso.split('-').map(Number);
  const data = new Date(a!, m! - 1, d! + dias);
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, '0')}-${String(data.getDate()).padStart(2, '0')}`;
}

export function CampoData({ rotulo, valor, aoMudar, hoje, erro }: { rotulo: string; valor: string; aoMudar: (v: string) => void; hoje: string; erro?: string | null }) {
  const atalhos = [
    { rotulo: 'Hoje', iso: hoje },
    { rotulo: 'Amanhã', iso: somarDias(hoje, 1) },
    { rotulo: 'Em 7 dias', iso: somarDias(hoje, 7) },
  ];
  return (
    <View className="gap-2">
      <Campo rotulo={rotulo} icone="calendar-outline" placeholder="DD/MM/AAAA" keyboardType="number-pad" maxLength={10} value={valor} onChangeText={(v) => aoMudar(mascaraData(v))} erro={erro} />
      <View className="flex-row flex-wrap gap-2">
        {atalhos.map((a) => (
          <Chip key={a.rotulo} rotulo={a.rotulo} ativo={isoDaData(valor) === a.iso} onPress={() => aoMudar(dataDoIso(a.iso))} />
        ))}
      </View>
    </View>
  );
}

export function Interruptor({ rotulo, ajuda, valor, aoMudar }: { rotulo: string; ajuda?: string; valor: boolean; aoMudar: (v: boolean) => void }) {
  const cores = useCores();
  return (
    <View className="flex-row items-center gap-3">
      <View className="flex-1">
        <Texto variante="corpoForte">{rotulo}</Texto>
        {ajuda ? (
          <Texto variante="legenda" tom="fraco">
            {ajuda}
          </Texto>
        ) : null}
      </View>
      <Switch value={valor} onValueChange={aoMudar} trackColor={{ true: marca[500], false: cores.superficie3 }} thumbColor="#FFFFFF" accessibilityLabel={rotulo} />
    </View>
  );
}

/** Linha com caixa de marcar (os checkboxes da prévia da importação). */
export function Marcavel({ marcado, aoMudar, children, rotulo }: { marcado: boolean; aoMudar: (v: boolean) => void; children: ReactNode; rotulo: string }) {
  const cores = useCores();
  return (
    <Pressionavel
      onPress={() => aoMudar(!marcado)}
      accessibilityRole="checkbox"
      accessibilityState={{ checked: marcado }}
      accessibilityLabel={rotulo}
      escala={0.99}
      style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start', paddingVertical: 6 }}>
      <View
        style={{
          width: 22,
          height: 22,
          borderRadius: 6,
          marginTop: 1,
          borderWidth: 2,
          borderColor: marcado ? marca[500] : cores.borda,
          backgroundColor: marcado ? marca[500] : 'transparent',
          alignItems: 'center',
          justifyContent: 'center',
        }}>
        {marcado ? <Icone nome="checkmark" tamanho={15} cor="#FFFFFF" /> : null}
      </View>
      <View className="flex-1">{children}</View>
    </Pressionavel>
  );
}

/** Folha que sobe de baixo (observação, vaga, meta). */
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
          {children}
        </View>
      </KeyboardAvoidingView>
    </Modal>
  );
}

/** Baixa a planilha .xlsx do quadro (link assinado de 5 min) e abre o compartilhar do celular. Nada vai ao navegador. */
export async function exportarPlanilha(filtro: FiltroQuadro) {
  if (Platform.OS === 'web') {
    Alert.alert('Exportar', 'Baixar a planilha funciona no app do celular.');
    return;
  }
  try {
    if (!(await Sharing.isAvailableAsync())) {
      Alert.alert('Não deu para exportar', 'Este aparelho não tem como compartilhar o arquivo.');
      return;
    }
    const { url, nome } = await quadroHC.linkExportacao(filtro);
    const destino = new File(Paths.cache, nome.replace(/[^\w.\- ]+/g, '_') || 'quadro-hc.xlsx');
    if (destino.exists) destino.delete();
    const local = await File.downloadFileAsync(url, destino);
    await Sharing.shareAsync(local.uri, {
      mimeType: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
      UTI: 'org.openxmlformats.spreadsheetml.sheet',
      dialogTitle: 'Planilha do Quadro de HC',
    });
  } catch (e) {
    Alert.alert('Não deu para exportar', mensagemDoErro(e));
  }
}
