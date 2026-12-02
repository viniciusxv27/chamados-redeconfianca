/**
 * Chat do suporte aberto pelo "Tratar Fibra" (na web, o "Abrir o chat" abre a janela de Suporte do portal).
 * Lê e envia pelas views do Suporte, com a trava delas (quem abriu, atendentes e supervisor+). Atualiza a
 * cada 20 s enquanto a tela está aberta. Anexos abrem dentro do app.
 */
import { useLocalSearchParams } from 'expo-router';
import { type ComponentRef, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { COR_ACOMP_FIBRAS } from '@/components/modulos/acompanhamento_fibras/pecas';
import { abrirArquivo } from '@/components/modulos/comum';
import { BarraDetalhe, BotaoIcone, Campo, Chip, EstadoErro, EstadoVazio, EsqueletoLista, Selo, Tela, Texto } from '@/components/ui';
import { estado, marca } from '@/constants/theme';
import { useChatSuporte, useEnviarSuporte } from '@/hooks/modulos/acompanhamento_fibras';
import { useCores } from '@/providers/tema';
import { mensagemDoErro } from '@/services/api';
import { comAlfa } from '@/utils/formatar';

export default function ChatSuporteFibra() {
  const { id, chat: chatParam } = useLocalSearchParams<{ id: string; chat: string }>();
  const pk = Number(id) || 0;
  const chatId = Number(chatParam) || 0;
  const cores = useCores();
  const chat = useChatSuporte(pk, chatId);
  const enviar = useEnviarSuporte(pk, chatId);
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
      <BarraDetalhe titulo={d ? `Suporte ${d.protocolo || ''}`.trim() : 'Chat do suporte'} />
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={rolagem} contentContainerStyle={{ padding: 16, gap: 10 }} onContentSizeChange={() => rolagem.current?.scrollToEnd({ animated: false })}>
          {d ? (
            <View className="gap-1.5">
              <Texto variante="legenda" tom="fraco">
                {`Venda ${d.venda}${d.cliente ? ` · ${d.cliente}` : ''}`}
              </Texto>
              <View className="flex-row flex-wrap gap-2">
                <Selo texto={d.status_rotulo || d.status} cor={d.fechado ? '#6B7280' : COR_ACOMP_FIBRAS} />
                {d.atendente ? <Selo texto={`Atendente: ${d.atendente}`} cor={estado.info} ponto={false} /> : null}
                {d.posicao_fila && !d.atendente ? <Selo texto={`${d.posicao_fila}º na fila`} cor={estado.alerta} ponto={false} /> : null}
              </View>
            </View>
          ) : null}
          {chat.isPending ? (
            <EsqueletoLista quantos={3} />
          ) : chat.isError && !d ? (
            <EstadoErro mensagem={mensagemDoErro(chat.error)} aoTentar={() => void chat.refetch()} />
          ) : d && d.mensagens.length ? (
            d.mensagens.map((m) => (
              <View key={m.id} style={{ alignSelf: m.minha ? 'flex-end' : 'flex-start', maxWidth: '85%', gap: 2 }}>
                <Texto variante="legenda" tom="fraco" style={{ textAlign: m.minha ? 'right' : 'left' }}>
                  {[m.autor, m.em, m.interna ? 'interna' : ''].filter(Boolean).join(' · ')}
                </Texto>
                <View
                  style={{
                    padding: 10,
                    borderRadius: 14,
                    gap: 8,
                    backgroundColor: m.interna ? comAlfa(estado.alerta, 0.12) : m.minha ? comAlfa(marca[500], 0.15) : cores.superficie,
                  }}>
                  {m.texto ? (
                    <Texto variante="corpo" selectable>
                      {m.texto}
                    </Texto>
                  ) : null}
                  {m.arquivos.length ? (
                    <View className="flex-row flex-wrap gap-2">
                      {m.arquivos.map((a, i) => (
                        <Chip key={`${a.url}-${i}`} rotulo={a.nome} ativo={false} onPress={() => void abrirArquivo(a.url, a.nome)} />
                      ))}
                    </View>
                  ) : null}
                </View>
              </View>
            ))
          ) : (
            <EstadoVazio icone="chatbubbles-outline" titulo="Sem mensagens ainda" texto="Escreva a primeira mensagem abaixo." />
          )}
        </ScrollView>
        {d && !d.fechado ? (
          <View className="flex-row items-end gap-2 px-4 pb-6 pt-2">
            <View style={{ flex: 1 }}>
              <Campo placeholder="Escreva uma mensagem…" value={texto} onChangeText={setTexto} erro={enviar.isError ? mensagemDoErro(enviar.error) : null} onSubmitEditing={() => void mandar()} returnKeyType="send" />
            </View>
            <BotaoIcone icone="send" rotulo="Enviar" onPress={() => void mandar()} />
          </View>
        ) : d?.fechado ? (
          <View className="px-4 pb-6 pt-2">
            <Texto variante="legenda" tom="fraco">
              Este suporte já foi fechado. Para tratar de novo, use “Tratar Fibra” na venda.
            </Texto>
          </View>
        ) : null}
      </KeyboardAvoidingView>
    </Tela>
  );
}
