/**
 * Chat reverso da venda (o /fibras/<id>/chat/ da web): o chat do Suporte (categoria SUPORTE FIXA) quando a
 * tratativa abriu um, senão o chat legado da venda. Atualiza a cada 20 s enquanto a tela está aberta.
 */
import { useLocalSearchParams } from 'expo-router';
import { type ComponentRef, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { BarraDetalhe, BotaoIcone, Campo, EstadoErro, EstadoVazio, EsqueletoLista, Tela, Texto } from '@/components/ui';
import { marca } from '@/constants/theme';
import { useChatFibra, useEnviarChat } from '@/hooks/modulos/fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { comAlfa, dataHora } from '@/utils/formatar';

export default function ChatFibra() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const pk = Number(id) || 0;
  const cores = useCores();
  const chat = useChatFibra(pk);
  const enviar = useEnviarChat(pk);
  const [texto, setTexto] = useState('');
  const rolagem = useRef<ComponentRef<typeof ScrollView>>(null);
  const d = chat.data;

  async function mandar() {
    const t = texto.trim();
    if (!t) return;
    try {
      await enviar.mutateAsync(t);
      setTexto('');
    } catch {
      // a mensagem do erro aparece embaixo do campo
    }
  }

  return (
    <Tela>
      <BarraDetalhe titulo={d ? `Chat — ${d.cliente || d.venda}` : 'Chat'} />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={rolagem} contentContainerStyle={{ padding: 16, gap: 10 }} onContentSizeChange={() => rolagem.current?.scrollToEnd({ animated: false })}>
          {d?.suporte ? (
            <Texto variante="legenda" tom="fraco">
              {`Conectado ao chat de Suporte (SUPORTE FIXA)${d.protocolo ? ` · protocolo ${d.protocolo}` : ''}.`}
            </Texto>
          ) : null}
          {chat.isPending ? (
            <EsqueletoLista quantos={3} />
          ) : chat.isError && !d ? (
            <EstadoErro mensagem={mensagemDoErro(chat.error)} aoTentar={() => void chat.refetch()} />
          ) : d && d.mensagens.length ? (
            d.mensagens.map((m) => (
              <View key={m.id} style={{ alignSelf: m.minha ? 'flex-end' : 'flex-start', maxWidth: '85%', gap: 2 }}>
                <Texto variante="legenda" tom="fraco" style={{ textAlign: m.minha ? 'right' : 'left' }}>
                  {[m.autor, dataHora(m.em)].filter(Boolean).join(' · ')}
                </Texto>
                <View style={{ padding: 10, borderRadius: 14, backgroundColor: m.minha ? comAlfa(marca[500], 0.15) : cores.superficie }}>
                  <Texto variante="corpo" selectable>
                    {m.texto}
                  </Texto>
                </View>
              </View>
            ))
          ) : (
            <EstadoVazio icone="chatbubbles-outline" titulo="Sem mensagens ainda" texto="Escreva a primeira mensagem abaixo." />
          )}
        </ScrollView>
        <View className="flex-row items-end gap-2 px-4 pb-6 pt-2">
          <View style={{ flex: 1 }}>
            <Campo placeholder="Escreva uma mensagem…" value={texto} onChangeText={setTexto} erro={enviar.isError ? mensagemDoErro(enviar.error) : null} onSubmitEditing={() => void mandar()} returnKeyType="send" />
          </View>
          <BotaoIcone icone="send" rotulo="Enviar" onPress={() => void mandar()} />
        </View>
      </KeyboardAvoidingView>
    </Tela>
  );
}
