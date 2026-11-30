/** Peças do Assistente: as bolhas da conversa, a caixa de escrever e os cartões da orientação. */
import { useState } from 'react';
import { ActivityIndicator, Platform, TextInput, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { Cartao, Icone, type NomeIcone, Pressionavel, Texto } from '@/components/ui';
import { TextoFormatado } from '@/components/ui/texto-formatado';
import { estado, fontes, marca } from '@/constants/theme';
import { useCores } from '@/providers/tema';
import type { CartaoOrientacao, RespostaColaborador } from '@/services/modulos/assistente';
import { comAlfa } from '@/utils/formatar';
import { abrirNoPortal } from '@/utils/links';

export function Bolha({ papel, texto, erro }: { papel: 'user' | 'assistant'; texto: string; erro?: boolean }) {
  const cores = useCores();
  const minha = papel === 'user';
  return (
    <View style={{ flexDirection: 'row', justifyContent: minha ? 'flex-end' : 'flex-start' }}>
      <View
        style={{
          maxWidth: '88%',
          borderRadius: 18,
          borderBottomRightRadius: minha ? 6 : 18,
          borderBottomLeftRadius: minha ? 18 : 6,
          paddingHorizontal: 14,
          paddingVertical: 10,
          backgroundColor: erro ? comAlfa(estado.perigo, 0.1) : minha ? marca[500] : cores.superficie,
          borderWidth: minha ? 0 : 1,
          borderColor: erro ? comAlfa(estado.perigo, 0.3) : cores.borda,
        }}>
        {minha ? (
          <Texto variante="corpo" tom="branco" selectable>
            {texto}
          </Texto>
        ) : erro ? (
          <Texto variante="corpo" tom="perigo">
            {texto}
          </Texto>
        ) : (
          <TextoFormatado texto={texto} selectable />
        )}
      </View>
    </View>
  );
}

/** "Consultando o ponto…" enquanto ele trabalha. */
export function Trabalhando({ texto }: { texto: string }) {
  const cores = useCores();
  return (
    <Animated.View entering={FadeIn} style={{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingHorizontal: 6 }}>
      <ActivityIndicator size="small" color={marca[500]} />
      <Texto variante="legenda" style={{ color: cores.texto2 }}>
        {texto}…
      </Texto>
    </Animated.View>
  );
}

export function Compositor({ ocupado, desativado, placeholder, aoEnviar }: { ocupado: boolean; desativado?: boolean; placeholder: string; aoEnviar: (texto: string) => void }) {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [texto, setTexto] = useState('');
  const pronto = !!texto.trim() && !ocupado && !desativado;

  function enviar() {
    if (!pronto) return;
    aoEnviar(texto.trim());
    setTexto('');
  }

  return (
    <View style={{ borderTopWidth: 1, borderTopColor: cores.borda, backgroundColor: cores.superficie, paddingHorizontal: 12, paddingTop: 10, paddingBottom: Math.max(insets.bottom, 10) }}>
      <View className="flex-row items-end gap-2">
        <TextInput
          value={texto}
          onChangeText={setTexto}
          placeholder={placeholder}
          placeholderTextColor={cores.texto3}
          multiline
          editable={!desativado}
          maxLength={4000}
          selectionColor={marca[500]}
          accessibilityLabel="Mensagem"
          style={{ flex: 1, maxHeight: 120, minHeight: 44, borderRadius: 22, paddingHorizontal: 16, paddingTop: 12, paddingBottom: 12, backgroundColor: cores.superficie2, color: cores.texto, fontFamily: fontes.media, fontSize: 15, ...(Platform.OS === 'web' ? { outlineWidth: 0 } : null) }}
        />
        <Pressionavel
          onPress={enviar}
          disabled={!pronto}
          escala={0.88}
          accessibilityLabel="Enviar"
          style={{ width: 44, height: 44, borderRadius: 22, backgroundColor: pronto ? marca[500] : cores.superficie3, alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={ocupado ? 'hourglass-outline' : 'send'} tamanho={19} cor={pronto ? '#fff' : cores.texto3} />
        </Pressionavel>
      </View>
    </View>
  );
}

const ICONE_FONTE: Record<string, NomeIcone> = { pop: 'document-text-outline', arquivo: 'folder-open-outline', treinamento: 'play-circle-outline', pagina: 'open-outline' };

function CartaoFonte({ f }: { f: CartaoOrientacao }) {
  const cores = useCores();
  return (
    <Cartao onPress={() => void abrirNoPortal(f.url, f.titulo)} acessibilidade={f.titulo} style={{ padding: 12, flexDirection: 'row', gap: 10, alignItems: 'center' }}>
      <Icone nome={ICONE_FONTE[f.tipo] ?? 'link-outline'} tamanho={18} cor={marca[500]} />
      <View className="flex-1">
        <Texto variante="rotulo" tom="fraco">
          {f.rotulo}
        </Texto>
        <Texto variante="corpoForte" numberOfLines={2}>
          {f.titulo}
        </Texto>
        {f.resumo ? (
          <Texto variante="legenda" tom="suave" numberOfLines={2}>
            {f.resumo}
          </Texto>
        ) : null}
      </View>
      <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
    </Cartao>
  );
}

/** Os POPs, arquivos, vídeos e páginas que a orientação achou, e o chamado pronto (abrem no portal, dentro do app). */
export function CartoesOrientacao({ r }: { r: RespostaColaborador }) {
  return (
    <View className="gap-2" style={{ paddingLeft: 4 }}>
      {r.fontes.map((f) => (
        <CartaoFonte key={`${f.tipo}-${f.url}`} f={f} />
      ))}
      {r.paginas.map((f) => (
        <CartaoFonte key={`p-${f.url}`} f={f} />
      ))}
      {r.chamado ? (
        <Cartao onPress={() => void abrirNoPortal(r.chamado?.url ?? '/', 'Novo chamado')} acessibilidade={r.chamado.rotulo} style={{ padding: 12, flexDirection: 'row', gap: 10, alignItems: 'center', borderColor: marca[500], borderWidth: 1 }}>
          <Icone nome="help-buoy-outline" tamanho={18} cor={marca[500]} />
          <Texto variante="corpoForte" tom="marca" className="flex-1">
            {r.chamado.rotulo}
          </Texto>
          <Icone nome="chevron-forward" tamanho={16} cor={marca[500]} />
        </Cartao>
      ) : null}
    </View>
  );
}
