/**
 * Busca global — a do menu superior do portal (/busca-global/): chamados, comunicados, Facilitador e,
 * para quem gerencia usuários, pessoas, cada um com a regra de visibilidade da tela de origem. Os
 * módulos vêm da lista que a pessoa já pode abrir (como o menu da web). Cada resultado abre a tela do
 * app; sem tela nativa, a página do portal dentro do app.
 */
import { type Href, router } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';
import { ActivityIndicator, Keyboard, ScrollView, TextInput, View } from 'react-native';
import Animated, { FadeIn } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { BotaoIcone, EstadoErro, EstadoVazio, Icone, type NomeIcone, Pressionavel, Tela, Texto } from '@/components/ui';
import { fontes, marca, raios } from '@/constants/theme';
import { useBuscaGlobal, useModulos } from '@/hooks/consultas';
import { mensagemDoErro } from '@/services/api';
import type { ItemBusca } from '@/services/tipos';
import { useCores } from '@/providers/tema';
import { comAlfa } from '@/utils/formatar';
import { abrirLink } from '@/utils/links';

function semAcento(t: string) {
  return t.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();
}

export default function Busca() {
  const cores = useCores();
  const insets = useSafeAreaInsets();
  const [texto, setTexto] = useState('');
  const [q, setQ] = useState('');
  useEffect(() => {
    const t = setTimeout(() => setQ(texto.trim().replace(/\s+/g, ' ')), 350);
    return () => clearTimeout(t);
  }, [texto]);
  const busca = useBuscaGlobal(q);
  const modulos = useModulos();
  const achados = useMemo(() => {
    if (q.length < 2) return [];
    const termo = semAcento(q);
    return (modulos.data ?? []).filter((m) => semAcento(`${m.rotulo} ${m.descricao}`).includes(termo));
  }, [modulos.data, q]);
  const grupos = busca.data ?? [];
  const nada = q.length >= 2 && !busca.isFetching && !grupos.length && !achados.length;

  function abrir(item: ItemBusca) {
    Keyboard.dismiss();
    if (item.rota_app) router.push(item.rota_app as Href);
    else abrirLink(item.url);
  }

  return (
    <Tela>
      <View className="flex-row items-center gap-3 px-4 pb-3" style={{ paddingTop: insets.top + 8 }}>
        <BotaoIcone icone="chevron-back" rotulo="Voltar" onPress={() => router.back()} />
        <View className="flex-1 flex-row items-center gap-2" style={{ height: 46, borderRadius: raios.pilula, paddingHorizontal: 14, backgroundColor: cores.superficie2 }}>
          <Icone nome="search" tamanho={18} cor={cores.texto3} />
          <TextInput
            value={texto}
            onChangeText={setTexto}
            autoFocus
            placeholder="Buscar no portal"
            placeholderTextColor={cores.texto3}
            returnKeyType="search"
            autoCorrect={false}
            selectionColor={marca[500]}
            style={{ flex: 1, height: '100%', color: cores.texto, fontFamily: fontes.media, fontSize: 16, paddingVertical: 0 }}
          />
          {busca.isFetching ? <ActivityIndicator size="small" color={marca[500]} /> : null}
          {texto ? (
            <Pressionavel onPress={() => setTexto('')} hitSlop={8} accessibilityLabel="Limpar">
              <Icone nome="close-circle" tamanho={18} cor={cores.texto3} />
            </Pressionavel>
          ) : null}
        </View>
      </View>
      <ScrollView contentContainerStyle={{ paddingHorizontal: 20, paddingBottom: 40, gap: 20 }} keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
        {q.length < 2 ? (
          <Texto tom="fraco" className="pt-6 text-center">
            Digite ao menos 2 letras: título ou número do chamado, comunicado, link do Facilitador, módulo ou pessoa.
          </Texto>
        ) : null}
        {achados.length ? (
          <Grupo titulo="Módulos" icone="apps-outline">
            {achados.map((m) => (
              <Linha key={m.chave} titulo={m.rotulo} sub={m.descricao} onPress={() => router.push(m.rota as Href)} />
            ))}
          </Grupo>
        ) : null}
        {grupos.map((g) => (
          <Grupo key={g.titulo} titulo={g.titulo} icone={g.icone as NomeIcone}>
            {g.itens.map((i) => (
              <Linha key={i.url} titulo={i.titulo} sub={i.sub} onPress={() => abrir(i)} />
            ))}
          </Grupo>
        ))}
        {busca.isError ? <EstadoErro mensagem={mensagemDoErro(busca.error)} aoTentar={busca.refetch} /> : null}
        {nada && !busca.isError ? <EstadoVazio icone="search-outline" titulo="Nada encontrado" texto={`Nenhum resultado para "${q}".`} /> : null}
      </ScrollView>
    </Tela>
  );
}

function Grupo({ titulo, icone, children }: { titulo: string; icone: NomeIcone; children: React.ReactNode }) {
  const cores = useCores();
  return (
    <Animated.View entering={FadeIn.duration(200)} style={{ gap: 6 }}>
      <View className="flex-row items-center gap-2">
        <View style={{ width: 26, height: 26, borderRadius: 8, backgroundColor: comAlfa(marca[500], 0.12), alignItems: 'center', justifyContent: 'center' }}>
          <Icone nome={icone} tamanho={15} cor={marca[500]} />
        </View>
        <Texto variante="rotulo" tom="suave">
          {titulo}
        </Texto>
      </View>
      <View style={{ borderRadius: raios.lg, backgroundColor: cores.superficie, overflow: 'hidden' }}>{children}</View>
    </Animated.View>
  );
}

function Linha({ titulo, sub, onPress }: { titulo: string; sub?: string; onPress: () => void }) {
  const cores = useCores();
  return (
    <Pressionavel onPress={onPress} escala={0.985} accessibilityLabel={titulo} style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: cores.bordaSuave }}>
      <View className="flex-1">
        <Texto variante="corpoForte" numberOfLines={1}>
          {titulo}
        </Texto>
        {sub ? (
          <Texto variante="legenda" tom="fraco" numberOfLines={1}>
            {sub}
          </Texto>
        ) : null}
      </View>
      <Icone nome="chevron-forward" tamanho={16} cor={cores.texto3} />
    </Pressionavel>
  );
}
