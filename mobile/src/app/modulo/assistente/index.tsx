/**
 * Assistente — o /assistente/ no celular.
 *
 * Quem tem o Claude (SUPERADMIN, chave da empresa ou a própria) conversa com ele igual à web: a conversa
 * fica guardada no portal, a resposta chega aos poucos mostrando o que ele está consultando, "Nova conversa"
 * apaga, e os documentos que ele cria abrem aqui. Os outros ficam no modo colaborador (a orientação da
 * janelinha da web: passo a passo, POPs, páginas e o chamado pronto).
 */
import { type Href, router } from 'expo-router';
import { type ComponentRef, useEffect, useRef, useState } from 'react';
import { Alert, KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';

import { Bolha, CartoesOrientacao, Compositor, Trabalhando } from '@/components/modulos/assistente/pecas';
import { BarraDetalhe, Botao, BotaoIcone, Cartao, Chip, EstadoErro, EsqueletoLista, Icone, Tela, Texto } from '@/components/ui';
import { estado } from '@/constants/theme';
import { useConversa, useEstadoAssistente, useLimparConversa } from '@/hooks/modulos/assistente';
import { useCores } from '@/providers/tema';
import { assistente, type RespostaColaborador } from '@/services/modulos/assistente';
import { mensagemDoErro } from '@/services/api';
import { comAlfa } from '@/utils/formatar';

function Cabecalho({ titulo, texto }: { titulo: string; texto: string }) {
  return (
    <View className="gap-1 px-1">
      <Texto variante="titulo1">{titulo}</Texto>
      <Texto variante="legenda" tom="suave">
        {texto}
      </Texto>
    </View>
  );
}

function Vazio({ sugestoes, aoEscolher }: { sugestoes: string[]; aoEscolher: (s: string) => void }) {
  return (
    <View className="items-center gap-4" style={{ paddingVertical: 24 }}>
      <View style={{ width: 64, height: 64, borderRadius: 20, backgroundColor: comAlfa('#8B5CF6', 0.14), alignItems: 'center', justifyContent: 'center' }}>
        <Icone nome="sparkles-outline" tamanho={30} cor="#8B5CF6" />
      </View>
      <Texto variante="corpo" tom="suave" style={{ textAlign: 'center' }}>
        Comece perguntando algo sobre os seus dados no portal.
      </Texto>
      <View className="flex-row flex-wrap justify-center gap-2">
        {sugestoes.map((s) => (
          <Chip key={s} rotulo={s} ativo={false} onPress={() => aoEscolher(s)} />
        ))}
      </View>
    </View>
  );
}

/** A conversa com o Claude (views.enviar, transmitida). */
function ChatClaude() {
  const cores = useCores();
  const { data } = useEstadoAssistente();
  const conversa = useConversa();
  const limpar = useLimparConversa();
  const rolagem = useRef<ComponentRef<typeof ScrollView>>(null);
  const historico = data?.historico ?? [];
  const podeUsar = !!data?.pode_usar;

  useEffect(() => {
    const t = setTimeout(() => rolagem.current?.scrollToEnd({ animated: true }), 80);
    return () => clearTimeout(t);
  }, [historico.length, conversa.parcial, conversa.status, conversa.erro]);

  function novaConversa() {
    Alert.alert('Nova conversa?', 'A conversa atual é apagada (no portal também).', [
      { text: 'Cancelar', style: 'cancel' },
      { text: 'Apagar e começar', style: 'destructive', onPress: () => limpar.mutate(undefined, { onError: (e) => Alert.alert('Não deu certo', mensagemDoErro(e)) }) },
    ]);
  }

  return (
    <>
      <BarraDetalhe
        titulo="Assistente Claude"
        direita={
          <View className="flex-row gap-2">
            {historico.length ? <BotaoIcone icone="create-outline" rotulo="Nova conversa" onPress={novaConversa} /> : null}
            <BotaoIcone icone="document-text-outline" rotulo="Documentos" onPress={() => router.push('/modulo/assistente/documentos' as Href)} />
            <BotaoIcone icone="key-outline" rotulo="Chave do Claude" onPress={() => router.push('/modulo/assistente/configuracoes' as Href)} />
          </View>
        }
      />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={rolagem} contentContainerStyle={{ padding: 16, gap: 12, paddingBottom: 24 }} keyboardShouldPersistTaps="handled">
          <Cabecalho titulo="Assistente Claude" texto="Pergunte sobre qualquer área do portal que você acessa, peça análises e documentos (Word, Excel) — e deixe ele cuidar da sua agenda e das suas reuniões." />
          {!podeUsar ? (
            <Cartao style={{ padding: 14, gap: 10, borderColor: estado.alerta, borderWidth: 1 }}>
              <Texto variante="corpo">Você ainda não conectou o seu Claude.</Texto>
              <Botao titulo="Conectar agora" icone="key-outline" variante="secundario" onPress={() => router.push('/modulo/assistente/configuracoes' as Href)} />
            </Cartao>
          ) : null}
          {historico.length || conversa.pergunta ? null : <Vazio sugestoes={podeUsar ? (data?.sugestoes ?? []) : []} aoEscolher={(s) => void conversa.enviar(s)} />}
          {historico.map((m) => (
            <Bolha key={m.id} papel={m.papel} texto={m.conteudo} />
          ))}
          {conversa.pergunta ? <Bolha papel="user" texto={conversa.pergunta} /> : null}
          {conversa.pergunta && conversa.parcial ? <Bolha papel="assistant" texto={conversa.parcial} /> : null}
          {conversa.pergunta && conversa.status ? <Trabalhando texto={conversa.status} /> : null}
          {conversa.erro ? (
            <View className="gap-2">
              <Bolha papel="assistant" texto={conversa.erro} erro />
              <View className="flex-row gap-2" style={{ paddingLeft: 4 }}>
                <Chip rotulo="Ok" ativo={false} onPress={conversa.dispensarErro} />
                {!podeUsar ? <Chip rotulo="Conectar o Claude" ativo={false} onPress={() => router.push('/modulo/assistente/configuracoes' as Href)} /> : null}
              </View>
            </View>
          ) : null}
          {data?.conexao.chave_empresa ? (
            <Texto variante="legenda" tom="fraco" style={{ textAlign: 'center', color: cores.texto3 }}>
              Usando a chave do Claude da empresa.
            </Texto>
          ) : null}
        </ScrollView>
        <Compositor ocupado={conversa.ocupado} desativado={!podeUsar} placeholder="Escreva a sua pergunta…" aoEnviar={(t) => void conversa.enviar(t)} />
      </KeyboardAvoidingView>
    </>
  );
}

type Turno = { papel: 'user' | 'assistant'; texto: string; resposta?: RespostaColaborador; erro?: boolean };

/** Modo colaborador (views.colaborador_perguntar): a conversa fica só na tela, como na janelinha da web. */
function ChatColaborador() {
  const [turnos, setTurnos] = useState<Turno[]>([]);
  const [ocupado, setOcupado] = useState(false);
  const rolagem = useRef<ComponentRef<typeof ScrollView>>(null);

  useEffect(() => {
    const t = setTimeout(() => rolagem.current?.scrollToEnd({ animated: true }), 80);
    return () => clearTimeout(t);
  }, [turnos.length, ocupado]);

  async function perguntar(texto: string) {
    const historico = turnos.filter((t) => !t.erro).map((t) => ({ papel: t.papel, texto: t.texto }));
    setTurnos((ts) => [...ts, { papel: 'user', texto }]);
    setOcupado(true);
    try {
      const r = await assistente.colaborador(texto, historico);
      setTurnos((ts) => [...ts, { papel: 'assistant', texto: r.resposta, resposta: r }]);
    } catch (e) {
      setTurnos((ts) => [...ts, { papel: 'assistant', texto: mensagemDoErro(e), erro: true }]);
    } finally {
      setOcupado(false);
    }
  }

  return (
    <>
      <BarraDetalhe
        titulo="Assistente"
        direita={
          <View className="flex-row gap-2">
            {turnos.length ? <BotaoIcone icone="create-outline" rotulo="Nova conversa" onPress={() => setTurnos([])} /> : null}
            <BotaoIcone icone="key-outline" rotulo="Conectar o Claude" onPress={() => router.push('/modulo/assistente/configuracoes' as Href)} />
          </View>
        }
      />
      <KeyboardAvoidingView className="flex-1" behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <ScrollView ref={rolagem} contentContainerStyle={{ padding: 16, gap: 12, paddingBottom: 24 }} keyboardShouldPersistTaps="handled">
          <Cabecalho titulo="Assistente" texto="Descreva a sua dúvida: o assistente mostra o passo a passo, os POPs e as páginas que você pode abrir e, se precisar, deixa um chamado pronto para você revisar e enviar." />
          {turnos.length ? null : <Vazio sugestoes={['Como abro um chamado?', 'Onde vejo meu contracheque?', 'Como peço férias?']} aoEscolher={(s) => void perguntar(s)} />}
          {turnos.map((t, i) => (
            <View key={i} className="gap-2">
              <Bolha papel={t.papel} texto={t.texto} erro={t.erro} />
              {t.resposta ? <CartoesOrientacao r={t.resposta} /> : null}
            </View>
          ))}
          {ocupado ? <Trabalhando texto="Procurando no portal" /> : null}
        </ScrollView>
        <Compositor ocupado={ocupado} placeholder="Escreva a sua dúvida…" aoEnviar={(t) => void perguntar(t)} />
      </KeyboardAvoidingView>
    </>
  );
}

export default function Assistente() {
  const { data, isPending, error, refetch } = useEstadoAssistente();
  if (isPending || !data) {
    return (
      <Tela>
        <BarraDetalhe titulo="Assistente" />
        <View style={{ padding: 20 }}>{error ? <EstadoErro mensagem={mensagemDoErro(error)} aoTentar={() => void refetch()} /> : <EsqueletoLista quantos={3} />}</View>
      </Tela>
    );
  }
  return <Tela>{data.modo === 'claude' ? <ChatClaude /> : <ChatColaborador />}</Tela>;
}
